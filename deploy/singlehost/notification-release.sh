#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
: "${RELEASE_ID:?}" "${BACKEND_IMAGE:?}"
[[ "$RELEASE_ID" =~ ^[0-9]+$ ]]
[[ "$BACKEND_IMAGE" =~ ^ghcr.io/hsdarestani/aplus-bluegreen-backend@sha256:[0-9a-f]{64}$ ]]
cd /opt/aplussolution
exec 9>/var/lock/aplus-singlehost-release.lock
flock -n 9
test ! -e /var/lock/aplus-maintenance-block
test -s .env && test -s docker-compose.override.yml
test "$(awk '/^MemAvailable:/ {print int($2/1024)}' /proc/meminfo)" -ge 650
test "$(df -Pm /var/lib/docker | awk 'END{print $4}')" -ge 3000
docker image inspect "$BACKEND_IMAGE" >/dev/null
running_id() {
  docker ps -q --filter label=com.docker.compose.project=aplussolution \
    --filter "label=com.docker.compose.service=$1" --filter label=com.docker.compose.oneoff=False
}
replace_service() {
  local service=$1 container state
  shift
  while read -r container; do
    [[ -n "$container" ]] || continue
    state=$(docker inspect -f '{{.State.Running}}' "$container" 2>/dev/null) || continue
    if [[ "$state" = true ]]; then
      if ! timeout 70 docker stop -t 45 "$container" && docker inspect "$container" >/dev/null 2>&1; then
        return 1
      fi
    fi
    if ! timeout 25 docker rm "$container" && docker inspect "$container" >/dev/null 2>&1; then
      return 1
    fi
  done < <(docker ps -aq --filter label=com.docker.compose.project=aplussolution \
    --filter "label=com.docker.compose.service=$service" --filter label=com.docker.compose.oneoff=False)
  timeout 200 "$@" up -d --no-deps --no-build --pull never "$service"
}
for service in db redis backend frontend caddy celery-beat; do
  container=$(running_id "$service")
  [[ "$container" =~ ^[0-9a-f]{12}$ ]]
done
curl -fsS --max-time 12 https://app.aplus-solution.de/api/status/ready/ |
  python3 -c 'import json, sys; assert json.load(sys.stdin)["status"] == "ok"'

archive="/opt/aplus-notification-release-$RELEASE_ID"
mkdir -m 700 "$archive"
cp -p docker-compose.override.yml "$archive/previous.yml"
printf 'services:\n' > "$archive/restore-images.yml"
for service in backend celery; do
  container=$(running_id "$service")
  saved="aplus-notification-previous-$service:$RELEASE_ID"
  if [[ -z "$container" && "$service" == celery ]]; then
    docker image inspect aplus-notification-previous-celery:49926724990 >/dev/null
    docker tag aplus-notification-previous-celery:49926724990 "$saved"
  else
    [[ "$container" =~ ^[0-9a-f]{12}$ ]]
    docker tag "$(docker inspect -f '{{.Image}}' "$container")" "$saved"
  fi
  printf '  %s:\n    image: %s\n' "$service" "$saved" >> "$archive/restore-images.yml"
done

# Preserve the live override byte for byte except for the two image pins.
python3 - "$BACKEND_IMAGE" "$archive/candidate.yml" <<'PY'
import pathlib, re, sys

image, output = sys.argv[1:]
lines = pathlib.Path("docker-compose.override.yml").read_text().splitlines(keepends=True)
for service in ("backend", "celery"):
    starts = [i for i, line in enumerate(lines) if line.strip() == f"{service}:" and line.startswith("  ")]
    if not starts and service == "celery":
        lines.extend(["\n  celery:\n", f"    image: {image}\n"])
        continue
    assert len(starts) == 1
    start = starts[0]
    end = next((i for i in range(start + 1, len(lines)) if re.match(r"^  [A-Za-z0-9_-]+:\s*$", lines[i])), len(lines))
    pins = [i for i in range(start + 1, end) if lines[i].startswith("    image:")]
    assert len(pins) <= 1
    if pins:
        lines[pins[0]] = f"    image: {image}\n"
    else:
        lines.insert(start + 1, f"    image: {image}\n")
pathlib.Path(output).write_text("".join(lines))
PY
candidate=(docker compose -f docker-compose.yml -f "$archive/candidate.yml")
docker compose config --format json > "$archive/before.json"
"${candidate[@]}" config --format json > "$archive/after.json"
python3 - "$archive" "$BACKEND_IMAGE" <<'PY'
import json, pathlib, sys

archive, expected = pathlib.Path(sys.argv[1]), sys.argv[2]
before = json.loads((archive / "before.json").read_text())
after = json.loads((archive / "after.json").read_text())
for service in ("backend", "celery"):
    assert after["services"][service].pop("image") == expected
    before["services"][service].pop("image", None)
assert before == after, "Unrelated effective configuration changed"
PY

"${candidate[@]}" run --rm -T --no-deps --entrypoint python backend manage.py shell <<'PY'
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
executor = MigrationExecutor(connection)
plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
assert all(not reverse and (m.app_label, m.name) == ("core", "0065_notification_push_batch") for m, reverse in plan)
PY
"${candidate[@]}" run --rm -T --no-deps --entrypoint python backend manage.py migrate core 0065_notification_push_batch --noinput

rollback() {
  result=$?
  if (( result != 0 )); then
    install -m 600 "$archive/previous.yml" docker-compose.override.yml
    restore=(docker compose -f docker-compose.yml -f "$archive/previous.yml" -f "$archive/restore-images.yml")
    if replace_service backend "${restore[@]}" && replace_service celery "${restore[@]}"; then
      echo 'Previous backend and worker images restored. Additive migration retained.'
    fi
  fi
  exit "$result"
}
trap rollback EXIT
replace_service celery "${candidate[@]}"
replace_service backend "${candidate[@]}"
for attempt in {1..20}; do
  code=$(curl -sS --max-time 8 -o /dev/null -w '%{http_code}' https://app.aplus-solution.de/api/push/summaries/ || true)
  if [[ "$code" == 401 ]] && curl -fsS --max-time 8 https://app.aplus-solution.de/api/status/ready/ |
    python3 -c 'import json,sys; assert json.load(sys.stdin)["status"] == "ok"'; then
    api_ready=1
    break
  fi
  sleep 3
done
test "${api_ready:-0}" = 1
"${candidate[@]}" exec -T backend python manage.py migrate --check
for attempt in {1..8}; do
  worker_host=$("${candidate[@]}" exec -T celery hostname)
  if "${candidate[@]}" exec -T celery celery -A config inspect ping -d "celery@$worker_host" --timeout=5; then
    ready=1
    break
  fi
  sleep 2
done
test "${ready:-0}" = 1
for service in backend celery; do
  container=$(running_id "$service")
  [[ "$container" =~ ^[0-9a-f]{12}$ ]] || { echo "Expected one running container for $service, got: $container"; exit 1; }
  test "$(docker inspect -f '{{.Image}}' "$container")" = "$(docker image inspect -f '{{.Id}}' "$BACKEND_IMAGE")"
done
curl -fsS --max-time 12 https://app.aplus-solution.de/api/status/ready/ |
  python3 -c 'import json,sys; assert json.load(sys.stdin)["status"] == "ok"'
install -m 600 "$archive/candidate.yml" docker-compose.override.yml
trap - EXIT
echo "SOLUTION_PUSH_SUMMARY_DEPLOYED=$BACKEND_IMAGE"
