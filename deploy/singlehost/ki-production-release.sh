#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
cd /opt/aplussolution
: "$RELEASE_ID" "$RELEASE_SHA" "$BACKEND_IMAGE" "$INDEX_SHA256" "$TRANSFER"
[[ "$RELEASE_ID" =~ ^[0-9]+$ && "$RELEASE_SHA" =~ ^[a-f0-9]{40}$ && "$INDEX_SHA256" =~ ^[a-f0-9]{64}$ && "$BACKEND_IMAGE" == *@sha256:* ]]
exec 8>/var/lock/aplus-bluegreen.lock
flock -n 8
exec 7>/var/lock/aplus-ki-production-release.lock
flock -n 7
test ! -e /var/lock/aplus-maintenance-block
ready_url=https://app.aplus-solution.de/api/status/ready/
origin=(curl -fsS --connect-timeout 3 --max-time 12 --resolve app.aplus-solution.de:443:127.0.0.1)
mem() { awk '/^MemAvailable:/ {print int($2/1024)}' /proc/meminfo; }
archive="/opt/aplus-release-$RELEASE_ID"
backup="/opt/aplus-ki-production-backups/46444538983"
root=/usr/share/nginx/html
web_archive="/opt/aplussolution-frontend-releases/$RELEASE_SHA"
stage_ids="$TRANSFER/staging.ids"
stage_timer="aplus-ki-staging-restore-$RELEASE_ID"
primary_timer="aplus-ki-primary-restore-$RELEASE_ID"
frontend_attempted=0
assistant_enabled=0
switched=0
resume=0
verified=0
stage_started=0

backend_cid="$(docker compose ps -q backend </dev/null)"
frontend_cid="$(docker compose ps -q frontend </dev/null)"
test -n "$backend_cid" && test -n "$frontend_cid"
old_backend_image="$(docker inspect -f '{{.Image}}' "$backend_cid")"
old_web_hash="$(docker exec "$frontend_cid" sha256sum "$root/index.html" | awk '{print $1}')"
for svc in db redis backend frontend caddy celery celery-beat; do
  cid="$(docker compose ps -q "$svc" </dev/null)"
  test -n "$cid" && test "$(docker inspect -f '{{.State.Running}}' "$cid")" = true
done
"${origin[@]}" "$ready_url" | grep -Eq '"status"[[:space:]]*:[[:space:]]*"ok"'
test "$(docker compose exec -T db sh -ec 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "select not pg_is_in_recovery()"' </dev/null)" = t
test "$(df -Pm /var/lib/docker | awk 'END{print $4}')" -ge 3000
(cd "$backup" && sha256sum -c database.sha256)
docker image inspect "$BACKEND_IMAGE" >/dev/null
test ! -e "$archive" && test ! -e "/tmp/aplus-frontend-$RELEASE_SHA.tar.gz"
if test -e "$web_archive"; then
  test -s "$web_archive/previous/index.html"
  test "$(sha256sum "$web_archive/previous/index.html" | awk '{print $1}')" = "$old_web_hash"
  mv "$web_archive" "$TRANSFER/previous-rolled-back-web-release"
fi
test -s "$TRANSFER/web.tar.gz"
docker exec "$frontend_cid" test -w "$root"
docker compose exec -T backend python manage.py migrate --check </dev/null

cat > "$TRANSFER/resume-stage.sh" <<'STAGING'
#!/usr/bin/env bash
set -euo pipefail
while IFS= read -r id; do
  [[ "$id" =~ ^[0-9a-f]{64}$ ]]
  test "$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' "$id")" = aplus_staging
  if test "$(docker inspect -f '{{.State.Running}}' "$id")" != true; then
    docker start "$id" </dev/null >/dev/null
  fi
  test "$(docker inspect -f '{{.State.Running}}' "$id")" = true
done < <(tac "$1")
STAGING
touch "$stage_ids"
cleanup() {
  local status=$? failures=0
  trap - EXIT INT TERM
  if (( verified == 0 )); then
    if (( frontend_attempted )) && test -s "$web_archive/previous/index.html"; then
      docker cp "$web_archive/previous/." "$frontend_cid:$root/" || failures=1
      test "$(docker exec "$frontend_cid" sha256sum "$root/index.html" | awk '{print $1}')" = "$old_web_hash" || failures=1
      echo "FRONTEND_ROLLBACK_ERRORS=$failures"
    fi
    if (( assistant_enabled )); then
      docker compose exec -T backend python manage.py shell -c 'from core.models import AssistantConfiguration as C; C.objects.filter(pk=1).update(enabled=False)' </dev/null || failures=1
    fi
    if (( switched )) && test -s "$archive/old-production-override.yml" && test -s "$archive/rollback.yml"; then
      install -m 600 "$archive/old-production-override.yml" docker-compose.override.yml || failures=1
      if test "$(docker inspect -f '{{.Image}}' "$(docker compose ps -q backend </dev/null)" 2>/dev/null)" != "$old_backend_image"; then
        timeout 180 docker compose -f docker-compose.yml -f "$archive/old-production-override.yml" -f "$archive/rollback.yml" up -d --no-deps --no-build --pull never backend </dev/null || failures=1
      fi
      "${origin[@]}" --retry 5 --retry-delay 2 --retry-all-errors "$ready_url" >/dev/null || failures=1
      test "$(docker inspect -f '{{.Image}}' "$(docker compose ps -q backend </dev/null)")" = "$old_backend_image" || failures=1
      echo "BACKEND_ROLLBACK_ERRORS=$failures"
    fi
  fi
  if (( resume )); then
    if systemctl start aplus-primary-ensure.timer; then
      systemctl stop "$primary_timer.timer" || true
    else
      failures=1
    fi
  fi
  if (( stage_started )); then
    if bash "$TRANSFER/resume-stage.sh" "$stage_ids"; then
      systemctl stop "$stage_timer.timer" || true
      echo STAGING_CONTAINERS_RESTORED=yes
    else
      failures=1
    fi
  fi
  rm -f "/tmp/aplus-frontend-$RELEASE_SHA.tar.gz"
  if (( failures )); then exit 4; fi
  exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT TERM

echo "LOW_RAM_BASELINE_MB=$(mem)"
systemd-run --quiet --unit="$stage_timer" --on-active=12m /bin/bash "$TRANSFER/resume-stage.sh" "$stage_ids"
stage_started=1
for svc in staging_celery staging_celery_beat staging_celery-beat staging_backend staging_frontend staging_redis staging_db; do
  for id in $(docker ps -q --no-trunc --filter label=com.docker.compose.project=aplus_staging --filter "label=com.docker.compose.service=$svc"); do
    test "$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' "$id")" = aplus_staging
    test "$(docker inspect -f '{{index .Config.Labels "com.docker.compose.service"}}' "$id")" = "$svc"
    printf '%s\n' "$id" >> "$stage_ids"
    timeout 30 docker stop -t 20 "$id" </dev/null >/dev/null
  done
done
echo "LOW_RAM_RELEASE_HEADROOM_MB=$(mem)"
(( $(mem) >= 750 ))
# This override is used only for the one-shot migration process; the
# established guarded single-container procedure handles production Compose.
printf 'services:\n  backend:\n    image: %s\n' "$BACKEND_IMAGE" > "$TRANSFER/migration.yml"
candidate=(docker compose -f docker-compose.yml -f docker-compose.override.yml -f "$TRANSFER/migration.yml" run --rm --no-deps --pull never -T --entrypoint python)
plan="$(timeout 65 "${candidate[@]}" -e 'PGOPTIONS=-c default_transaction_read_only=on -c statement_timeout=10000' backend manage.py migrate --plan </dev/null)"
mapfile -t pending < <(grep -E '^[[:alnum:]_]+\.[[:alnum:]_]+$' <<< "$plan")
case "${#pending[@]}" in
  0)
    grep -q 'No planned migration operations' <<< "$plan"
    applied="$(timeout 65 "${candidate[@]}" -e 'PGOPTIONS=-c default_transaction_read_only=on -c statement_timeout=10000' backend manage.py showmigrations core </dev/null)"
    grep -Fq '[X] 0063_assistant_reporting' <<< "$applied"
    grep -Fq '[X] 0064_assistant_time_indexes' <<< "$applied"
    echo ADDITIVE_MIGRATIONS_ALREADY_APPLIED=yes
    ;;
  2)
    test "${pending[0]}" = core.0063_assistant_reporting
    test "${pending[1]}" = core.0064_assistant_time_indexes
    timeout 75 "${candidate[@]}" -e 'PGOPTIONS=-c lock_timeout=3000 -c statement_timeout=15000 -c max_parallel_maintenance_workers=0' backend manage.py migrate --noinput </dev/null
    echo ADDITIVE_MIGRATIONS_APPLIED=yes
    ;;
  *) echo ABORT_UNEXPECTED_MIGRATION_PLAN; exit 2 ;;
esac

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
timeout 300 bash "$TRANSFER/shift-admin-only-release.sh" release </dev/null
test "$(docker inspect -f '{{.Config.Image}}' "$(docker compose ps -q backend </dev/null)")" = "$BACKEND_IMAGE"
docker compose exec -T backend python manage.py migrate --check </dev/null
docker compose exec -T backend python manage.py showmigrations core </dev/null | grep -E '\[X\] 006[34]_'
assistant_enabled=1
docker compose exec -T backend python manage.py shell -c 'from core.models import AssistantConfiguration as C; C.objects.update_or_create(pk=1, defaults={"enabled":True, "allow_managers":False}); print("ADMIN_ONLY_KI_ENABLED")' </dev/null
install -m 600 "$TRANSFER/web.tar.gz" "/tmp/aplus-frontend-$RELEASE_SHA.tar.gz"
frontend_attempted=1
timeout 100 bash "$TRANSFER/frontend-hotfix.sh" </dev/null
timeout 80 docker compose exec -T backend python manage.py shell < "$TRANSFER/verify-ki-production.py"
# Re-arm the existing recovery service and verify it respects the pin.
if (( resume )); then
  systemctl start aplus-primary-ensure.timer
  sleep 22
  test "$(docker inspect -f '{{.Config.Image}}' "$(docker compose ps -q backend </dev/null)")" = "$BACKEND_IMAGE"
fi
"${origin[@]}" "$ready_url" >/dev/null
actual="$(curl -fsS --max-time 15 -H 'Cache-Control: no-cache' "https://app.aplus-solution.de/?ki_release=$RELEASE_SHA" | sha256sum | awk '{print $1}')"
test "$actual" = "$INDEX_SHA256"
bash "$TRANSFER/resume-stage.sh" "$stage_ids"
verified=1
echo "PRODUCTION_VERIFIED=$RELEASE_SHA"
