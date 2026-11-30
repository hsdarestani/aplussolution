#!/usr/bin/env bash
# Install the already verified live web bundle as a durable Compose image pin.
set -Eeuo pipefail
umask 077
cd /opt/aplussolution
: "$RELEASE_ID" "$FRONTEND_IMAGE" "$BACKEND_IMAGE" "$INDEX_SHA256"
[[ "$RELEASE_ID" =~ ^[0-9]+$ && "$FRONTEND_IMAGE" == *@sha256:* && "$BACKEND_IMAGE" == *@sha256:* && "$INDEX_SHA256" =~ ^[a-f0-9]{64}$ ]]
exec 9>/var/lock/aplus-singlehost-release.lock
flock -n 9
exec 8>/var/lock/aplus-bluegreen.lock
flock -n 8
test ! -e /var/lock/aplus-maintenance-block
ram="$(awk '/^MemAvailable:/ {print int($2/1024)}' /proc/meminfo)"
disk="$(df -Pm /var/lib/docker | awk 'END {print $4}')"
echo "FRONTEND_ONLY_PRECHECK_MB=$ram DISK_MB=$disk"
(( ram >= 850 && disk >= 3000 ))
for svc in db redis backend frontend caddy celery celery-beat; do
  cid="$(docker compose ps -q "$svc")"
  test -n "$cid" && test "$(docker inspect -f '{{.State.Running}}' "$cid")" = true
done
test "$(docker inspect -f '{{.Config.Image}}' "$(docker compose ps -q backend)")" = "$BACKEND_IMAGE"
docker image inspect "$FRONTEND_IMAGE" >/dev/null
prod_url=https://app.aplus-solution.de
origin=(curl -fsS --connect-timeout 3 --max-time 9 --resolve app.aplus-solution.de:443:127.0.0.1)
new_index() { "${origin[@]}" "$prod_url/?pin=$RELEASE_ID" | sha256sum | awk '{print $1}'; }
ready() { "${origin[@]}" "$prod_url/api/status/ready/" | grep -Eq '"status"[[:space:]]*:[[:space:]]*"ok"'; }
ready
test "$(new_index)" = "$INDEX_SHA256"

root=/usr/share/nginx/html
old_cid="$(docker compose ps -q frontend)"
old_configured_image="$(docker inspect -f '{{.Config.Image}}' "$old_cid")"
old_image_id="$(docker inspect -f '{{.Image}}' "$old_cid")"
test "$(docker image inspect -f '{{.Id}}' "$old_configured_image")" = "$old_image_id"
archive="/opt/aplus-frontend-pin-$RELEASE_ID"
mkdir -m 700 "$archive" "$archive/web"
cp -p docker-compose.override.yml "$archive/original.yml"
docker cp "$old_cid:$root/." "$archive/web/"
test "$(sha256sum "$archive/web/index.html" | awk '{print $1}')" = "$INDEX_SHA256"
docker tag "$old_image_id" "aplus-saved-frontend:$RELEASE_ID"

python3 - "$FRONTEND_IMAGE" "$archive" <<'PY'
import json, pathlib, re, subprocess, sys
image, root = sys.argv[1:]
root = pathlib.Path(root)
old = root / 'original.yml'
new = root / 'new.yml'
lines = old.read_text().splitlines(keepends=True)
start, = [i for i, line in enumerate(lines) if re.fullmatch(r'  frontend:\s*', line)]
end = next((i for i in range(start + 1, len(lines)) if re.match(r'^  [a-zA-Z0-9_-]+:\s*$', lines[i])), len(lines))
position, = [i for i in range(start + 1, end) if re.match(r'^    image:', lines[i])]
lines[position] = f'    image: {image}\n'
new.write_text(''.join(lines))
def compose(path):
    return json.loads(subprocess.check_output(['docker','compose','-f','docker-compose.yml','-f',str(path),'config','--format','json'], stderr=subprocess.DEVNULL))
previous, proposed = compose(old), compose(new)
assert proposed['services']['frontend']['image'] == image
previous['services']['frontend'].pop('image')
proposed['services']['frontend'].pop('image')
assert previous == proposed, 'Unexpected production Compose drift'
PY

timer="aplus-ki-frontend-pin-resume-$RELEASE_ID"
resume=0
switched=0
complete=0
finish() {
  local status=$? fail=0
  trap - EXIT INT TERM
  if (( switched && ! complete )); then
    install -m 600 "$archive/original.yml" docker-compose.override.yml || fail=1
    timeout 90 docker compose up -d --no-deps --no-build --pull never frontend || fail=1
    cid="$(docker compose ps -q frontend)"
    docker cp "$archive/web/." "$cid:$root/" || fail=1
    test "$(docker inspect -f '{{.Image}}' "$cid")" = "$old_image_id" || fail=1
    test "$(new_index)" = "$INDEX_SHA256" || fail=1
    ready || fail=1
    echo "FRONTEND_PIN_ROLLBACK_ERRORS=$fail"
  fi
  if (( resume )); then
    if systemctl start aplus-primary-ensure.timer; then
      systemctl stop "$timer.timer" || true
    else
      fail=1
    fi
  fi
  if (( fail )); then exit 4; fi
  exit "$status"
}
trap finish EXIT
trap 'exit 130' INT TERM
if systemctl is-active --quiet aplus-primary-ensure.timer; then
  systemd-run --quiet --unit="$timer" --on-active=5m /bin/systemctl start aplus-primary-ensure.timer
  resume=1
  systemctl stop aplus-primary-ensure.timer
  for attempt in {1..30}; do
    case "$(systemctl show aplus-primary-ensure.service -p ActiveState --value)" in inactive|failed) break;; esac
    sleep 1
  done
  case "$(systemctl show aplus-primary-ensure.service -p ActiveState --value)" in inactive|failed) ;; *) exit 2;; esac
fi
cmp -s "$archive/original.yml" docker-compose.override.yml
switched=1
timeout 90 docker compose -f docker-compose.yml -f "$archive/new.yml" up -d --no-deps --no-build --pull never frontend
cid="$(docker compose ps -q frontend)"
test "$(docker inspect -f '{{.Config.Image}}' "$cid")" = "$FRONTEND_IMAGE"
docker exec "$cid" nginx -t
test "$(docker exec "$cid" sha256sum "$root/index.html" | awk '{print $1}')" = "$INDEX_SHA256"
# Keep hashed assets still referenced by already open browser sessions.
docker cp "$archive/web/assets/." "$cid:$root/assets/"
test "$(new_index)" = "$INDEX_SHA256"
ready
install -m 600 "$archive/new.yml" docker-compose.override.yml
if (( resume )); then
  systemctl start aplus-primary-ensure.timer
  sleep 24
fi
test "$(docker inspect -f '{{.Config.Image}}' "$(docker compose ps -q frontend)")" = "$FRONTEND_IMAGE"
test "$(docker inspect -f '{{.Config.Image}}' "$(docker compose ps -q backend)")" = "$BACKEND_IMAGE"
test "$(new_index)" = "$INDEX_SHA256"
ready
complete=1
echo "IMMUTABLE_FRONTEND_PIN_VERIFIED=$FRONTEND_IMAGE"
