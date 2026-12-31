#!/usr/bin/env bash
# The deploy's steps on the server, run by .github/workflows/deploy.yml over SSH:
#
#   bash remote.sh <deploy folder> <image reference> <registry user> <image digest>     the registry token on stdin
#
# The workflow has copied deploy/compose.yaml into the deploy folder as compose.next.yaml, and this script beside it.
# The script pulls the image by its digest, so that it runs exactly what the workflow built even if the tag was pushed
# again meanwhile, waits until the database has every migration the image ships, starts the new version
# and waits for it to become healthy; when it does not, it puts the previous version back. compose.yaml and
# running-image always describe the version that runs. The script never reads, prints or changes .env: docker compose
# hands it to the containers. It prints nothing secret either, as its output lands in the workflow's public log.
set -euo pipefail
umask 077 # what it writes here (running-image, failed-deploy.log) is the deploy user's alone

SCHEMA_WAIT_SECONDS=300
HEALTH_WAIT_SECONDS=90
KEEP_IMAGES=3

fail() {
  echo "::error::$*"
  exit 1
}

[ $# -eq 4 ] ||
  fail "usage: remote.sh <deploy folder> <image reference> <registry user> <image digest>, the registry token on stdin"
deploy_path=$1
image=$2
registry_user=$3
digest=$4
registry=${image%%/*}
repository=${image%:*}

IFS= read -r registry_token || fail "no registry token on stdin"
exec </dev/null # nothing below can read the token by accident

cd "$deploy_path"
[ -f .env ] || fail "$deploy_path/.env does not exist: create it as deploy/server-setup.md says"
[ -f compose.next.yaml ] || fail "$deploy_path/compose.next.yaml is missing: the workflow copies it there first"
docker compose version >/dev/null || fail "docker compose does not run here: see step 2 of deploy/server-setup.md"

# The job's own token logs Docker in for this pull only, in a config folder of its own that goes when the script
# ends, so no credential stays on the server.
docker_config=$(mktemp -d)
trap 'rm -rf "$docker_config"' EXIT
printf '%s\n' "$registry_token" |
  DOCKER_CONFIG=$docker_config docker login "$registry" --username "$registry_user" --password-stdin >/dev/null
unset registry_token
echo "pulling $image ($digest)"
DOCKER_CONFIG=$docker_config docker pull --quiet "$repository@$digest"
DOCKER_CONFIG=$docker_config docker logout "$registry" >/dev/null
# From here on the image goes by its tag, which on this server names the content just pulled by digest; compose
# never pulls (the image is here), so nothing pushed to the registry later can take its place.
docker tag "$repository@$digest" "$image"
docker image rm "$repository@$digest" >/dev/null 2>&1 || true # drop the digest's name; the tag keeps the image

# Supabase applies the migrations when master changes, maybe later than this runs: the check waits for them.
IMAGE=$image docker compose -f compose.next.yaml run --rm --no-deps -T worker \
  python -m coach.store.schema --wait "$SCHEMA_WAIT_SECONDS" ||
  fail "the database does not have every migration of $image (see above): the running version was left as it is"

previous=$(cat running-image 2>/dev/null || true)
echo "starting $image"
if IMAGE=$image docker compose -f compose.next.yaml up --detach --remove-orphans --wait \
  --wait-timeout "$HEALTH_WAIT_SECONDS"; then
  mv compose.next.yaml compose.yaml
  printf '%s\n' "$image" >running-image
  rm -f failed-deploy.log # what an earlier version left when it failed: its lines name chats
else
  IMAGE=$image docker compose -f compose.next.yaml ps --all
  # Its logs stay on the server, where nobody else reads them; putting the previous version back would remove them.
  IMAGE=$image docker compose -f compose.next.yaml logs --no-color --timestamps >failed-deploy.log 2>&1 ||
    echo "could not save the logs of $image"
  failed="$image did not become healthy within $HEALTH_WAIT_SECONDS seconds (logs: $deploy_path/failed-deploy.log)"
  if [ -n "$previous" ] && [ -f compose.yaml ]; then
    echo "putting $previous back"
    IMAGE=$previous docker compose up --detach --remove-orphans --wait --wait-timeout "$HEALTH_WAIT_SECONDS" ||
      fail "$failed, and $previous, put back after it, did not become healthy either"
    fail "$failed: $previous runs again"
  fi
  IMAGE=$image docker compose -f compose.next.yaml stop
  fail "$failed: no earlier version is known here, so the bot is stopped"
fi

# The newest images of the repository stay, for a quick way back; older ones go.
docker image ls --format '{{.CreatedAt}}\t{{.Repository}}:{{.Tag}}' "$repository" | sort -r | cut -f 2 |
  tail -n "+$((KEEP_IMAGES + 1))" | while IFS= read -r old; do
  [ "$old" = "$image" ] || docker image rm "$old" >/dev/null || echo "could not remove $old"
done

echo "deployed $image"
