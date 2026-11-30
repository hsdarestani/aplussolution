#!/usr/bin/env bash
set -euo pipefail
umask 077
runtime=/opt/aplussolution-staging/ki-runtime
cd "$runtime"
test -s backend.env && test -s image.env
current="$(sed -n 's/^OPENAI_API_KEY=//p' backend.env)"
if [[ -n "$current" ]]; then
  echo 'Staging already has a provider credential.'
  exit 0
fi
# The owner approved reusing the existing provider credential server-side.
# Identify the exact running production backend and read only its provider key.
production_backend="$(cd /opt/aplussolution && docker compose ps -q backend)"
test -n "$production_backend"
credential="$(docker inspect -f '{{json .Config.Env}}' "$production_backend" | python3 -c '
import json, sys
env = dict(item.split("=", 1) for item in json.load(sys.stdin) if "=" in item)
print(env.get("OPENAI_API_KEY") or env.get("WIW_OPENAI_KEY") or "")
')"
if [[ ! "$credential" =~ ^[A-Za-z0-9_-]+$ ]]; then
  echo 'No usable OpenAI credential was found in the existing backend runtime.' >&2
  exit 1
fi
tmp="$(mktemp "$runtime/backend.env.XXXXXX")"
trap 'rm -f "$tmp"' EXIT
sed '/^OPENAI_API_KEY=/d' backend.env > "$tmp"
printf 'OPENAI_API_KEY=%s\n' "$credential" >> "$tmp"
mv "$tmp" backend.env
dc=(docker compose -p aplus_staging --env-file image.env -f staging.compose.yml)
"${dc[@]}" up -d --no-deps --no-build --force-recreate staging_backend
for n in $(seq 1 25); do
  if "${dc[@]}" exec -T staging_backend curl -fsS http://127.0.0.1:8000/api/status/ready/ >/dev/null 2>&1; then
    echo 'STAGING_PROVIDER=ready'
    exit 0
  fi
  sleep 2
done
exit 1
