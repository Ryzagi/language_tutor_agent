# Pocket coach

## What this is

The pocket coach is a Telegram bot that teaches English grammar and usage to Russian speakers, a few short questions
a day. It has two parts: a pure-Python rules engine (`src/coach/engine/`), which decides what the learner sees and
keeps his notebook, and the bot shell around it (aiogram 3, FastAPI, psycopg 3 and Postgres), which talks to Telegram,
stores the learners and sends the day's notifications. The design lives in `docs/superpowers/specs/`.

A new learner's `/start` walks him through onboarding in this order: the greeting, the topics of his sentences, his
level (from zero, a level he names, or a ten-question placement test), then the setup: how many questions a day, his
time zone and his daily time. Picking the time ends onboarding: the closing message, then his first session at once
(the rule card of his first theme and the first of three questions). No question is sent before that.

## Requirements

- Python 3.11 or later.
- [`uv`](https://docs.astral.sh/uv/).
- The Postgres server binaries `initdb` and `pg_ctl` on `PATH`, version 14 or later (for example Homebrew
  `postgresql@14`).

Development needs no Docker; the image (below) is for running the bot on a server.

## Settings

The entry points read these variables through `Settings.from_env`:

| Variable | What it holds | Required |
|---|---|---|
| `COACH_BOT_TOKEN` | The Telegram bot token from BotFather. | Yes |
| `COACH_DATABASE_URL` | The Postgres connection string. | Yes |
| `COACH_WEBHOOK_URL` | The public HTTPS address Telegram sends updates to. | Web process (`python -m coach.web.app`): both or neither |
| `COACH_WEBHOOK_SECRET` | The secret Telegram sends back with every update: 1 to 256 characters from `A-Z a-z 0-9 _ -`. | Web process: both or neither |
| `COACH_ADMIN_CHAT_ID` | The chat that receives admin messages. | No |
| `COACH_BETA_LIMIT` | The closed-beta limit. Once that many learners exist, `/start` refuses new users. | No, default 200 |
| `COACH_OPENAI_CONTENT_KEY` | The OpenAI API key of the content project, the one the exercise writer spends from. | No. Needed only by the pilot command |
| `COACH_AI_WRITER_MODEL` | The OpenAI model that drafts a theme's notes and writes the exercises. | No, default `gpt-5.4` |
| `COACH_AI_CHECKER_MODEL` | The OpenAI model for every other step: it audits the notes and checks each exercise. | No, default `gpt-5.4` |

With both webhook variables set, the web process receives Telegram's updates by webhook; with neither, it takes them
by long polling. One without the other stops it at start-up with an error naming the one missing.

The entry points also read a `.env` file in the working directory; a variable set in the environment wins over the
same one in `.env`. `.env` is never committed. The application never reads `DATABASE_URL`: it reads only
`COACH_DATABASE_URL`.

## Run it locally

```bash
uv sync
PYTHONPATH=src uv run python -m coach.devdb up          # a local cluster in .devdb/ with the migrations; prints the DSN
export COACH_DATABASE_URL='<the DSN it printed>'
export COACH_BOT_TOKEN='<your development bot token>'
PYTHONPATH=src uv run python -m coach.content.load --demo    # the demo pack, for a try-out in Telegram
PYTHONPATH=src uv run python -m coach.bot.poll          # long polling, and sends what the worker queues; removes the development bot's webhook first
PYTHONPATH=src uv run python -m coach.worker.main       # second terminal: days, notifications, reminders
PYTHONPATH=src uv run python -m coach.devdb down        # stop the cluster
```

## A development bot

In Telegram, open BotFather, send `/newbot`, and give it a name and a username ending in `bot`; the reply holds the
token. Always use a separate development bot. Telegram gives each update to one reader only, so two processes polling
the same bot take updates from each other (Telegram answers one of them with a conflict error), and `coach.bot.poll`
deletes the bot's webhook: running it with the production token would take the production bot's updates or cut its
webhook off.

## Content

The loader takes exactly one of two packs. Both hold the same 26 themes from A0 to C2, with the same map and rule cards.

- `--demo` loads the demo pack (`src/coach/content/demo_data/`): 20 realistic exercises for every theme and three
  placement questions for every theme below C2. Use it to try the bot in Telegram. `tests/shell/test_demo.py` checks
  the rules every exercise keeps, so run it after editing the pack.
- `python -m coach.content.load --fixture` loads synthetic content for the tests. Every exercise names its theme and
  shows which option is right, so any path can be walked by hand, and its texts hold `<`, `>` and `&`, so a screen that
  forgets to escape them fails its test. It is not for learners.

Real content comes with plan 3. Loading a pack retires every theme it does not hold and hides every exercise it leaves
out. The loader refuses any database host other than `127.0.0.1` or `localhost` unless it is given `--allow-remote`.

## Supabase

`COACH_DATABASE_URL` must be the **session pooler**, copied from the Connect dialog:

```
postgresql://postgres.<project-ref>:<password>@aws-<n>-<region>.pooler.supabase.com:5432/postgres
```

- Never use the transaction pooler on port 6543. It breaks prepared statements, and the settings refuse it.
- Do not use the direct address either. It is IPv6 only.
- In the Supabase dashboard, switch the Data API off ("Enable Data API" in the project's API settings) and keep
  `coach` out of the exposed schemas. The tables have row-level security with no policies and no grants for the API
  roles, and the API stays off as well (§20 of the design).
- Migrations in `supabase/migrations/` reach Supabase only through the GitHub integration, when they are merged to the
  production branch. Nobody applies them by hand.

## Docker image

One image runs every process; its default command is the web process. It holds the dependencies from `uv.lock`
without the dev group, `src/` and `supabase/migrations/`, and runs as a non-root user. The settings come from the
environment at run time: no `.env` is copied in, and `.dockerignore` keeps every `.env` out of the build.

```bash
docker build -t pocket-coach .
# the web process: Telegram's updates (webhook at /telegram, or long polling) and /health, on port 8080 (or $PORT)
docker run --init --rm -p 8080:8080 \
  -e COACH_BOT_TOKEN -e COACH_DATABASE_URL -e COACH_WEBHOOK_URL -e COACH_WEBHOOK_SECRET pocket-coach
# the worker: days, notifications, reminders
docker run --init --rm -e COACH_BOT_TOKEN -e COACH_DATABASE_URL pocket-coach python -m coach.worker.main
# long polling without the web process, for development only: it deletes the bot's webhook
docker run --init --rm -e COACH_BOT_TOKEN -e COACH_DATABASE_URL pocket-coach python -m coach.bot.poll
```

- The web process has two modes. With `COACH_WEBHOOK_URL` and `COACH_WEBHOOK_SECRET` both set it sets the webhook and
  receives the updates at `POST /telegram`. With neither it deletes any webhook, keeping the updates that wait, and
  long-polls; `/telegram` does not exist then. `/health` says which:
  `{"ok": true, "content_version": N, "mode": "polling"}` or `"mode": "webhook"`. It answers 503 when the database
  cannot be reached, and when the long polling has ended by itself; the process then also stops, so that Docker starts
  it again. `coach.bot.poll` stays the development way: it opens no port.
- `-e NAME` passes the variable from your shell. Inside the container `127.0.0.1` is the container itself, so the
  database must be one it can reach, such as the Supabase session pooler.
- `--init` runs a small init process in front of Python, so `docker stop` ends the worker at once. Without it the
  worker, which handles no SIGTERM, is killed only after Docker's 10-second grace period.

## Tests

Every database test runs on a temporary Postgres cluster created under pytest's temporary directory and removed
afterwards.

- `uv run pytest -q` is the fast suite. Tests never touch a real or Supabase database, Telegram or the network, and
  never read `.env`.
- `uv run pytest -m slow` runs the simulation targets, about 17 minutes each.
- Also run `uv run mypy`, `uv run ruff check .` and `uv run ruff format --check .`.

## CI

GitHub Actions runs `.github/workflows/ci.yml` on every push and every pull request; a newer run for the same branch
or pull request cancels the one in progress.

- `lint`: `ruff check`, `ruff format --check` and `mypy`.
- `test`: the fast suite twice, with the Postgres 14 binaries (as the local tests) and with 17 (as Supabase).
- `image`: builds the Dockerfile without pushing it, checks that every entry point imports, and fails if a `.env`
  reaches the image. It plants decoy `.env` files in the build context first, so the check has something to catch.

`.github/workflows/slow.yml` runs the simulation targets (about 20 minutes) every Monday at 03:23 UTC, and by hand from
the Actions tab ("Simulation", then "Run workflow"). GitHub runs the weekly schedule only from the default branch.

CI and the Dockerfile both use uv 0.13.13; change them together.

## Deploy

A push to `master` reaches the server by itself, once the server is set up as `deploy/server-setup.md` says:

1. CI checks the commit (above).
2. When CI passed for that push, `.github/workflows/deploy.yml` builds the image of the commit and pushes it to
   GitHub's registry as `ghcr.io/<owner>/<repository>:<commit SHA>`. Until the deploy secrets are set, it stops here,
   green, with a notice.
3. Over SSH it copies `deploy/compose.yaml` and `deploy/remote.sh` to the deploy folder, and `remote.sh` goes on there:
   1. It pulls the image, with Docker logged in to `ghcr.io` by the job's own short-lived token for the pull only.
   2. It waits up to 5 minutes until the database has every migration the image ships
      (`python -m coach.store.schema --wait 300`). Supabase's GitHub connection applies them when `master` changes; if
      they do not arrive, it stops and the running version runs on.
   3. It starts the new `web` and `worker` (`deploy/compose.yaml`, settings from the server's `.env`) and waits up to
      90 seconds for `web` to be healthy (`GET /health`). If it is not, it puts the previous version back and the job
      fails.
   4. It records the version in `running-image` and removes images older than the last three.

The server starts in polling mode and stays in it until the webhook settings of its `.env` are filled in (section 8
of `deploy/server-setup.md`); a deploy changes nothing about that.

One deploy runs at a time. Run workflow on the Deploy workflow deploys by hand; given an earlier commit's SHA, it
rolls back to it.
