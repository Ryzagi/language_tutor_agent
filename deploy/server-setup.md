# Server setup

The one-time steps that let a push to `master` deploy the bot to your server (the README's "Deploy" section says what
each deploy does). Do them in this order. `bot.example.com` stands for the hostname you pick, `<server>` for the
server's IP address, and `deploy` is the user the deploys log in as.

## 1. The hostname

At GoDaddy: My Products, your domain, DNS, Add New Record: type `A`, name `bot` (for `bot.example.com`), value the
server's public IPv4 address, TTL as offered. After a few minutes `dig +short bot.example.com` on your computer prints
that address.

## 2. Docker

On the server, `docker --version && docker compose version` prints both versions when Docker is there. If not, on
Ubuntu or Debian Docker's official script installs both:

```bash
curl -fsSL https://get.docker.com | sudo sh
```

## 3. The deploy user and its key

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
container list. The private half, `~/.ssh/pocket-coach-deploy`, goes into a GitHub secret in step 6 and nowhere else.

## 4. The deploy folder and its `.env`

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
# A bot made for production with BotFather (/newbot), never the development bot: a bot answers either a webhook or
# long polling, not both.
COACH_BOT_TOKEN='<token from BotFather>'
# Supabase, Connect, Session pooler: port 5432, never 6543. The password is the database password.
COACH_DATABASE_URL='postgresql://postgres.<project-ref>:<password>@aws-<n>-<region>.pooler.supabase.com:5432/postgres'
COACH_WEBHOOK_URL='https://bot.example.com/telegram'
# Make one with: openssl rand -hex 32
COACH_WEBHOOK_SECRET='<64 hex characters>'
# Optional: your Telegram user id, the chat for admin messages.
COACH_ADMIN_CHAT_ID=''
# Optional: the closed-beta limit, 200 when empty.
COACH_BETA_LIMIT=''
# The port on the server's loopback that Caddy forwards to; change it only when 8080 is taken.
WEB_PORT='8080'
```

`exit` takes you back to your own user. The deploys never read, print, copy or change this file.

## 5. Caddy

Add one site block for the bot. Caddy fetches the HTTPS certificate itself, once the hostname of step 1 points here.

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

The network exists from the first deploy (step 7) on, so restart Caddy with this change after it:
`docker compose up -d` in Caddy's folder. A Caddy container with `network_mode: host` takes the first block instead,
and nothing else changes.

## 6. The GitHub secrets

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

## 7. The first deploy

The Deploy workflow acts once `.github/workflows/deploy.yml` is on `master`. On GitHub: Actions, Deploy, Run workflow,
branch `master`, commit left empty. When it is green, `https://bot.example.com/health` answers `{"ok":true,...}`.

## 8. The content, once

On the server, as the deploy user:

```bash
cd ~/pocket-coach
export IMAGE="$(cat running-image)"
docker compose run --rm web python -m coach.content.load --demo --allow-remote
```

This stores the demo pack (26 themes, 20 realistic exercises each, and the placement questions) as the next content
version of the Supabase database. A load replaces the content: every theme the pack does not hold is retired and
every exercise it leaves out is hidden. `--allow-remote` is needed because the database is not on this machine.

## 9. Day to day

Each `docker compose` command runs in `~/pocket-coach` after `export IMAGE="$(cat running-image)"`: `running-image`
holds the version that runs.

- **Logs**: `docker compose logs -f --tail 100 web worker`. A deploy that did not become healthy leaves its logs in
  `failed-deploy.log`.
- **Roll back to an earlier commit**: Actions, Deploy, Run workflow, with the commit's full SHA in "commit". It is
  deployed like any other, and the database keeps the migrations it has. The next push to `master` deploys `master`
  again, so revert the bad commit there as well.
- **Stop the bot**: `docker compose stop`. It stays stopped after a reboot, until `docker compose start` or the next
  deploy. To keep deploys from starting it: Actions, Deploy, the `...` menu, Disable workflow.
