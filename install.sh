#!/usr/bin/env bash
# Fresh portable installation: Mac Intel, Mac Apple Silicon, Linux.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
umask 077
web=8090
manager=8091
platform=""
chosen_web=0
chosen_manager=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --web-port) [[ $# -gt 1 ]] || exit 2; web=$2; chosen_web=1; shift 2 ;;
    --manager-port) [[ $# -gt 1 ]] || exit 2; manager=$2; chosen_manager=1; shift 2 ;;
    --platform) [[ $# -gt 1 ]] || exit 2; platform=$2; shift 2 ;;
    -h|--help) echo 'Usage: bash install.sh [--web-port 8090] [--manager-port 8091] [--platform linux/amd64|linux/arm64]'; exit 0 ;;
    *) echo "Unknown installer option: $1" >&2; exit 2 ;;
  esac
done
die(){ printf '%s\n' "$*" >&2; exit 1; }
valid_port(){ [[ "$1" =~ ^[1-9][0-9]{3,4}$ ]] && (( 10#$1 >= 1024 && 10#$1 <= 65535 )); }
valid_port "$web" && valid_port "$manager" && [[ "$web" != "$manager" ]] || die 'Choose two different numeric ports from 1024 to 65535.'
command -v docker >/dev/null || die 'Install Docker Desktop (Mac) or Docker Engine + Compose v2 (Linux) first.'
docker compose version >/dev/null || die 'Docker Compose v2 is required.'
[[ -z "${DOCKER_HOST:-}" ]] || die 'Use your local Docker context; unset DOCKER_HOST before installing.'
host=$(docker context inspect --format '{{.Endpoints.docker.Host}}') || die 'Could not inspect Docker context.'
[[ "$host" == unix://* ]] || die 'This installer must target a local Linux-container Docker daemon.'
# Docker Desktop's engine may be starting or stuck. Don't sit silently forever.
printf 'Checking the local Docker engine (up to 30 seconds)…\n'
engine_file=$(mktemp)
docker info --format '{{.OSType}}/{{.Architecture}}' >"$engine_file" &
engine_pid=$!
start=$SECONDS
while kill -0 "$engine_pid" 2>/dev/null; do
  if (( SECONDS - start >= 30 )); then
    kill "$engine_pid" 2>/dev/null || true
    rm -f "$engine_file"
    die 'Docker did not respond. Open Docker Desktop, wait until the engine is running, or restart Docker Desktop normally. Do not delete volumes.'
  fi
  sleep 1
done
if ! wait "$engine_pid"; then
  rm -f "$engine_file"
  die 'Start Docker, then run this installer again.'
fi
engine=$(cat "$engine_file")
rm -f "$engine_file"
# Check the host filesystem used for the source, without assuming the Docker VM
# disk image is on that drive. Docker Desktop storage limits are separate.
available_kib=$(df -Pk . | awk 'END {print $4}')
if [[ "$available_kib" =~ ^[0-9]+$ ]]; then
  available_gib=$((available_kib / 1048576))
  printf 'Available space on installation drive: %s GiB.\n' "$available_gib"
  ((available_gib >= 10)) || die 'Less than 10 GiB free. Free space before building (30 GiB or more is recommended). Do not prune volumes.'
  if ((available_gib < 30)); then
    printf 'Warning: less than 30 GiB free. First builds may need more space. Check Docker Desktop disk storage too.\n' >&2
  fi
else
  printf 'Warning: unable to measure available host disk space. Check that at least 30 GiB is free.\n' >&2
fi
printf 'Docker Desktop users: ensure its virtual disk has enough free capacity as well.\n'
case "$engine" in
  linux/aarch64|linux/arm64) native=linux/arm64 ;;
  linux/x86_64|linux/amd64) native=linux/amd64 ;;
  *) die "Unsupported Docker engine platform: $engine" ;;
esac
[[ -z "$platform" || "$platform" == linux/amd64 || "$platform" == linux/arm64 ]] || die 'Only linux/amd64 and linux/arm64 are supported.'
# Do not let a shell's exported values override this project's dedicated env file.
unset FHP_PLATFORM FHP_WEB_PORT FHP_MANAGER_PORT FHP_DB_PASSWORD FHP_JWT_SECRET FHP_MEILI_KEY FHP_LLM_BASE_URL FHP_LLM_API_KEY FHP_LLM_MODEL FHP_ASSISTANT_MODEL || true
envfile=.env.personal
env_value(){ awk -F= -v key="$1" '$1==key {sub(/^[^=]*=/,""); print; exit}' "$envfile"; }
if [[ ! -e "$envfile" ]]; then
  volumes=$(docker volume ls --filter label=com.docker.compose.project=freehire-personal --format '{{.Name}}')
  containers=$(docker ps -a --filter label=com.docker.compose.project=freehire-personal --format '{{.Names}}')
  [[ -z "$volumes$containers" ]] || die 'Existing freehire-personal data found without its configuration. Use the original installation folder or restore its .env.personal; refusing to replace credentials.'
  platform=${platform:-$native}
  random(){ od -An -N32 -tx1 /dev/urandom | tr -d '[:space:]'; }
  tmp=$(mktemp .env.personal.XXXXXX)
  trap 'rm -f -- "$tmp"' EXIT
  printf '%s\n' "FHP_PLATFORM=$platform" "FHP_WEB_PORT=$web" "FHP_MANAGER_PORT=$manager" \
      "FHP_DB_PASSWORD=$(random)" "FHP_JWT_SECRET=$(random)" "FHP_MEILI_KEY=$(random)" \
      'FHP_LLM_BASE_URL=' 'FHP_LLM_API_KEY=' 'FHP_LLM_MODEL=' 'FHP_ASSISTANT_MODEL=' > "$tmp"
  ln "$tmp" "$envfile" || die 'Configuration already exists; refusing to overwrite it.'
  rm -f -- "$tmp"
  trap - EXIT
else
  [[ -f "$envfile" ]] || die 'Configuration must be a regular file.'
  stored_web=$(env_value FHP_WEB_PORT); stored_manager=$(env_value FHP_MANAGER_PORT); stored_platform=$(env_value FHP_PLATFORM)
  [[ $chosen_web == 0 || "$web" == "$stored_web" ]] || die 'This installation already has a web port. Restore the original port or edit its .env.personal deliberately.'
  [[ $chosen_manager == 0 || "$manager" == "$stored_manager" ]] || die 'This installation already has a manager port.'
  [[ -z "$platform" || "$platform" == "$stored_platform" ]] || die 'This installation already has a platform. Do not change the database architecture in place.'
  web=$stored_web; manager=$stored_manager; platform=$stored_platform
fi
valid_port "$web" && valid_port "$manager" && [[ "$web" != "$manager" ]] || die 'Invalid saved port configuration.'
[[ "$platform" == linux/amd64 || "$platform" == linux/arm64 ]] || die 'Invalid saved platform.'
for secret in FHP_DB_PASSWORD FHP_JWT_SECRET FHP_MEILI_KEY; do
  value=$(env_value "$secret")
  [[ "$value" =~ ^[a-f0-9]{64}$ ]] || die "Missing or invalid $secret; restore the original .env.personal."
done
chmod 600 "$envfile"
compose=(docker compose --project-name freehire-personal --env-file "$envfile" -f compose.portable.yml)
"${compose[@]}" config --quiet
printf '\nBuilding for %s. First build may take many minutes, depending on your computer and internet connection.\n' "$platform"
"${compose[@]}" pull db redis meilisearch s3 s3-init
"${compose[@]}" build app web
printf '\nStarting private services and preparing the database/index…\n'
# Ensure no manager is using the index during one-shot setup. Reuse its settings/volumes.
"${compose[@]}" stop personal-sync
"${compose[@]}" rm -f setup
"${compose[@]}" up -d --no-build
# App/DB readiness is in Compose; check browser ports directly too.
if command -v curl >/dev/null; then
  ok=0
  for ((i=0;i<90;i++)); do
    if curl --noproxy '*' -fsS --max-time 4 "http://localhost:$web/health" >/dev/null && \
       curl --noproxy '*' -fsS --max-time 4 "http://localhost:$manager/api/state" >/dev/null; then ok=1; break; fi
    sleep 2
  done
  ((ok)) || die 'Browser services are not ready. Check docker compose logs (see README-PORTABLE.md).'
fi
"${compose[@]}" ps -a
printf '\nFreeHire: http://localhost:%s\nSync Manager: http://localhost:%s\nOpen the Sync Manager and add your first personal search.\n' "$web" "$manager"
