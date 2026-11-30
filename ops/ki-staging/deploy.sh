#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
root=/opt/aplussolution-staging
release="$1"
[[ "$release" =~ ^[0-9a-f]{40}$ ]]
runtime="$root/ki-runtime"
cd "$runtime"
test -f "$root/docker-compose.staging.yml" && test -f "$root/.env"
stage_db="$(docker ps -q --filter label=com.docker.compose.project=aplus_staging --filter label=com.docker.compose.service=staging_db)"
test -n "$stage_db" && test "$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' "$stage_db")" = aplus_staging
docker network inspect aplus_staging_default >/dev/null
test -s "$runtime/image.env" && test -s "$runtime/ops/credential-recipient.pem"
test -d "$runtime/registry"
available="$(awk '/MemAvailable:/ {print int($2 / 1024)}' /proc/meminfo)"
test "$available" -ge 256
mkdir -p "$root/ki-releases"
chmod 755 "$root/ki-releases"
if ! test -s db-password; then openssl rand -hex 32 > db-password; fi
if ! test -s django-key; then openssl rand -hex 48 > django-key; fi
if ! test -s admin-password; then openssl rand -hex 24 > admin-password; fi
if ! test -s expires-at; then date -u -d '+7 days' '+%Y-%m-%dT%H:%M:%S+00:00' > expires-at; fi
db_password="$(cat db-password)"
[[ "$db_password" =~ ^[0-9a-f]{64}$ ]]
{
  printf "SELECT format('CREATE ROLE aplus_ki_qa LOGIN PASSWORD %%L', '%s') WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname='aplus_ki_qa')\n\\gexec\n" "$db_password"
  printf "SELECT 'CREATE DATABASE aplussolution_ki_qa OWNER aplus_ki_qa' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname='aplussolution_ki_qa')\n\\gexec\n"
} | docker exec -i "$stage_db" sh -ec 'exec psql -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
provider_key=''
if test -s "$runtime/incoming-provider"; then
  read -r provider_key < "$runtime/incoming-provider"
  rm "$runtime/incoming-provider"
elif test -s "$runtime/backend.env"; then
  provider_key="$(sed -n 's/^OPENAI_API_KEY=//p' "$runtime/backend.env")"
fi
if [[ -n "$provider_key" && ! "$provider_key" =~ ^[A-Za-z0-9_-]+$ ]]; then
  echo 'Invalid staging provider secret format.' >&2
  exit 1
fi
{
  printf 'DJANGO_SECRET_KEY=%s\n' "$(cat django-key)"
  printf 'DATABASE_URL=postgresql://aplus_ki_qa:%s@staging_db:5432/aplussolution_ki_qa\n' "$db_password"
  printf 'KI_QA_EXPIRES_AT=%s\nOPENAI_API_KEY=%s\n' "$(cat expires-at)" "$provider_key"
  cat <<'ENV'
APP_URL=https://staging.app.aplus-solution.de
ALLOWED_HOSTS=staging.app.aplus-solution.de,localhost,127.0.0.1
CSRF_TRUSTED_ORIGINS=https://staging.app.aplus-solution.de
CORS_ALLOWED_ORIGINS=https://staging.app.aplus-solution.de,https://localhost,capacitor://localhost,http://localhost
NATIVE_APP_ID=de.aplussolution.staging
REDIS_URL=redis://staging_redis:6379/6
DJANGO_SETTINGS_MODULE=qa_settings
PYTHONPATH=/app:/ki-ops
OPENAI_MODEL=gpt-4o-mini
ADMIN_ASSISTANT_PRICES={"gpt-4o-mini":[0.15,0.60]}
WORKER_EMAILS_ENABLED=0
ENV
} > backend.env.next
mv backend.env.next backend.env
# stage images are built off-host, then pulled into the existing staging project.
source image.env
[[ "$KI_BACKEND_IMAGE" = "ghcr.io/hsdarestani/aplus-ki-staging-backend:$release" ]]
[[ "$KI_FRONTEND_IMAGE" = "ghcr.io/hsdarestani/aplus-ki-staging-frontend:$release" ]]
docker --config "$runtime/registry" pull "$KI_BACKEND_IMAGE"
docker --config "$runtime/registry" pull "$KI_FRONTEND_IMAGE"
dc=(docker compose -p aplus_staging --env-file image.env -f staging.compose.yml)
"${dc[@]}" run --rm --no-deps -v "$runtime/admin-password:/ki-runtime/admin-password:ro" staging_backend python /ki-ops/bootstrap.py
switching=1
rollback() {
  if [[ "$switching" == 1 ]]; then
    echo 'Restoring former staging services.'
    (cd "$root" && docker compose -p aplus_staging -f docker-compose.staging.yml up -d --no-deps --no-build staging_backend staging_frontend) || true
  fi
}
trap rollback ERR
"${dc[@]}" up -d --no-deps --no-build staging_backend staging_frontend
ready=0
for n in $(seq 1 20); do
  if "${dc[@]}" exec -T staging_backend curl -fsS http://127.0.0.1:8000/api/status/ready/ >/dev/null 2>&1; then ready=1; break; fi
  sleep 2
done
test "$ready" = 1
"${dc[@]}" exec -T staging_backend python manage.py migrate --check
switching=0
printf 'STAGING_DEPLOYED=%s\n' "$release"
if [[ -n "$provider_key" ]]; then echo STAGING_AI_KEY=present; else echo STAGING_AI_KEY=missing; fi
printf 'QA_ACCESS_ENCRYPTED='
openssl pkeyutl -encrypt -pubin -inkey "$runtime/ops/credential-recipient.pem" -pkeyopt rsa_padding_mode:oaep -pkeyopt rsa_oaep_md:sha256 -in admin-password | base64 -w0
printf '\nQA_ACCESS_EXPIRES=%s\n' "$(cat expires-at)"
