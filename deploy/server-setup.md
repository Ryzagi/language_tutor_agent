# Server setup

The one-time steps that let a push to `master` deploy the bot to your server (the README's "Deploy" section says what
each deploy does). Do them in this order. `<server>` stands for the server's IP address, and `deploy` is the user the
deploys log in as.

The bot starts in polling mode: it asks Telegram for its updates itself, so it needs no hostname, no DNS record, no
Caddy and no webhook secret. Section 8 switches it to a webhook later, with two lines of the server's `.env` and no
change to the repository. What polling costs: an update the bot was handling when the process stopped (a deploy, a
crash), or that failed because the database could not be reached, is not delivered again, so the learner taps or writes
once more.

## 0. The database

A deploy starts the bot only when the Supabase database has every migration of `supabase/migrations/`, and Supabase
applies them itself when `master` changes. In the Supabase dashboard of the project the bot uses: Project Settings,
Integrations, GitHub Integration. Authorize GitHub, choose this repository, and set:

- **Working directory**: `.` (the `supabase/` folder is at the repository's root);
- **Deploy to production**: on, with `master` as the production branch name;
- **Automatic branching**: off (it makes a preview database for every pull request, which is billed).

Then Enable integration. Supabase acts when `master` next changes, and then applies every migration it has no record
of; its log is in the dashboard under Branches, the production branch, View logs. Until it has run, a deploy stops
with "the database does not have every migration" and leaves the running version as it is.

## 1. Docker

On the server, `docker --version && docker compose version` prints both versions when Docker is there. If not, on
Ubuntu or Debian Docker's official script installs both:

```bash
curl -fsSL https://get.docker.com | sudo sh
```

## 2. The deploy user and its key

On the server, the user the deploys log in as, allowed to run Docker. Membership of the `docker` group is as
powerful as root on this server, so the key below serves deploys and nothing else.

```bash
sudo adduser --disabled-password --gecos "" deploy
sudo usermod -aG docker deploy
sudo install -d -m 700 -o deploy -g deploy /home/deploy/.ssh
```

On your computer, a new key pair made for deploys only, without a passphrase; the second command prints its public
half:

```bash
ssh-keygen -t ed25519 -N "" -C pocket-coach-deploy -f ~/.ssh/pocket-coach-deploy
cat ~/.ssh/pocket-coach-deploy.pub
```

On the server, that line goes into the user's `authorized_keys` after the word `restrict` (no forwarding, no
terminal). Put the printed line where the first command shows `ssh-ed25519 AAAA... pocket-coach-deploy`:

```bash
echo 'restrict ssh-ed25519 AAAA... pocket-coach-deploy' | sudo tee -a /home/deploy/.ssh/authorized_keys
sudo chown deploy:deploy /home/deploy/.ssh/authorized_keys
sudo chmod 600 /home/deploy/.ssh/authorized_keys
```

From your computer, `ssh -i ~/.ssh/pocket-coach-deploy deploy@<server> docker ps` now prints Docker's (empty)
container list. The private half, `~/.ssh/pocket-coach-deploy`, goes into a GitHub secret in step 4 and nowhere else.

## 3. The deploy folder and its `.env`

On the server, as the deploy user:

```bash
sudo -iu deploy
mkdir -p ~/pocket-coach && cd ~/pocket-coach
touch .env && chmod 600 .env
nano .env
```

Paste this and fill it in. Keep every value in single quotes: Docker Compose then takes it as written, `$` included.
In the database URL, a password character among `@ : / # % ?` must be percent-encoded (`@` is `%40`).

```bash
# The bot's token from BotFather: see "The token" below.
COACH_BOT_TOKEN='<token from BotFather>'
# Supabase, Connect, Session pooler: port 5432, never 6543. The password is the database password.
COACH_DATABASE_URL='postgresql://postgres.<project-ref>:<password>@aws-<n>-<region>.pooler.supabase.com:5432/postgres'
# Empty means long polling: the bot asks Telegram for its updates itself. Section 8 fills both in for a webhook.
COACH_WEBHOOK_URL=''
COACH_WEBHOOK_SECRET=''
# Optional: your Telegram user id, the chat for admin messages.
COACH_ADMIN_CHAT_ID=''
# Optional: the Telegram user ids, separated by commas, of those who may send every learner a message with /notify.
COACH_ADMIN_IDS=''
# Optional: the closed-beta limit, 200 when empty.
COACH_BETA_LIMIT=''
# Optional: where Telegram fetches the recordings from, once each; the project's ref is the one in COACH_DATABASE_URL.
COACH_AUDIO_URL='https://<project-ref>.supabase.co/storage/v1/object/public/recordings'
# The port on the server's loopback where the bot answers its health check; change it only when 8080 is taken.
WEB_PORT='8080'
```

**The port.** Another project already runs on this server, so see whether 8080 is free before the first deploy:
`ss -ltn | grep ':8080 '` prints nothing when it is. If it prints a line, pick another port, check it the same way,
and put it in `WEB_PORT`.

**The token.** Telegram gives each update to one reader only, so two processes polling the same bot take updates from
each other (Telegram answers one of them with a conflict error). Either make a second bot with BotFather (`/newbot`)
for the server, or never run `coach.bot.poll` on your laptop with the server's token while the server runs.

`exit` takes you back to your own user. The deploys never read, print, copy or change this file.

## 4. The GitHub secrets

In the repository: Settings, Secrets and variables, Actions, New repository secret.

| Secret | Value |
|---|---|
| `DEPLOY_HOST` | The server's IP address or hostname. |
| `DEPLOY_USER` | `deploy` |
| `DEPLOY_SSH_KEY` | The whole private key: `cat ~/.ssh/pocket-coach-deploy` on your computer, the BEGIN and END lines included. |
| `DEPLOY_PORT` | Optional: the server's SSH port, when it is not 22. |
| `DEPLOY_PATH` | Optional: the deploy folder, when it is not `pocket-coach` in the deploy user's home. |
| `DEPLOY_KNOWN_HOSTS` | Optional: the server's SSH host key, as `ssh-keygen -F <server>` prints it on your computer, which knows it from your own logins (`ssh-keygen -F '[<server>]:<port>'` for a port other than 22). |

Without `DEPLOY_KNOWN_HOSTS`, the first deploy accepts the host key the server shows and later deploys insist on that
key. If the server's key changes (a new server at the same address), set `DEPLOY_KNOWN_HOSTS`, or delete the
`deploy-known-hosts-...` entry under Actions, Caches.

Until `DEPLOY_HOST`, `DEPLOY_USER` and `DEPLOY_SSH_KEY` are all set, a deploy pushes the image and stops there, green,
with a notice.

## 5. The first deploy

The Deploy workflow acts once `.github/workflows/deploy.yml` is on `master`. On GitHub: Actions, Deploy, Run workflow,
branch `master`, commit left empty. When it is green, on the server (with your `WEB_PORT` in place of 8080):

```bash
curl -s http://127.0.0.1:8080/health
```

answers `{"ok":true,"content_version":N,"mode":"polling"}`. N is 0 on a database that has never had content loaded;
step 6 loads it, so try the bot in Telegram after that step.

## 6. The content, once

On the server, as the deploy user:

```bash
cd ~/pocket-coach
export IMAGE="$(cat running-image)"
docker compose run --rm web python -m coach.content.load --demo --allow-remote
```

This stores the demo pack (26 themes, 24 realistic exercises each, and the placement questions) as the next content
version of the Supabase database. A load replaces the content: every theme the pack does not hold is retired and
every exercise it leaves out is hidden. `--allow-remote` is needed because the database is not on this machine.

The load also stores the course of every other language that has live themes. Before the first load that does, check
that the version with several languages runs in both containers, `web` and `worker` (`docker compose ps` shows their
image): older code would put the new themes on every learner's map. A load that would leave out a language it stored
before is refused; `--drop-language LANG` allows it.

The health check now answers with a `content_version` one higher than before (1 on a database that had none), and
`/start` sent to the bot in Telegram is answered.

## 7. Day to day

Each `docker compose` command runs in `~/pocket-coach` after `export IMAGE="$(cat running-image)"`: `running-image`
holds the version that runs.

- **Logs**: `docker compose logs -f --tail 100 web worker`. A deploy that did not become healthy leaves its logs in
  `failed-deploy.log`, until a later one does. The logs hold less than 7 days, as the bot promises to those who delete
  their data (`compose.yaml`), and each deploy starts them anew.
- **After changing `.env`**: the containers read it only when they are created, so create them again:
  `docker compose up -d --force-recreate`.
- **Roll back to an earlier commit**: Actions, Deploy, Run workflow, with the commit's full SHA in "commit". It is
  deployed like any other, and the database keeps the migrations it has. The next push to `master` deploys `master`
  again, so revert the bad commit there as well.
  **Never roll back past the change that brought several languages once a load has stored Spanish or Chinese themes**:
  the older code would give them to learners of English, or fail. Mend the fault in a new commit and deploy that.
- **Stop the bot**: `docker compose stop`. It stays stopped after a reboot, until `docker compose start` or the next
  deploy. To keep deploys from starting it: Actions, Deploy, the `...` menu, Disable workflow.

## 8. Later: a webhook instead of polling

With a webhook, Telegram sends each update to the bot and delivers it again when the bot could not handle it, and the
bot keeps no request open to Telegram all the time. It needs a public HTTPS address, which Caddy on this server
provides. `bot.example.com` stands for the hostname you pick.

### The hostname

At GoDaddy: My Products, your domain, DNS, Add New Record: type `A`, name `bot` (for `bot.example.com`), value the
server's public IPv4 address, TTL as offered. After a few minutes `dig +short bot.example.com` on your computer prints
that address.

**Without a new hostname**: skip this. The bot can live under a path of a hostname Caddy already serves, such as
`https://example.com/pocket-coach/`; the last Caddy block below is for it. The webhook URL is then
`https://example.com/pocket-coach/telegram`, and the health check from outside is
`https://example.com/pocket-coach/health`.

### Caddy

Add one site block for the bot. Caddy fetches the HTTPS certificate itself, once the hostname points here.

**Caddy installed on the server** (its configuration in `/etc/caddy/Caddyfile`): add the block, then
`sudo systemctl reload caddy`. With another `WEB_PORT`, use that port.

```
bot.example.com {
	reverse_proxy 127.0.0.1:8080
}
```

**Caddy in a Docker container**: inside it `127.0.0.1` is Caddy's own container, so it reaches the bot over the
bot's Docker network instead. In Caddy's compose file, give the Caddy service that network as well as the ones it has
(a service without a `networks:` list has `default`):

```yaml
services:
  caddy:
    networks: [default, pocket-coach]

networks:
  pocket-coach:
    name: pocket-coach_default
    external: true
```

and forward to the bot's container by name, on its own port 8080 (`WEB_PORT` plays no part here):

```
bot.example.com {
	reverse_proxy pocket-coach-web-1:8080
}
```

The network exists from the first deploy (step 5) on, so restart Caddy with this change after it:
`docker compose up -d` in Caddy's folder. A Caddy container with `network_mode: host` takes the first block instead,
and nothing else changes.

**Under a path of a hostname Caddy already serves** (no new hostname): add these three lines inside that hostname's
existing block and leave the rest of the block as it is. `handle_path` removes `/pocket-coach` before forwarding, so
the bot still receives `/telegram` and `/health`; every other request goes to the other project as before. With Caddy
in Docker, the target is `pocket-coach-web-1:8080` and the network change above applies.

```
example.com {
	handle_path /pocket-coach/* {
		reverse_proxy 127.0.0.1:8080
	}
	# ...what the block already holds
}
```

With each request Caddy passes on the address it comes from (`X-Forwarded-For`). The phone app's interface counts
strangers by it, so another proxy in Caddy's place must send it too: without it they all count as one.

### The two lines of `.env`

As the deploy user (`sudo -iu deploy`, then `cd ~/pocket-coach && nano .env`), fill in the two empty lines:

```bash
COACH_WEBHOOK_URL='https://bot.example.com/telegram'
# Make one with: openssl rand -hex 32
COACH_WEBHOOK_SECRET='<64 hex characters>'
```

Then create the containers again so that they read it:

```bash
export IMAGE="$(cat running-image)"
docker compose up -d --force-recreate
```

The bot sets its webhook as it starts, and `curl -s http://127.0.0.1:8080/health` answers
`{"ok":true,"content_version":...,"mode":"webhook"}`. Set both lines or neither: with one alone the bot refuses to
start, and its log names the one missing.

Emptying the two lines again (`''`) and creating the containers again goes back to polling: the bot deletes its
webhook as it starts, keeping the updates that were waiting.

## 9. Later: the night's writing for learners' own topics

The worker can have OpenAI write, each night from 00:10 UTC, exercises set in the topics learners typed themselves
(the README's "Writing each night for learners' own topics" says how). **It stays off until `.env` holds the key and
the night's limit below**: without them the worker builds no OpenAI client and writes nothing for it, and its log says
`the night's writing is off` with the reason.

As the deploy user (`sudo -iu deploy`, then `cd ~/pocket-coach && nano .env`), add these lines:

```bash
# The OpenAI key of the content project: the night spends from it.
COACH_OPENAI_CONTENT_KEY='sk-...'
# The night's limit, in tokens: at or below the large models' free pool for a day.
COACH_NIGHT_TOKENS='250000'
```

- The checks use the writer's model, `gpt-5.4`, unless `COACH_AI_CHECKER_MODEL` names another; leave it so. With one
  model every call of the night (writing, the screening of each topic, the checks of each exercise) counts against
  `COACH_NIGHT_TOKENS`, and `COACH_NIGHT_CHECK_TOKENS` is not used: setting it to `0` does not turn the night off.
- To turn the night off again, set `COACH_NIGHT_TOKENS` to `0` (or remove the key). The OpenAI project's own spending
  limit stays the real stop either way.
- **The checks on a small model, later, and only after a calibration.** Set a small checker model (such as
  `gpt-5.4-mini`, whose free pool is far larger) only once the calibration command has shown that it catches what the
  large model catches, check by check. Run it on the server with its own limit (it spends real tokens, from the small
  models' pool):

  ```bash
  docker compose run --rm worker python -m coach.pipeline.calibrate --checker gpt-5.4-mini --good 20 \
    --max-tokens 200000 --allow-remote
  ```

  Then, if it does, add both lines: with a checker model of its own the checks count against their own limit, which
  must then be above 0, or the night stays off.

  ```bash
  COACH_AI_CHECKER_MODEL='gpt-5.4-mini'
  COACH_NIGHT_CHECK_TOKENS='2500000'
  ```

Then create the containers again so that they read it:

```bash
export IMAGE="$(cat running-image)"
docker compose up -d --force-recreate
```

The worker's log says, at each night's end, how it ended (`finished`, `budget`, `quota`, `late` or `error`) with the
night's report, including what each pool spent: `docker compose logs --tail 200 worker`. To run tonight's night once
by hand (it does nothing when it has ended already, or while the worker is writing it):
`docker compose run --rm worker python -m coach.pipeline.night --allow-remote`.

## 10. Later: the phone app

The app reaches the coach at a public HTTPS address: the hostname and the Caddy block of section 8, which serve it with
or without a webhook. To give out nothing but what the app needs, forward its interface and the page on people's data
alone, and `/telegram`, where the webhook arrives; without one nothing answers there:

```
bot.example.com {
	@app path /v1/* /privacy /telegram
	handle @app {
		reverse_proxy 127.0.0.1:8080
	}
}
```

Then turn both on with two lines in `.env`, and create the containers again as in section 8:

```bash
# How many learners may start in the app without Telegram; 0 lets in only learners of the bot, with a code.
COACH_APP_LIMIT='100'
# Where people write about their data: an e-mail address, or a Telegram name such as @name. It is shown to everybody.
COACH_CONTACT='hello@example.com'
```

`curl -s https://bot.example.com/v1/hello` answers `{"open":true,"bot":"...","min_version":"0.1.0"}`, and
`https://bot.example.com/privacy` shows the page. The address goes into the app when it is built (`app/README.md`), and
the page's into both stores. An empty line turns either of them off again; it deletes nobody.

If a store, or the owner of a game, objects to the names of games in the app, one more line in `.env` hides them all there
once the containers are created again as in section 8, without a new version of the app; `all` in place of `app` hides
them in the bot too (the main README, "The names of games"):

```bash
COACH_HIDE_GAME_NAMES='app'
```
