import random
import string
from itertools import groupby

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.db.models.functions import Coalesce, Lower
from django.urls import reverse
from django.utils import timezone

from . import brackets


class TournamentError(Exception):
    """A rule was broken. The message is shown to the user."""


class Status(models.IntegerChoices):
    IN_PROGRESS = 0, "In progress"
    NOT_STARTED = 1, "Not started"
    FINISHED = 2, "Finished"


def generate_join_code():
    letters = "".join(c for c in string.ascii_uppercase + string.digits if c not in "O0I1")
    while True:
        code = "".join(random.SystemRandom().choices(letters, k=6))
        if not Tournament.objects.filter(join_code=code).exists():
            return code


class Player(models.Model):
    """Someone who plays. Organizers can add players who have no account."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, models.SET_NULL, null=True, blank=True)
    displayname = models.CharField("display name", max_length=40)
    about_me = models.CharField(max_length=200, blank=True)
    join_date = models.DateTimeField(auto_now_add=True)
    avatar_version = models.PositiveIntegerField(default=0, editable=False)  # 0 means no picture

    class Meta:
        ordering = [Lower("displayname")]
        constraints = [
            models.UniqueConstraint(
                Lower("displayname"), name="unique_displayname",
                violation_error_message="That display name is taken.",
            )
        ]

    def __str__(self):
        return self.displayname

    def get_absolute_url(self):
        return reverse("player", args=[self.pk])

    # --- Picture ---

    def set_avatar(self, image):
        """Save the image bytes, or pass None to go back to initials."""
        if image is None:
            Avatar.objects.filter(player=self).delete()
            self.avatar_version = 0
        else:
            old = Avatar.objects.filter(player=self).first()
            version = old.version + 1 if old else int(timezone.now().timestamp())
            Avatar.objects.update_or_create(player=self, defaults={"image": image, "version": version})
            self.avatar_version = version
        self.save(update_fields=["avatar_version"])

    # --- Friends ---

    def friends(self):
        return Player.objects.filter(
            Q(sent_requests__receiver=self, sent_requests__accepted=True)
            | Q(received_requests__sender=self, received_requests__accepted=True)
        ).distinct()

    def friendship_with(self, other):
        return Friendship.objects.filter(
            Q(sender=self, receiver=other) | Q(sender=other, receiver=self)
        ).first()

    def request_friend(self, other):
        """Ask to be friends. If they already asked, this accepts."""
        if other == self:
            raise TournamentError("You can't add yourself.")
        if other.user_id is None:
            raise TournamentError(f"{other} has no account, so they can't accept a request.")
        friendship = self.friendship_with(other)
        if friendship is None:
            return Friendship.objects.create(sender=self, receiver=other)
        if friendship.receiver == self and not friendship.accepted:
            friendship.accepted = True
            friendship.save()
        return friendship

    # --- Results ---

    def match_history(self):
        """Finished matches, newest first. Byes don't count."""
        return (
            Match.objects.filter(Q(player1=self) | Q(player2=self), status=Status.FINISHED)
            .exclude(Q(player1=None) | Q(player2=None))
            .select_related("tournament", "player1", "player2", "winner")
            .order_by("-end_time", "-pk")
        )

    def record(self, history=None):
        """Worked out from results every time, so an undone match can't leave wrong totals."""
        history = self.match_history() if history is None else history
        results = [m.result_for(self) for m in history]
        wins, losses, ties = (results.count(r) for r in ("Win", "Loss", "Draw"))
        streak = next((i for i, r in enumerate(results) if r != "Win"), len(results))
        ratio = round(wins / (wins + losses) * 100, 1) if wins + losses else 0
        return {"wins": wins, "losses": losses, "ties": ties, "wlratio": ratio, "winstreak": streak}


class Avatar(models.Model):
    """Kept apart from Player so lists of players don't load the pictures."""

    player = models.OneToOneField(Player, models.CASCADE)
    image = models.BinaryField()
    version = models.PositiveIntegerField()


class Friendship(models.Model):
    """A friend request, and the friendship once accepted. Declining or unfriending deletes it."""

    sender = models.ForeignKey(Player, models.CASCADE, related_name="sent_requests")
    receiver = models.ForeignKey(Player, models.CASCADE, related_name="received_requests")
    accepted = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["sender", "receiver"], name="one_request_each")]

    def __str__(self):
        return f"{self.sender} and {self.receiver}"


class TournamentQuerySet(models.QuerySet):
    def with_counts(self):
        """Add player_count, match_count and done_count for the cards. Byes aren't matches."""

        def count(model, **filters):
            rows = model.objects.filter(tournament=models.OuterRef("pk"), **filters).order_by()
            if model is Match:
                rows = rows.exclude(status=Status.FINISHED, player2=None)
            rows = rows.values("tournament").annotate(n=models.Count("pk")).values("n")
            return Coalesce(models.Subquery(rows), 0)

        return self.annotate(
            player_count=count(Entry),
            match_count=count(Match),
            done_count=count(Match, status=Status.FINISHED),
        ).order_by("status", "-created_at", "-pk")


class Tournament(models.Model):
    class Type(models.TextChoices):
        SINGLE = "single", "Single elimination"
        ROUND_ROBIN = "round_robin", "Round robin"

    PLAYER_LIMITS = {Type.SINGLE: 128, Type.ROUND_ROBIN: 32}
    POINTS_WIN, POINTS_DRAW = 3, 1

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="tournaments")
    name = models.CharField(max_length=80)
    type = models.CharField("format", max_length=20, choices=Type, default=Type.SINGLE)
    status = models.PositiveSmallIntegerField(choices=Status, default=Status.NOT_STARTED)
    max_players = models.PositiveSmallIntegerField(default=16)
    best_of = models.PositiveSmallIntegerField(
        choices=[(n, f"Best of {n}" if n > 1 else "Single game") for n in (1, 3, 5, 7)], default=1
    )
    starts_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True, editable=False)
    location = models.CharField(max_length=120, blank=True)
    description = models.TextField(max_length=2000, blank=True)
    join_code = models.CharField(max_length=6, unique=True, default=generate_join_code, editable=False)
    show_code = models.BooleanField(
        "show the join code to everyone", default=True,
        help_text="Turn this off to share the code only with people you choose.",
    )
    is_sample = models.BooleanField(default=False, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    players = models.ManyToManyField(Player, through="Entry", related_name="tournaments")

    objects = TournamentQuerySet.as_manager()

    class Meta:
        ordering = ["status", "-created_at", "-pk"]

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("tournament", args=[self.pk])

    def clean(self):
        limit = self.PLAYER_LIMITS.get(self.type)
        if limit and self.max_players is not None and not 2 <= self.max_players <= limit:
            raise ValidationError({"max_players": f"{self.get_type_display()} takes 2 to {limit} players."})
        if self.pk and self.max_players is not None and self.max_players < self.entries.count():
            raise ValidationError({"max_players": "More players than that have already joined."})

    @property
    def is_round_robin(self):
        return self.type == self.Type.ROUND_ROBIN

    def require_not_started(self):
        if self.status != Status.NOT_STARTED:
            raise TournamentError("The tournament has already started.")

    # --- Players ---

    def add_player(self, player):
        self.require_not_started()
        if self.entries.filter(player=player).exists():
            raise TournamentError(f"{player} is already in this tournament.")
        if self.entries.count() >= self.max_players:
            raise TournamentError("The tournament is full.")
        last = self.entries.aggregate(m=models.Max("seed"))["m"] or 0
        return self.entries.create(player=player, seed=last + 1)

    def remove_player(self, player_id):
        self.require_not_started()
        self.entries.filter(player_id=player_id).delete()

    def randomize_players(self):
        self.require_not_started()
        entries = list(self.entries.all())
        random.shuffle(entries)
        for seed, entry in enumerate(entries, 1):
            entry.seed = seed
        Entry.objects.bulk_update(entries, ["seed"])

    # --- Matches ---

    def start(self):
        self.require_not_started()
        players = [e.player for e in self.entries.select_related("player")]
        if len(players) < 2:
            raise TournamentError("Add at least two players first.")
        self.status = Status.IN_PROGRESS
        self.starts_at = self.starts_at or timezone.now()
        self.save()
        if self.is_round_robin:
            self.create_round_robin(players)
        else:
            self.create_bracket(players)

    def create_round_robin(self, players):
        pairs = [
            (rnd, pos, pair)
            for rnd, games in enumerate(brackets.round_robin(players), 1)
            for pos, pair in enumerate(games)
        ]
        Match.objects.bulk_create(
            Match(tournament=self, number=n, round_number=rnd, bracket_position=pos, player1=a, player2=b)
            for n, (rnd, pos, (a, b)) in enumerate(pairs, 1)
        )

    def create_bracket(self, players):
        """Build from the final back, so every match knows where its winner goes."""
        rounds = brackets.round_count(len(players))
        size = 2**rounds
        later = []
        for rnd in range(rounds, 0, -1):
            first_number = 1 + size - (size >> (rnd - 1))
            later = [
                self.matches.create(
                    number=first_number + pos, round_number=rnd, bracket_position=pos,
                    winner_next_match=later[pos // 2] if later else None,
                )
                for pos in range(size >> rnd)
            ]
        for match, (a, b) in zip(later, brackets.first_round(players)):
            match.player1, match.player2 = a, b
            match.save()
            if b is None:  # bye: straight through to round two
                match.finish(a)

    def reset(self):
        """Throw away the matches and go back to the lobby."""
        self.matches.all().delete()
        self.status, self.ended_at = Status.NOT_STARTED, None
        self.save()

    def update_status(self):
        done = not self.matches.exclude(status=Status.FINISHED).exists()
        self.status = Status.FINISHED if done else Status.IN_PROGRESS
        self.ended_at = timezone.now() if done else None
        self.save()

    def rounds(self):
        """[(name, matches)] in playing order."""
        matches = self.matches.select_related("player1", "player2", "winner")
        grouped = [(n, list(ms)) for n, ms in groupby(matches, key=lambda m: m.round_number)]
        names = {} if self.is_round_robin else {0: "Final", 1: "Semifinals", 2: "Quarterfinals"}
        return [(names.get(len(grouped) - n, f"Round {n}"), ms) for n, ms in grouped]

    # --- Results ---

    def standings(self):
        """Round robin table: points, then results between tied players, then game difference."""
        rows = {
            e.player_id: {"player": e.player, "played": 0, "won": 0, "drawn": 0, "lost": 0,
                          "scored": 0, "diff": 0, "points": 0, "head_to_head": 0}
            for e in self.entries.select_related("player")
        }
        matches = list(self.matches.select_related("player1", "player2", "winner"))
        finished = [m for m in matches if m.status == Status.FINISHED]
        for m in finished:
            for player, own, other in ((m.player1, m.wins1, m.wins2), (m.player2, m.wins2, m.wins1)):
                row = rows[player.pk]
                row["played"] += 1
                row[{"Win": "won", "Loss": "lost", "Draw": "drawn"}[m.result_for(player)]] += 1
                row["scored"] += own
                row["diff"] += own - other
                row["points"] += self.points(m, player)
        for m in finished:
            a, b = rows[m.player1_id], rows[m.player2_id]
            if a["points"] == b["points"]:
                a["head_to_head"] += self.points(m, m.player1)
                b["head_to_head"] += self.points(m, m.player2)

        def key(row):
            return row["points"], row["head_to_head"], row["diff"], row["scored"]

        table = sorted(rows.values(), key=key, reverse=True)
        for i, row in enumerate(table):
            tied = i and key(row) == key(table[i - 1])
            row["rank"] = table[i - 1]["rank"] if tied else i + 1
        return table

    def points(self, match, player):
        return {"Win": self.POINTS_WIN, "Draw": self.POINTS_DRAW, "Loss": 0}[match.result_for(player)]

    def winners(self):
        """Usually one player. A round robin that is level on everything is shared."""
        if self.status != Status.FINISHED:
            return []
        if self.is_round_robin:
            return [row["player"] for row in self.standings() if row["rank"] == 1]
        return [self.matches.get(winner_next_match=None).winner]


class Entry(models.Model):
    tournament = models.ForeignKey(Tournament, models.CASCADE, related_name="entries")
    player = models.ForeignKey(Player, models.PROTECT, related_name="entries")
    seed = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ["seed"]
        verbose_name_plural = "entries"
        constraints = [models.UniqueConstraint(fields=["tournament", "player"], name="one_entry_each")]

    def __str__(self):
        return f"{self.player} in {self.tournament}"


class Match(models.Model):
    tournament = models.ForeignKey(Tournament, models.CASCADE, related_name="matches")
    number = models.PositiveSmallIntegerField()
    round_number = models.PositiveSmallIntegerField()
    bracket_position = models.PositiveSmallIntegerField()
    status = models.PositiveSmallIntegerField(choices=Status, default=Status.NOT_STARTED)
    player1 = models.ForeignKey(Player, models.PROTECT, null=True, blank=True, related_name="+")
    player2 = models.ForeignKey(Player, models.PROTECT, null=True, blank=True, related_name="+")
    wins1 = models.PositiveSmallIntegerField(default=0)
    wins2 = models.PositiveSmallIntegerField(default=0)
    winner = models.ForeignKey(Player, models.PROTECT, null=True, blank=True, related_name="+")
    winner_next_match = models.ForeignKey("self", models.SET_NULL, null=True, blank=True, related_name="+")
    end_time = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["number"]
        verbose_name_plural = "matches"
        constraints = [models.UniqueConstraint(fields=["tournament", "number"], name="unique_match_number")]

    def __str__(self):
        return f"Match {self.number}: {self.player1 or 'TBD'} vs {self.player2 or 'TBD'}"

    @property
    def num_wins(self):
        """Games needed to take the match: 2 in a best of 3."""
        return self.tournament.best_of // 2 + 1

    @property
    def is_finished(self):
        return self.status == Status.FINISHED

    @property
    def is_bye(self):
        return self.is_finished and self.player2_id is None

    @property
    def is_playable(self):
        return not self.is_finished and None not in (self.player1_id, self.player2_id)

    @property
    def can_undo(self):
        return not self.is_bye and self.status != Status.NOT_STARTED

    @property
    def score(self):
        return f"{self.wins1}-{self.wins2}"

    def sides(self):
        return [
            {"slot": slot, "player": player, "wins": wins,
             "won": self.is_finished and player is not None and player == self.winner}
            for slot, player, wins in ((1, self.player1, self.wins1), (2, self.player2, self.wins2))
        ]

    def result_for(self, player):
        if self.winner_id is None:
            return "Draw"
        return "Win" if self.winner_id == player.pk else "Loss"

    def require_playable(self):
        if not self.is_playable:
            raise TournamentError("That match can't be scored right now.")

    def update_rounds(self, slot):
        """Give one game to player 1 or 2, and end the match when they have enough."""
        self.require_playable()
        self.status = Status.IN_PROGRESS
        if slot == 1:
            self.wins1 += 1
        else:
            self.wins2 += 1
        if max(self.wins1, self.wins2) >= self.num_wins:
            self.finish(self.player1 if slot == 1 else self.player2)
        else:
            self.save()

    def draw(self):
        self.require_playable()
        if not self.tournament.is_round_robin:
            raise TournamentError("An elimination match needs a winner.")
        if self.wins1 != self.wins2:
            raise TournamentError("A draw needs a level score.")
        self.finish(None)

    def finish(self, winner):
        self.winner, self.status, self.end_time = winner, Status.FINISHED, timezone.now()
        self.save()
        self.move_winner(winner)
        self.tournament.update_status()

    def move_winner(self, player):
        """Put the winner (or None, to take them back out) in their slot of the next match."""
        if self.winner_next_match_id:
            slot = "player2" if self.bracket_position % 2 else "player1"
            Match.objects.filter(pk=self.winner_next_match_id).update(**{slot: player})

    def undo(self):
        """Clear this match's result. Refused once the next match is under way."""
        if not self.can_undo:
            raise TournamentError("There is nothing to undo.")
        if self.is_finished and self.winner_next_match_id:
            if self.winner_next_match.status != Status.NOT_STARTED:
                raise TournamentError(f"Undo match {self.winner_next_match.number} first.")
            self.move_winner(None)
        self.wins1 = self.wins2 = 0
        self.winner = self.end_time = None
        self.status = Status.NOT_STARTED
        self.save()
        self.tournament.update_status()
