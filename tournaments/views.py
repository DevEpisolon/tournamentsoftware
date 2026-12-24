import segno
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.db.models.functions import Lower
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.safestring import mark_safe
from django.views.decorators.http import require_POST

from .forms import PlayerForm, SignUpForm, TournamentForm
from .models import Avatar, Friendship, Match, Player, Status, Tournament, TournamentError


def site(request):
    """What the header on every page needs."""
    context = {"static_demo": settings.STATIC_DEMO}
    user = getattr(request, "user", None)
    if user and user.is_authenticated:
        me = Player.objects.filter(user=user).first()
        context["me"] = me
        context["request_count"] = me.received_requests.filter(accepted=False).count() if me else 0
    return context


def safe_next(request):
    """Where to go afterwards, ignoring links that lead to another site."""
    target = request.POST.get("next") or request.GET.get("next", "")
    ok = url_has_allowed_host_and_scheme(target, {request.get_host()}, request.is_secure())
    return target if ok else ""


def player_for(user):
    """The signed-in user's player. Accounts made with createsuperuser get one on first use."""
    player = Player.objects.filter(user=user).first()
    if player is None:
        base, name, n = user.get_username()[:34], user.get_username()[:40], 1
        while Player.objects.filter(displayname__iexact=name).exists():
            n += 1
            name = f"{base} {n}"
        player = Player.objects.create(user=user, displayname=name)
    return player


# --- Pages anyone can see ---


def home(request):
    query = request.GET.get("q", "").strip()
    found = Tournament.objects.with_counts()
    mine = []
    if query:
        found = found.filter(name__icontains=query)
    elif request.user.is_authenticated:
        mine = found.filter(
            Q(owner=request.user) | Q(pk__in=Tournament.objects.filter(entries__player__user=request.user))
        )[:6]
    page = Paginator(found, 24).get_page(request.GET.get("page"))
    return render(request, "home.html", {"page": page, "query": query, "mine": mine})


def tournament(request, pk):
    t = get_object_or_404(Tournament.objects.select_related("owner"), pk=pk)
    is_owner = request.user == t.owner
    entries = t.entries.select_related("player")
    context = {
        "t": t,
        "is_owner": is_owner,
        "entries": entries,
        "rounds": t.rounds(),
        "winners": t.winners(),
        "standings": t.standings() if t.is_round_robin and t.status != Status.NOT_STARTED else None,
        "live": t.status == Status.IN_PROGRESS and not is_owner and not settings.STATIC_DEMO,
        "joined": request.user.is_authenticated and entries.filter(player__user=request.user).exists(),
    }
    if t.status == Status.NOT_STARTED and (is_owner or t.show_code) and not settings.STATIC_DEMO:
        url = request.build_absolute_uri(reverse("join", args=[t.join_code]))
        context["join_url"] = url
        context["qr"] = mark_safe(segno.make(url).svg_inline(scale=4, border=2, light="#fff"))
        context["full"] = len(entries) >= t.max_players
    if is_owner and t.status == Status.NOT_STARTED:
        free = Player.objects.exclude(entries__tournament=t)
        context["suggestions"] = free[:200]
        context["free_friends"] = player_for(request.user).friends().exclude(entries__tournament=t)
    return render(request, "tournament.html", context)


def players(request):
    query = request.GET.get("q", "").strip()
    found = Player.objects.annotate(tournament_count=Count("entries")).order_by(Lower("displayname"))
    if query:
        found = found.filter(displayname__icontains=query)
    page = Paginator(found, 48).get_page(request.GET.get("page"))
    return render(request, "players.html", {"page": page, "query": query})


def player(request, pk):
    p = get_object_or_404(Player, pk=pk)
    history = list(p.match_history())
    rows = []
    for m in history[:15]:
        first = m.player1_id == p.pk
        rows.append({
            "tournament": m.tournament,
            "opponent": m.player2 if first else m.player1,
            "result": m.result_for(p),
            "score": f"{m.wins1}–{m.wins2}" if first else f"{m.wins2}–{m.wins1}",
            "when": m.end_time,
        })
    played = Tournament.objects.filter(entries__player=p)
    trophies = [t for t in played.filter(status=Status.FINISHED) if p in t.winners()]
    context = {
        "p": p, "record": p.record(history), "history": rows, "trophies": trophies,
        "form_guide": [m.result_for(p) for m in history[:10]][::-1],
        "entered": Tournament.objects.with_counts().filter(pk__in=played.values("pk"))[:6],
    }
    me = Player.objects.filter(user=request.user).first() if request.user.is_authenticated else None
    if me and me != p:
        context["friendship"] = me.friendship_with(p)
        mine = [m.result_for(me) for m in history if me.pk in (m.player1_id, m.player2_id)]
        if mine:
            context["versus"] = {r: mine.count(r) for r in ("Win", "Draw", "Loss")}
    # Friend lists are for the player and their friends, not the whole internet.
    if me and (me == p or (context["friendship"] and context["friendship"].accepted)):
        context["friends"] = p.friends()
    return render(request, "player.html", context)


def avatar(request, pk, version):
    picture = get_object_or_404(Avatar, player_id=pk, version=version)
    response = HttpResponse(bytes(picture.image), content_type="image/webp")
    response["Cache-Control"] = "public, max-age=31536000, immutable"  # a new picture gets a new address
    return response


# --- Accounts ---


def signup(request):
    target = safe_next(request)
    if request.user.is_authenticated:
        return redirect(target or "home")
    form = SignUpForm(request.POST or None)
    if request.method == "POST":
        with transaction.atomic():
            user = form.save() if form.is_valid() else None
        if user:
            login(request, user)
            return redirect(target or "home")
    return render(request, "form.html", {"form": form, "title": "Sign up", "button": "Create account", "next": target})


@login_required
def account(request):
    p = player_for(request.user)
    form = PlayerForm(request.POST or None, request.FILES or None, instance=p)
    if request.method == "POST":
        with transaction.atomic():
            saved = form.is_valid() and form.save()
        if saved:
            messages.success(request, "Profile saved.")
            return redirect(p)
        p.refresh_from_db()  # don't show the rejected name in the header
    return render(request, "account.html", {"form": form, "p": p})


# --- Friends ---


@login_required
def friends(request):
    me = player_for(request.user)
    query = request.GET.get("q", "").strip()
    results = []
    if query:
        known = Q(pk=me.pk) | Q(pk__in=me.friends())
        known |= Q(received_requests__sender=me) | Q(sent_requests__receiver=me)
        results = Player.objects.filter(displayname__icontains=query, user__isnull=False).exclude(
            pk__in=Player.objects.filter(known).values("pk")
        )[:12]
    return render(request, "friends.html", {
        "query": query,
        "results": results,
        "friends": me.friends(),
        "received": me.received_requests.filter(accepted=False).select_related("sender"),
        "sent": me.sent_requests.filter(accepted=False).select_related("receiver"),
    })


@require_POST
@login_required
def friend_action(request, pk, action):
    """add sends or accepts a request. remove declines, cancels or unfriends."""
    me = player_for(request.user)
    other = get_object_or_404(Player, pk=pk)
    try:
        with transaction.atomic():
            if action == "add":
                accepted = me.request_friend(other).accepted
                messages.success(request, f"You and {other} are friends." if accepted else f"Friend request sent to {other}.")
            elif action == "remove":
                Friendship.objects.filter(Q(sender=me, receiver=other) | Q(sender=other, receiver=me)).delete()
            else:
                raise Http404
    except TournamentError as e:
        messages.error(request, str(e))
    return redirect(safe_next(request) or "friends")


# --- Joining ---


def join_lookup(request):
    code = request.GET.get("code", "").strip().upper()
    if not Tournament.objects.filter(join_code=code).exists():
        messages.error(request, "No tournament has that code.")
        return redirect("home")
    return redirect("join", code)


def join(request, code):
    t = get_object_or_404(Tournament, join_code=code.upper())
    if request.method == "POST":
        if not request.user.is_authenticated:
            return redirect_to_login(request.path)
        try:
            with transaction.atomic():
                t = Tournament.objects.get(pk=t.pk)
                t.add_player(player_for(request.user))
            messages.success(request, f"You're in {t}.")
        except TournamentError as e:
            messages.error(request, str(e))
        return redirect(t)
    return render(request, "join.html", {"t": t, "count": t.entries.count()})


@require_POST
@login_required
def leave(request, pk):
    with transaction.atomic():
        t = get_object_or_404(Tournament, pk=pk)
        try:
            t.remove_player(player_for(request.user).pk)
        except TournamentError as e:
            messages.error(request, str(e))
    return redirect(t)


# --- Organizer actions ---


@login_required
def tournament_new(request):
    form = TournamentForm(request.POST or None, instance=Tournament(owner=request.user))
    if request.method == "POST" and form.is_valid():
        return redirect(form.save())
    return render(request, "form.html", {"form": form, "title": "New tournament", "button": "Create tournament"})


@login_required
@transaction.atomic
def tournament_edit(request, pk):
    t = get_object_or_404(Tournament, pk=pk, owner=request.user)
    form = TournamentForm(request.POST or None, instance=t)
    if request.method == "POST" and form.is_valid():
        return redirect(form.save())
    return render(request, "form.html", {"form": form, "title": f"Edit {t.name}", "button": "Save"})


def add_named_player(t, name):
    """Add an existing player by name, or make a guest. Returns what to tell the host."""
    name = " ".join(name.split())
    p = Player.objects.filter(displayname__iexact=name).first()
    if p is None:
        p = Player(displayname=name)
        try:
            p.full_clean()
        except ValidationError:
            raise TournamentError("Enter a name of 1 to 40 characters.")
        p.save()
    t.add_player(p)
    if p.user_id:
        return f"Added {p}."
    return f"Added {p} as a guest. No account has that name."


@require_POST
@login_required
def tournament_action(request, pk, action):
    get_object_or_404(Tournament, pk=pk, owner=request.user)
    try:
        with transaction.atomic():  # loaded inside, so two requests can't act on the same state
            t = get_object_or_404(Tournament, pk=pk, owner=request.user)
            if action == "add":
                messages.success(request, add_named_player(t, request.POST.get("name", "")))
            elif action == "remove":
                player_id = request.POST.get("player", "")
                if not player_id.isdecimal():
                    raise TournamentError("Pick a player to remove.")
                t.remove_player(player_id)
            elif action == "shuffle":
                t.randomize_players()
            elif action == "start":
                t.start()
            elif action == "reset":
                t.reset()
            elif action == "delete":
                t.delete()
                messages.success(request, "Tournament deleted.")
                return redirect("home")
            else:
                raise Http404
    except TournamentError as e:
        messages.error(request, str(e))
    return redirect("tournament", pk)


@require_POST
@login_required
def match_action(request, pk, action):
    owned = Match.objects.select_related("tournament").filter(tournament__owner=request.user)
    match = get_object_or_404(owned, pk=pk)
    try:
        with transaction.atomic():
            match = get_object_or_404(owned, pk=pk)
            # The page sends the score it showed, so a double click can't count twice.
            if request.POST.get("score") != match.score:
                raise TournamentError("The score had already changed. Check it and try again.")
            if action in ("win1", "win2"):
                match.update_rounds(int(action[-1]))
            elif action == "draw":
                match.draw()
            elif action == "undo":
                match.undo()
            else:
                raise Http404
    except TournamentError as e:
        messages.error(request, str(e))
    return redirect(f"{match.tournament.get_absolute_url()}#match-{match.number}")
