from io import BytesIO, StringIO
from itertools import combinations

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from PIL import Image

from . import brackets
from .models import Match, Player, Status, Tournament, TournamentError


class PairingTests(SimpleTestCase):
    def test_round_robin_everyone_meets_once(self):
        for n in range(2, 33):
            rounds = brackets.round_robin(list(range(n)))
            met = sorted(tuple(sorted(pair)) for games in rounds for pair in games)
            self.assertEqual(met, list(combinations(range(n), 2)))
            for games in rounds:
                seen = [p for pair in games for p in pair]
                self.assertEqual(len(seen), len(set(seen)))

    def test_byes_go_to_top_seeds(self):
        for n in range(2, 129):
            pairs = brackets.first_round(list(range(1, n + 1)))
            byes = sorted(a for a, b in pairs if b is None)
            self.assertEqual(byes, list(range(1, 2 ** brackets.round_count(n) - n + 1)))
            self.assertNotIn(None, [a for a, _ in pairs])


class Base(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user("owner", password="pw-for-tests-1")
        self.client.force_login(self.owner)

    def make(self, count, start=True, **fields):
        t = Tournament.objects.create(owner=self.owner, name="Test", max_players=32, **fields)
        for i in range(count):
            t.add_player(Player.objects.get_or_create(displayname=f"P{i + 1}")[0])
        if start:
            t.start()
        return t

    def match(self, t, number):
        return Match.objects.get(tournament=t, number=number)

    def play_all(self, t):
        while m := next((m for m in t.matches.all() if m.is_playable), None):
            m.update_rounds(1)
        t.refresh_from_db()


class SingleEliminationTests(Base):
    def test_any_size_plays_to_one_winner(self):
        for n in range(2, 18):
            t = self.make(n)
            self.play_all(t)
            self.assertEqual(t.status, Status.FINISHED)
            self.assertEqual(len(t.winners()), 1)
            self.assertEqual(sum(not m.is_bye for m in t.matches.all()), n - 1)

    def test_best_of_three(self):
        t = self.make(2, best_of=3)
        self.match(t, 1).update_rounds(1)
        self.assertEqual(self.match(t, 1).status, Status.IN_PROGRESS)
        self.match(t, 1).update_rounds(1)
        self.assertEqual(self.match(t, 1).winner.displayname, "P1")
        with self.assertRaises(TournamentError):
            self.match(t, 1).update_rounds(2)

    def test_undo(self):
        t = self.make(4)
        self.match(t, 1).update_rounds(2)
        self.match(t, 2).update_rounds(1)
        self.match(t, 3).update_rounds(1)
        t.refresh_from_db()
        self.assertEqual(t.status, Status.FINISHED)
        with self.assertRaisesMessage(TournamentError, "Undo match 3 first"):
            self.match(t, 1).undo()
        self.match(t, 3).undo()
        self.match(t, 1).undo()
        t.refresh_from_db()
        self.assertEqual(t.status, Status.IN_PROGRESS)
        self.assertIsNone(self.match(t, 3).player1)
        self.assertIsNotNone(self.match(t, 3).player2)

    def test_no_draws(self):
        with self.assertRaises(TournamentError):
            self.match(self.make(2), 1).draw()


class RoundRobinTests(Base):
    def make(self, count, **fields):
        return super().make(count, type=Tournament.Type.ROUND_ROBIN, **fields)

    def result(self, t, winner, loser):
        for m in t.matches.all():
            if {m.player1.displayname, m.player2.displayname} == {winner, loser}:
                m.update_rounds(1 if m.player1.displayname == winner else 2)

    def test_standings_and_head_to_head(self):
        t = self.make(4)
        for winner, loser in [("P1", "P3"), ("P1", "P4"), ("P2", "P1"), ("P2", "P3"), ("P4", "P2"), ("P3", "P4")]:
            self.result(t, winner, loser)
        t.refresh_from_db()
        self.assertEqual([r["player"].displayname for r in t.standings()], ["P2", "P1", "P3", "P4"])
        self.assertEqual([p.displayname for p in t.winners()], ["P2"])

    def test_level_on_everything_is_shared(self):
        t = self.make(3)
        for m in t.matches.all():
            m.draw()
        t.refresh_from_db()
        self.assertEqual(len(t.winners()), 3)


class ViewTests(Base):
    def act(self, t, action, **data):
        return self.client.post(reverse("tournament_action", args=[t.pk, action]), data, follow=True)

    def test_whole_flow(self):
        r = self.client.post(reverse("tournament_new"), {"name": "Cup", "type": "single", "max_players": 3, "best_of": 1}, follow=True)
        t = Tournament.objects.get()
        self.assertContains(r, t.join_code)
        for name in ("Ann", "Bob", "Cy"):
            self.act(t, "add", name=name)
        self.assertContains(self.act(t, "add", name="Dee"), "full")
        self.act(t, "start")
        for number in (2, 3):
            m = self.match(t, number)
            self.client.post(reverse("match_action", args=[m.pk, "win1"]), {"score": "0-0"})
        winners = self.client.get(t.get_absolute_url()).context["winners"]
        self.assertEqual([p.displayname for p in winners], ["Ann"])
        ann = Player.objects.get(displayname="Ann")
        self.assertContains(self.client.get(ann.get_absolute_url()), "Recent matches")

    def test_double_click_counts_once(self):
        t = self.make(2, best_of=3)
        url = reverse("match_action", args=[self.match(t, 1).pk, "win1"])
        self.client.post(url, {"score": "0-0"})
        self.client.post(url, {"score": "0-0"})
        self.assertEqual(self.match(t, 1).wins1, 1)

    def test_only_the_owner_can_change_things(self):
        t = self.make(2)
        self.client.force_login(get_user_model().objects.create_user("other"))
        self.assertEqual(self.act(t, "delete").status_code, 404)
        url = reverse("match_action", args=[self.match(t, 1).pk, "win1"])
        self.assertEqual(self.client.post(url, {"score": "0-0"}).status_code, 404)
        self.assertEqual(self.client.get(reverse("tournament_edit", args=[t.pk])).status_code, 404)

    def test_join_code_is_on_the_page_unless_the_host_hides_it(self):
        t = self.make(1, start=False)
        self.client.force_login(get_user_model().objects.create_user("other"))
        self.assertContains(self.client.get(t.get_absolute_url()), t.join_code)
        t.show_code = False
        t.save()
        self.assertNotContains(self.client.get(t.get_absolute_url()), t.join_code)
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(t.get_absolute_url()), t.join_code)

    def test_host_adds_an_account_by_name_and_stats_follow(self):
        t = self.make(1, start=False)
        user = get_user_model().objects.create_user("Maya")
        maya = Player.objects.create(user=user, displayname="Maya")
        self.assertContains(self.act(t, "add", name="maya"), "Added Maya.")
        self.assertContains(self.act(t, "add", name="Someone"), "as a guest")
        self.assertEqual(Player.objects.filter(displayname__iexact="maya").count(), 1)
        t.remove_player(Player.objects.get(displayname="Someone").pk)
        t.refresh_from_db()
        t.start()
        self.match(t, 1).update_rounds(2)
        self.assertEqual(maya.record()["wins"], 1)

    def test_sign_up_then_join(self):
        t = self.make(1, start=False)
        self.client.logout()
        join = reverse("join", args=[t.join_code])
        self.assertRedirects(self.client.post(join), f"{reverse('login')}?next={join}")
        data = {"username": "newbie", "password1": "a-long-pass-99", "password2": "a-long-pass-99", "next": join}
        self.assertRedirects(self.client.post(reverse("signup"), data), join)
        self.client.post(join)
        self.assertTrue(t.players.filter(displayname="newbie").exists())
        self.client.post(reverse("leave", args=[t.pk]))
        self.assertFalse(t.players.filter(displayname="newbie").exists())

    def test_sign_up_cannot_take_a_players_name(self):
        Player.objects.create(displayname="Ann")
        self.client.logout()
        data = {"username": "ann", "password1": "a-long-pass-99", "password2": "a-long-pass-99"}
        self.assertContains(self.client.post(reverse("signup"), data), "already has that name")

    def test_format_is_locked_after_start(self):
        t = self.make(3)
        self.client.post(reverse("tournament_edit", args=[t.pk]), {"name": "Renamed", "type": "round_robin", "max_players": 2, "best_of": 7})
        t.refresh_from_db()
        self.assertEqual((t.name, t.type, t.best_of), ("Renamed", "single", 1))

    def test_player_limit(self):
        r = self.client.post(reverse("tournament_new"), {"name": "Big", "type": "round_robin", "max_players": 33, "best_of": 1})
        self.assertContains(r, "2 to 32 players")

    def test_sample_can_be_reseeded(self):
        mine = self.make(2)
        for _ in range(2):
            call_command("seed_demo", stdout=StringIO())
        self.assertEqual(Tournament.objects.filter(is_sample=True).count(), 4)
        self.assertTrue(Tournament.objects.filter(pk=mine.pk).exists())
        for t in Tournament.objects.all():
            self.assertEqual(self.client.get(t.get_absolute_url()).status_code, 200)


class ExportLinkTests(SimpleTestCase):
    def test_links_are_relative(self):
        from .management.commands.export_demo import Command

        self.assertEqual(Command.relative_links('<a href="/players/3/">', "/t/1/"), '<a href="../../players/3/index.html">')
        self.assertEqual(Command.relative_links('<a href="/">', "/"), '<a href="index.html">')


class FriendTests(TestCase):
    def setUp(self):
        users = [get_user_model().objects.create_user(name) for name in ("ann", "bob", "cy")]
        self.ann, self.bob, self.cy = [Player.objects.create(user=u, displayname=u.username) for u in users]

    def act(self, me, other, action, **data):
        self.client.force_login(me.user)
        return self.client.post(reverse("friend_action", args=[other.pk, action]), data, follow=True)

    def test_request_then_accept(self):
        self.act(self.ann, self.bob, "add")
        self.act(self.ann, self.bob, "add")  # asking twice doesn't accept for them
        self.assertFalse(self.ann.friends().exists())
        self.client.force_login(self.bob.user)
        self.assertContains(self.client.get(reverse("friends")), "Requests for you")
        self.act(self.bob, self.ann, "add")
        self.assertEqual(list(self.ann.friends()), [self.bob])
        self.assertEqual(list(self.bob.friends()), [self.ann])
        self.act(self.ann, self.bob, "remove")
        self.assertFalse(self.bob.friends().exists())

    def test_strangers_cannot_touch_a_friendship(self):
        self.ann.request_friend(self.bob)
        self.bob.request_friend(self.ann)
        self.act(self.cy, self.ann, "remove")
        self.assertTrue(self.ann.friends().exists())

    def test_friend_list_is_only_for_friends(self):
        self.ann.request_friend(self.bob)
        self.bob.request_friend(self.ann)
        for viewer, visible in ((self.ann, True), (self.bob, True), (self.cy, False), (None, False)):
            self.client.logout()
            if viewer:
                self.client.force_login(viewer.user)
            context = self.client.get(self.ann.get_absolute_url()).context
            self.assertEqual("friends" in context, visible)

    def test_cannot_add_self_or_guest(self):
        guest = Player.objects.create(displayname="Guest")
        self.assertContains(self.act(self.ann, self.ann, "add"), "add yourself")
        self.assertContains(self.act(self.ann, guest, "add"), "no account")

    def test_search_leaves_out_people_already_asked(self):
        self.ann.request_friend(self.bob)
        self.client.force_login(self.ann.user)
        for name, found in (("bob", 0), ("ann", 0), ("cy", 1)):
            self.assertEqual(len(self.client.get(reverse("friends"), {"q": name}).context["results"]), found)

    def test_next_cannot_leave_the_site(self):
        self.client.force_login(self.ann.user)
        url = reverse("friend_action", args=[self.bob.pk, "add"])
        self.assertRedirects(self.client.post(url, {"next": "https://evil.example/"}), reverse("friends"))


class ProfileTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("ann")
        self.client.force_login(self.user)
        self.client.get(reverse("account"))  # makes the player
        self.p = Player.objects.get(user=self.user)

    def save(self, **data):
        response = self.client.post(reverse("account"), {"displayname": "ann", "about_me": "Hi", **data}, follow=True)
        self.p.refresh_from_db()
        return response

    def picture(self, format="PNG", name="me.png"):
        out = BytesIO()
        Image.new("RGB", (400, 200), "red").save(out, format)
        return SimpleUploadedFile(name, out.getvalue())

    def test_picture_upload_replace_and_remove(self):
        self.save(picture=self.picture())
        first = self.p.avatar_version
        r = self.client.get(reverse("avatar", args=[self.p.pk, first]))
        self.assertEqual(r["Content-Type"], "image/webp")
        self.assertEqual(Image.open(BytesIO(r.content)).size, (256, 256))
        self.save(picture=self.picture("JPEG"))
        self.assertGreater(self.p.avatar_version, first)
        self.save(remove_picture="on")
        self.assertEqual(self.p.avatar_version, 0)

    def test_bad_pictures_are_refused(self):
        for upload in (SimpleUploadedFile("me.png", b"<svg onload=alert(1)>"), self.picture("GIF")):
            self.assertContains(self.save(picture=upload), "Use a JPEG, PNG or WebP")
        self.assertEqual(self.p.avatar_version, 0)

    def test_taken_name_is_refused(self):
        Player.objects.create(displayname="Bob")
        self.assertContains(self.save(displayname="bob"), "taken")

    def test_profile_shows_trophies(self):
        t = Tournament.objects.create(owner=self.user, name="Cup")
        t.add_player(self.p)
        t.add_player(Player.objects.create(displayname="Bob"))
        t.start()
        t.matches.get().update_rounds(1)
        context = self.client.get(self.p.get_absolute_url()).context
        self.assertEqual(context["trophies"], [t])
        self.assertEqual(context["record"]["wins"], 1)

    def test_card_counts_ignore_byes(self):
        t = Tournament.objects.create(owner=self.user, name="Cup")
        for name in "abc":
            t.add_player(Player.objects.create(displayname=name))
        t.start()
        t = Tournament.objects.with_counts().get()
        self.assertEqual((t.player_count, t.match_count, t.done_count), (3, 2, 0))
