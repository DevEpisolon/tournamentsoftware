# Tournament software

Run single elimination and round robin tournaments in your browser. Players join with a code,
the host scores the matches, and everyone's stats are tracked for them.

It is one small Django app. Data lives in a local SQLite file, so there is no database server,
cloud account or Node.js to set up.

**[See the sample](https://devepisolon.github.io/tournamentsoftware/)** (view only)

![Walkthrough: host a tournament, join with the code, edit a profile, see the winner and stats](docs/walkthrough.gif)

## How it works

**1. The host makes a tournament.** The join code and QR code show on the side of its page. The
host can also add people by name.

![The lobby, with players on the left and the join code on the right](docs/lobby.png)

**2. Players join.** They sign up, then enter the code or click Join. New players appear in the
lobby without a reload.

![The tournament page a visitor sees, with the join code and a sign up button](docs/join.png)

**3. The host starts it and scores the matches.** Winners move on by themselves.

Single elimination:

![A bracket with 11 players, part way through](docs/bracket.png)

The winner gets a banner:

![A finished tournament with the winner at the top](docs/winner.png)

Round robin:

![Round robin standings and matches](docs/round-robin.png)

**4. Stats are kept.** Each player's profile has their record, trophies and recent matches.

![A player profile with a picture, description and stats](docs/profile.png)

**5. Players make it theirs.** They can add a picture and a description, and make friends.

![Editing a profile picture and description](docs/edit-profile.png)

![The friends page, with a request to accept](docs/friends.png)

## Features

- **Single elimination** for 2 to 128 players. Any number works: top seeds get byes.
- **Round robin** for 2 to 32 players, with draws and a live standings table.
- **Single games or best of 3, 5 or 7**, and results can be undone.
- **Profiles** with a picture, description, stats and your record against that player.
- **Friends**: send and accept requests, then add friends to a tournament in one click.
  Only you and your friends can see your friend list.
- **Guests**: the host can add people who have no account. A guest's name can't be used to sign up
  later, so ask people who want their stats kept to sign up first.
- **Anyone can watch** without logging in. Only the host can change a tournament, and the host can
  hide the join code.

Round robin gives 3 points for a win and 1 for a draw. Ties are split by results between the tied
players, then game difference, then games won. Players still level share the place.

## Run it

You need Python 3.12 or newer.

```sh
git clone https://github.com/DevEpisolon/tournamentsoftware.git
cd tournamentsoftware
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_demo       # optional: adds sample tournaments
python manage.py runserver
```

Open http://127.0.0.1:8000 and sign up. To try joining, sign up as a second person in a private
browser window.

## Put it online

### The sample

The **Sample site** workflow puts view-only pages of the sample tournaments on GitHub Pages each
time `main` changes. Turn it on once: set **Settings > Pages > Source** to **GitHub Actions**.

To make the same pages yourself, run `python manage.py export_demo --out site`. It never reads your
real database.

### The full app

GitHub Pages can't run Python, so sign-up and joining need a host that does. It must also keep files
on disk between restarts, because the database is a file. Set the variables below, then:

```sh
python manage.py migrate
gunicorn config.wsgi
```

| Variable | Default | Use |
| --- | --- | --- |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1` | Your domain names, separated by commas |
| `DJANGO_HTTPS` | off | Set to `1` behind an HTTPS proxy that sets `X-Forwarded-Proto` |
| `DJANGO_SECRET_KEY` | made on first run, kept in `.secret_key` | Set your own if you prefer |
| `DJANGO_DB_PATH` | `db.sqlite3` | Where the database file goes |
| `DJANGO_TIME_ZONE` | `UTC` | For example `America/New_York` |
| `DJANGO_DEBUG` | off | Set to `1` for detailed errors while developing. Never online |

To back up, stop the app and copy the database file.

## Code

- `tournaments/brackets.py`: seeding, byes and round robin pairing, in plain Python
- `tournaments/models.py`: `Player`, `Friendship`, `Tournament` and `Match`, with their rules
- `tournaments/pictures.py`: checks and resizes profile pictures, which are kept in the database
- `tournaments/views.py` and `tournaments/templates/`: the pages
- `config/settings.py`: settings

Run the tests with `python manage.py test`. For the admin site at `/admin/`, first run
`python manage.py createsuperuser`.

Originally the TAS-32 team project. The heading font is Saira, included under the SIL Open Font
License.
