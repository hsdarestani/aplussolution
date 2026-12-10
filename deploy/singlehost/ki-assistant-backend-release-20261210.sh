#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
cd /opt/aplussolution
: "$RELEASE_ID" "$BACKEND_IMAGE" "$TRANSFER"
[[ "$RELEASE_ID" =~ ^[0-9]+$ && "$BACKEND_IMAGE" =~ @sha256:[a-f0-9]{64}$ ]]
exec 8>/var/lock/aplus-bluegreen.lock
flock -n 8
exec 7>/var/lock/aplus-ki-production-release.lock
flock -n 7
test ! -e /var/lock/aplus-maintenance-block
test -s .env && test -s docker-compose.override.yml
archive="/opt/aplus-release-$RELEASE_ID"
test ! -e "$archive"
ready=https://app.aplus-solution.de/api/status/ready/
origin=(curl -fsS --connect-timeout 3 --max-time 12 --resolve app.aplus-solution.de:443:127.0.0.1)
mem() { awk '/^MemAvailable:/ {print int($2/1024)}' /proc/meminfo; }
old_backend="$(docker compose ps -q backend)"
old_image="$(docker inspect -f '{{.Image}}' "$old_backend")"
for svc in db redis backend frontend caddy celery celery-beat; do
  cid="$(docker compose ps -q "$svc")"
  test -n "$cid" && test "$(docker inspect -f '{{.State.Running}}' "$cid")" = true
done
"${origin[@]}" "$ready" | grep -Eq '"status"[[:space:]]*:[[:space:]]*"ok"'
test "$(docker compose exec -T db sh -ec 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "select not pg_is_in_recovery()"' </dev/null)" = t
test "$(df -Pm /var/lib/docker | awk 'END{print $4}')" -ge 3000
docker compose exec -T backend python manage.py migrate --check </dev/null
docker compose exec -T backend python -c 'import hashlib,json,pathlib,sys; m=json.load(sys.stdin); bad=[p for p,h in m.items() if not pathlib.Path("/app",p).is_file() or hashlib.sha256(pathlib.Path("/app",p).read_bytes()).hexdigest()!=h]; print("UNRELATED_SOURCE_MISMATCH_COUNT="+str(len(bad))); assert not bad' < "$TRANSFER/baseline.json"
docker image inspect "$BACKEND_IMAGE" >/dev/null
stage_ids="$TRANSFER/staging.ids"
stage_timer="aplus-ki-fix-staging-restore-$RELEASE_ID"
primary_timer="aplus-ki-fix-primary-restore-$RELEASE_ID"
paused=0
resume=0
switched=0
verified=0
touch "$stage_ids"
cat > "$TRANSFER/resume-stage.sh" <<'STAGING'
#!/usr/bin/env bash
set -euo pipefail
while IFS= read -r id; do
  [[ "$id" =~ ^[a-f0-9]{64}$ ]]
  test "$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' "$id")" = aplus_staging
  if test "$(docker inspect -f '{{.State.Running}}' "$id")" != true; then docker start "$id" </dev/null >/dev/null; fi
  test "$(docker inspect -f '{{.State.Running}}' "$id")" = true
done < <(tac "$1")
STAGING
cleanup() {
  local status=$? failures=0
  trap - EXIT INT TERM
  if (( verified == 0 && switched == 1 )) && test -s "$archive/old-production-override.yml" && test -s "$archive/rollback.yml"; then
    install -m 600 "$archive/old-production-override.yml" docker-compose.override.yml || failures=1
    if test "$(docker inspect -f '{{.Image}}' "$(docker compose ps -q backend)" 2>/dev/null)" != "$old_image"; then
      timeout 180 docker compose -f docker-compose.yml -f "$archive/old-production-override.yml" -f "$archive/rollback.yml" up -d --no-deps --no-build --pull never backend </dev/null || failures=1
    fi
    "${origin[@]}" --retry 5 --retry-delay 2 --retry-all-errors "$ready" >/dev/null || failures=1
    test "$(docker inspect -f '{{.Image}}' "$(docker compose ps -q backend)")" = "$old_image" || failures=1
    echo "BACKEND_ROLLBACK_ERRORS=$failures"
  fi
  if (( resume )); then
    if systemctl start aplus-primary-ensure.timer; then systemctl stop "$primary_timer.timer" || true; else failures=1; fi
  fi
  if (( paused )); then
    if bash "$TRANSFER/resume-stage.sh" "$stage_ids"; then systemctl stop "$stage_timer.timer" || true; echo STAGING_RESTORED; else failures=1; fi
  fi
  if (( failures )); then exit 4; fi
  exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT TERM
echo "AVAILABLE_RAM_BEFORE_MB=$(mem)"
if (( $(mem) < 850 )); then
  systemd-run --quiet --unit="$stage_timer" --on-active=12m /bin/bash "$TRANSFER/resume-stage.sh" "$stage_ids"
  paused=1
  for svc in staging_celery staging_celery_beat staging_celery-beat staging_backend staging_frontend staging_redis staging_db; do
    (( $(mem) >= 850 )) && break
    for id in $(docker ps -q --no-trunc --filter label=com.docker.compose.project=aplus_staging --filter "label=com.docker.compose.service=$svc"); do
      test "$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' "$id")" = aplus_staging
      test "$(docker inspect -f '{{index .Config.Labels "com.docker.compose.service"}}' "$id")" = "$svc"
      printf '%s\n' "$id" >> "$stage_ids"
      timeout 30 docker stop -t 20 "$id" </dev/null >/dev/null
    done
  done
fi
echo "AVAILABLE_RAM_RELEASE_MB=$(mem)"
(( $(mem) >= 750 ))
printf 'services:\n  backend:\n    image: %s\n' "$BACKEND_IMAGE" > "$TRANSFER/candidate.yml"
timeout 70 docker compose -f docker-compose.yml -f docker-compose.override.yml -f "$TRANSFER/candidate.yml" run --rm --no-deps --pull never -T --entrypoint python -e 'PGOPTIONS=-c default_transaction_read_only=on -c statement_timeout=10000' backend manage.py migrate --check </dev/null
if systemctl is-active --quiet aplus-primary-ensure.timer; then
  systemd-run --quiet --unit="$primary_timer" --on-active=10m /bin/systemctl start aplus-primary-ensure.timer
  resume=1
  systemctl stop aplus-primary-ensure.timer
  for attempt in {1..30}; do
    case "$(systemctl show aplus-primary-ensure.service -p ActiveState --value)" in inactive|failed) break;; esac
    sleep 1
  done
  case "$(systemctl show aplus-primary-ensure.service -p ActiveState --value)" in inactive|failed) ;; *) exit 2;; esac
fi
switched=1
timeout 500 bash "$TRANSFER/backend-release.sh" release </dev/null
test "$(docker inspect -f '{{.Config.Image}}' "$(docker compose ps -q backend)")" = "$BACKEND_IMAGE"
docker compose exec -T backend python manage.py migrate --check </dev/null
timeout 90 docker compose exec -T backend python manage.py shell < "$TRANSFER/verify-ki-assistant-fix-20261210.py"
if (( resume )); then
  systemctl start aplus-primary-ensure.timer
  sleep 22
  test "$(docker inspect -f '{{.Config.Image}}' "$(docker compose ps -q backend)")" = "$BACKEND_IMAGE"
fi
"${origin[@]}" "$ready" | grep -Eq '"status"[[:space:]]*:[[:space:]]*"ok"'
curl -fsS --max-time 15 "$ready" | grep -Eq '"status"[[:space:]]*:[[:space:]]*"ok"'
if (( paused )); then bash "$TRANSFER/resume-stage.sh" "$stage_ids"; fi
verified=1
echo KI_ASSISTANT_BACKEND_PRODUCTION_VERIFIED
