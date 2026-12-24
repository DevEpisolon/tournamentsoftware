import re
import shutil
from pathlib import Path
from posixpath import relpath

from django.conf import settings
from django.contrib.staticfiles import finders
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.test import Client

from tournaments.models import Player, Tournament


class Command(BaseCommand):
    help = "Write the sample tournaments as plain read-only web pages. Never reads your real database."

    def add_arguments(self, parser):
        parser.add_argument("--out", default="site")

    def handle(self, out, **options):
        out = Path(out)
        settings.STATIC_DEMO, settings.ALLOWED_HOSTS = True, ["localhost"]
        real_name = connection.settings_dict["NAME"]
        connection.creation.create_test_db(verbosity=0)  # a throwaway in-memory database
        try:
            call_command("seed_demo", verbosity=0, stdout=self.stdout)
            pages = ["/", "/players/"]
            pages += [o.get_absolute_url() for model in (Tournament, Player) for o in model.objects.all()]
            for url in pages:
                response = Client(HTTP_HOST="localhost").get(url)
                if response.status_code != 200:
                    raise CommandError(f"{url} returned {response.status_code}")
                target = out / url.strip("/") / "index.html"
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(self.relative_links(response.content.decode(), url), encoding="utf-8")
        finally:
            connection.creation.destroy_test_db(real_name, verbosity=0)
        shutil.copytree(Path(finders.find("style.css")).parent, out / "static", dirs_exist_ok=True)
        self.stdout.write(f"Wrote {len(pages)} pages to {out}/")

    @staticmethod
    def relative_links(html, page):
        """Relative links work from any folder, such as a GitHub Pages project site."""

        def fix(found):
            url = found[1] + ("index.html" if found[1].endswith("/") else "")
            return f'href="{relpath(url, page)}"'

        return re.sub(r'href="(/[^"]*)"', fix, html)
