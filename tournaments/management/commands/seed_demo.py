import random
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from tournaments.models import Player, Tournament

NAMES = ["Ada", "Bruno", "Chidi", "Dana", "Emre", "Farah", "Goro", "Hana", "Ines", "Jonas", "Kiri"]
ABOUT = "A made-up player for the sample tournaments."


class Command(BaseCommand):
    help = "Create the sample tournaments, or put them back how they were. Real tournaments are untouched."

    @transaction.atomic
    def handle(self, **options):
        Tournament.objects.filter(is_sample=True).delete()
        # No usable password, so nobody can log in as the sample organizer.
        owner, created = get_user_model().objects.get_or_create(username="sample-organizer")
        if created:
            owner.set_unusable_password()
            owner.save()
        players = [Player.objects.update_or_create(displayname=f"{name} Sample", defaults={"about_me": ABOUT})[0] for name in NAMES]
        rng = random.Random(7)  # same results every time

        def create(name, count, **fields):
            t = Tournament.objects.create(owner=owner, name=name, is_sample=True, location="Community hall", **fields)
            for player in players[:count]:
                t.add_player(player)
            return t

        def play(t, limit):
            for _ in range(limit):
                match = next((m for m in t.matches.all() if m.is_playable), None)
                if match is None:
                    return
                if t.is_round_robin and rng.random() < 0.2:
                    match.draw()
                while match.is_playable:
                    match.update_rounds(rng.choice((1, 2)))

        now = timezone.now()
        create("Spring open", 5, max_players=16, starts_at=now + timedelta(days=14),
               description="Still in the lobby, so players can join.")
        league = create("Club league", 6, type=Tournament.Type.ROUND_ROBIN, max_players=8, best_of=3)
        league.start()
        play(league, 11)
        finished = create("Winter knockout", 8, max_players=8)
        finished.start()
        play(finished, 99)
        cup = create("City cup", 11, max_players=16, best_of=3,
                     description="Eleven players, so the top five seeds skip round one.")
        cup.start()
        play(cup, 6)
        self.stdout.write("Sample tournaments are ready.")
