#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
cd /opt/aplussolution
: "$RELEASE_ID" "$RELEASE_SHA" "$BACKEND_IMAGE" "$INDEX_SHA256" "$TRANSFER"
[[ "$RELEASE_ID" =~ ^[0-9]+$ && "$RELEASE_SHA" =~ ^[a-f0-9]{40}$ && "$INDEX_SHA256" =~ ^[a-f0-9]{64}$ && "$BACKEND_IMAGE" == *@sha256:* ]]
exec 8>/var/lock/aplus-bluegreen.lock
flock -n 8
exec 7>/var/lock/aplus-client-portal-production-release.lock
flock -n 7
test ! -e /var/lock/aplus-maintenance-block
ready_url=https://app.aplus-solution.de/api/status/ready/
origin=(curl -fsS --connect-timeout 3 --max-time 12 --resolve app.aplus-solution.de:443:127.0.0.1)
mem() { awk '/^MemAvailable:/ {print int($2/1024)}' /proc/meminfo; }
archive="/opt/aplus-release-$RELEASE_ID"
backup="/opt/aplus-client-portal-backups/$RELEASE_ID"
root=/usr/share/nginx/html
web_archive="/opt/aplussolution-frontend-releases/$RELEASE_SHA"
stage_ids="$TRANSFER/staging.ids"
stage_timer="aplus-client-portal-staging-restore-$RELEASE_ID"
primary_timer="aplus-client-portal-primary-restore-$RELEASE_ID"
frontend_attempted=0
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
systemd-run --quiet --unit="$stage_timer" --on-active=25m /bin/bash "$TRANSFER/resume-stage.sh" "$stage_ids"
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
test "${#pending[@]}" = 0
grep -q 'No planned migration operations' <<< "$plan"
echo NO_SCHEMA_MIGRATIONS_REQUIRED
install -d -m 700 "$backup"
db_bytes="$(docker compose exec -T db sh -ec 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "select pg_database_size(current_database())"' </dev/null)"
backups_free="$(df -PB1 "$backup" | awk 'END {print $4}')"
(( backups_free > db_bytes * 2 + 3221225472 ))
timeout 300 docker compose exec -T -e PGOPTIONS='-c default_transaction_read_only=on' db sh -ec 'exec pg_dump -Fc --lock-wait-timeout=5s -U "$POSTGRES_USER" -d "$POSTGRES_DB"' </dev/null >"$backup/database.dump.partial"
timeout 60 docker compose exec -T db pg_restore --list <"$backup/database.dump.partial" >"$backup/database.toc"
grep -q 'TABLE DATA public core_clientportalaccess ' "$backup/database.toc"
grep -q 'TABLE DATA public django_migrations ' "$backup/database.toc"
timeout 120 docker compose exec -T db pg_restore --file=/dev/null <"$backup/database.dump.partial"
mv "$backup/database.dump.partial" "$backup/database.dump"
(cd "$backup" && sha256sum database.dump > database.sha256 && sha256sum -c database.sha256)
echo PRODUCTION_BACKUP_VERIFIED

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
install -m 600 "$TRANSFER/web.tar.gz" "/tmp/aplus-frontend-$RELEASE_SHA.tar.gz"
frontend_attempted=1
timeout 100 bash "$TRANSFER/frontend-hotfix.sh" </dev/null
timeout 60 docker compose exec -T backend sh -ec 'cd /app && sha256sum -c -' < "$TRANSFER/source.sha256"
echo CLIENT_PORTAL_BACKEND_SOURCE_VERIFIED
# Re-arm the existing recovery service and verify it respects the pin.
if (( resume )); then
  systemctl start aplus-primary-ensure.timer
  sleep 22
  test "$(docker inspect -f '{{.Config.Image}}' "$(docker compose ps -q backend </dev/null)")" = "$BACKEND_IMAGE"
fi
"${origin[@]}" "$ready_url" >/dev/null
actual="$(curl -fsS --max-time 15 -H 'Cache-Control: no-cache' "https://app.aplus-solution.de/?portal_release=$RELEASE_SHA" | sha256sum | awk '{print $1}')"
test "$actual" = "$INDEX_SHA256"
bash "$TRANSFER/resume-stage.sh" "$stage_ids"
verified=1
echo "PRODUCTION_VERIFIED=$RELEASE_SHA"
