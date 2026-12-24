#!/bin/sh
# Rehearse a production deployment locally with docker-compose.prod.yml.
#
#   sh scripts/staging-rehearsal.sh up     deploy (scripts/deploy.sh), smoke-test
#   sh scripts/staging-rehearsal.sh check  smoke-test the running rehearsal
#   sh scripts/staging-rehearsal.sh down   stop it and delete its volumes
#
# Uses app.localhost / localhost on ports 8480 (HTTP) and 8443 (HTTPS) with a
# self-signed certificate, and its own `.env.staging` (random secrets, created
# on first run, gitignored). `up` deploys with scripts/deploy.sh, the same
# command a production release runs, so every rehearsal also tests it.
set -eu
cd "$(dirname "$0")/.."

APP=app.localhost
SITE=localhost
HTTPS_PORT=8443
HTTP_PORT=8480
compose() {
  # Git Bash on Windows rewrites arguments that look like paths (/etc/...);
  # container paths must reach Docker as they are. Only here: a native curl
  # then could not open `-o /dev/null`.
  MSYS_NO_PATHCONV=1 docker compose -p ra-staging -f docker-compose.prod.yml \
    -f docker-compose.staging.yml --env-file .env.staging "$@"
}

rand() { openssl rand -base64 48 | tr -d '\n/+=' | cut -c1-"$1"; }

write_env() {
  [ -f .env.staging ] && return 0
  echo "Creating .env.staging with random secrets"
  sed \
    -e "s|^APP_DOMAIN=.*|APP_DOMAIN=$APP|" \
    -e "s|^SITE_DOMAIN=.*|SITE_DOMAIN=$SITE|" \
    -e "s|^SECRET_KEY=.*|SECRET_KEY=$(rand 64)|" \
    -e "s|^AI_CREDENTIAL_ENCRYPTION_KEY=.*|AI_CREDENTIAL_ENCRYPTION_KEY=$(openssl rand -base64 32 | tr '+/' '-_')|" \
    -e "s|^FILE_ENCRYPTION_KEY=.*|FILE_ENCRYPTION_KEY=$(openssl rand -base64 32 | tr '+/' '-_')|" \
    -e "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(rand 32)|" \
    -e "s|^GRAFANA_ADMIN_PASSWORD=.*|GRAFANA_ADMIN_PASSWORD=$(rand 24)|" \
    -e "s|^SUPERUSER_EMAIL=.*|SUPERUSER_EMAIL=admin@example.com|" \
    -e "s|^SUPERUSER_PASSWORD=.*|SUPERUSER_PASSWORD=$(rand 24)Aa1!|" \
    .env.production.example > .env.staging
}

fails=0
ok() { echo "  ok    $1"; }
bad() { echo "  FAIL  $1"; fails=$((fails + 1)); }
https() {  # https <host> <path> [curl args...]
  host=$1; path=$2; shift 2
  curl -sk --resolve "$host:$HTTPS_PORT:127.0.0.1" "$@" "https://$host:$HTTPS_PORT$path"
}
expect_code() {  # expect_code <label> <want> <host> <path>
  got=$(https "$3" "$4" -o /dev/null -w '%{http_code}' || true)
  [ "$got" = "$2" ] && ok "$1 -> $got" || bad "$1 -> $got (want $2)"
}

check() {
  echo "Smoke test (https://$APP:$HTTPS_PORT, https://$SITE:$HTTPS_PORT)"
  expect_code "CRM page" 200 "$APP" /
  expect_code "CRM deep link (SPA)" 200 "$APP" /applications
  expect_code "API through nginx (auth required)" 401 "$APP" /api/jobs
  expect_code "landing page" 200 "$SITE" /
  expect_code "landing sitemap" 200 "$SITE" /sitemap.xml
  code=$(curl -s -o /dev/null -w '%{http_code}' --resolve "$APP:$HTTP_PORT:127.0.0.1" "http://$APP:$HTTP_PORT/")
  [ "$code" = 301 ] && ok "HTTP redirects to HTTPS" || bad "HTTP -> $code (want 301)"

  https "$SITE" / | grep -q "<link rel=\"canonical\" href=\"https://$SITE/\"" \
    && ok "landing built for https://$SITE" || bad "landing canonical URL is not https://$SITE/"
  # The CRM bundle must call its API on the same origin, never localhost:8000.
  bundle=$(https "$APP" / | grep -o 'src="/assets/[^"]*\.js"' | head -1 | cut -d'"' -f2)
  if [ -n "$bundle" ] && ! https "$APP" "$bundle" | grep -q "localhost:8000"; then
    ok "CRM bundle uses the same-origin API"
  else
    bad "CRM bundle still points at localhost:8000 (or no bundle found)"
  fi

  # Framing: the app allows Telegram Web (Mini App) through CSP
  # frame-ancestors, the landing page stays same-origin (X-Frame-Options).
  for target in "$APP / 0 1" "$APP /uploads/profile/missing.png 0 1" "$SITE / 1 0"; do
    set -- $target
    headers=$(https "$1" "$2" -D - -o /dev/null || true)
    hsts=$(printf '%s' "$headers" | grep -ci '^strict-transport-security:' || true)
    xfo=$(printf '%s' "$headers" | grep -ci '^x-frame-options:' || true)
    csp=$(printf '%s' "$headers" | grep -ci '^content-security-policy:.*frame-ancestors' || true)
    if [ "$hsts" = 1 ] && [ "$xfo" = "$3" ] && [ "$csp" = "$4" ]; then ok "security headers once on $1$2"
    else bad "security headers on $1$2: HSTS x$hsts, X-Frame-Options x$xfo (want $3), frame-ancestors x$csp (want $4)"; fi
  done

  san=$(echo | openssl s_client -connect "127.0.0.1:$HTTPS_PORT" -servername "$APP" 2>/dev/null \
        | openssl x509 -noout -ext subjectAltName 2>/dev/null | tr -d ' \n')
  case "$san" in *"DNS:$APP"*"DNS:$SITE"*) ok "certificate covers $APP and $SITE";; *) bad "certificate SAN: $san";; esac

  ready=$(compose exec -T api curl -s http://localhost:8000/health/readiness || true)
  case "$ready" in *'"status":"ready"'*) ok "API ready (database, broker, storage)";; *) bad "API readiness: $ready";; esac
  pongs=$(compose exec -T worker-default celery -A app.core.celery_app inspect ping -t 5 2>/dev/null | grep -c pong || true)
  [ "${pongs:-0}" -ge 4 ] && ok "$pongs Celery workers answer ping" || bad "only ${pongs:-0} Celery workers answer ping (want 4)"
  compose logs celery-beat 2>/dev/null | grep -q "beat: Starting" && ok "celery beat running" || bad "celery beat not started"
  compose exec -T api sh -c 'test "$DEBUG" = false && test ${#SECRET_KEY} -ge 32' \
    && ok "API runs with DEBUG=false and a strong SECRET_KEY" || bad "API environment is not production-safe"
  compose exec -T worker-notifications sh -c 'test -n "$EMAIL_FROM" && test "$FRONTEND_BASE_URL" = "https://'"$APP"'"' \
    && ok "notifications worker gets EMAIL_FROM and the public FRONTEND_BASE_URL" || bad "notifications worker misses email settings"
  prom() { compose exec -T prometheus wget -qO- "http://localhost:9090$1" 2>/dev/null || true; }
  # The API, the four workers and node-exporter; a worker's first scrape can take 15s.
  up=0
  for _ in $(seq 1 15); do
    up=$(prom /api/v1/targets | grep -o '"health":"up"' | wc -l | tr -d ' ')
    [ "$up" -ge 6 ] && break
    sleep 2
  done
  [ "$up" -ge 6 ] && ok "prometheus scrapes the API, 4 workers and node-exporter" || bad "prometheus: $up healthy targets (want 6)"
  rules=$(prom /api/v1/rules | grep -o '"type":"alerting"' | wc -l | tr -d ' ')
  [ "$rules" -ge 11 ] && ok "prometheus loaded $rules alert rules" || bad "prometheus loaded $rules alert rules (want 11)"
  # Beat queues the outbox scan every 30s: its runs must show up as task metrics.
  tasks=""
  for _ in $(seq 1 20); do
    tasks=$(prom '/api/v1/query?query=celery_task_events_total' | grep -o 'process_outbox_recovery_task' | head -1)
    [ -n "$tasks" ] && break
    sleep 3
  done
  [ -n "$tasks" ] && ok "worker task metrics reach prometheus" || bad "no celery_task_events_total in prometheus"
  # shellcheck disable=SC2016  # expanded inside the container
  graf() { compose exec -T grafana sh -c 'wget -qO- --header "Authorization: Basic $(printf %s "$GF_SECURITY_ADMIN_USER:$GF_SECURITY_ADMIN_PASSWORD" | base64)" "http://localhost:3000$0"' "$1" 2>/dev/null || true; }
  boards=$(graf '/api/search?type=dash-db' | grep -o '"type":"dash-db"' | wc -l | tr -d ' ')
  [ "$boards" -ge 4 ] && ok "grafana provisioned $boards dashboards" || bad "grafana provisioned $boards dashboards (want 4)"
  graf /api/datasources/uid/prometheus/health | grep -q '"status":"OK"' \
    && ok "grafana reaches prometheus" || bad "grafana data source 'prometheus' is not healthy"
  # Alert delivery: Prometheus must hand its alerts to Alertmanager.
  if compose exec -T alertmanager wget -qO- http://localhost:9093/-/ready >/dev/null 2>&1 \
     && prom /api/v1/alertmanagers | grep -q 'alertmanager:9093'; then
    ok "prometheus sends alerts to alertmanager"
  else
    bad "alertmanager not ready or not known to prometheus"
  fi

  # The API must see each visitor's own address (nginx's X-Forwarded-For), so
  # one visitor's contact-form limit (5 per 10 minutes) does not block all,
  # and a forged X-Forwarded-For must not reset it.
  body='{"first_name":"Smoke","last_name":"Test","email":"smoke@example.com","message":"Production rehearsal smoke test."}'
  contact() {
    https "$APP" /api/public/contact -o /dev/null -w '%{http_code}' -X POST \
      -H 'Content-Type: application/json' --data "$body" "$@" || true
  }
  limited=no
  for _ in 1 2 3 4 5 6; do [ "$(contact)" = 429 ] && { limited=yes; break; }; done
  forged=$(contact -H 'X-Forwarded-For: 203.0.113.7')
  other=$(compose exec -T certbot python3 -c '
import json, ssl, sys, urllib.request, urllib.error
req = urllib.request.Request("https://nginx/api/public/contact", data=sys.argv[1].encode(),
                             headers={"Content-Type": "application/json"})
try:
    print(urllib.request.urlopen(req, context=ssl._create_unverified_context()).status)
except urllib.error.HTTPError as exc:
    print(exc.code)' "$body" 2>/dev/null || true)
  if [ "$limited" = yes ] && [ "$forged" = 429 ] && [ "$other" = 201 ]; then
    ok "rate limits apply per visitor; a forged X-Forwarded-For does not bypass them"
  else
    bad "per-visitor rate limit: limited=$limited, forged header -> $forged (want 429), other visitor -> $other (want 201)"
  fi

  # A container recreated on its own (a rolling update) gets a new address;
  # nginx must follow it instead of answering 502 until it is restarted.
  compose up -d --no-deps --force-recreate landing >/dev/null 2>&1
  code=000
  for _ in $(seq 1 20); do
    code=$(https "$SITE" / -o /dev/null -w '%{http_code}' || true)
    [ "$code" = 200 ] && break
    sleep 2
  done
  [ "$code" = 200 ] && ok "nginx follows a recreated container" || bad "after recreating landing: $code (want 200)"

  # Backups: the first run starts with the service (dump, uploads archive,
  # restore drill into a scratch database); it turns healthy when it is done.
  health=""
  for _ in $(seq 1 60); do
    health=$(compose ps backup --format '{{.Health}}' 2>/dev/null || true)
    [ "$health" = healthy ] && break
    sleep 3
  done
  if [ "$health" = healthy ] && compose logs backup 2>/dev/null | grep -q "Restore drill passed" \
     && compose exec -T backup sh -c 'ls /backups/postgres/*.dump /backups/uploads/*.tar.gz' >/dev/null 2>&1; then
    ok "backup taken (database and uploads) and restored in a drill"
  else
    bad "backup service: health=$health (compose logs backup)"
  fi

  unhealthy=$(compose ps --format '{{.Name}} {{.Status}}' | grep -E 'unhealthy|Restarting|Exited' || true)
  [ -z "$unhealthy" ] && ok "no container unhealthy or restarting" || bad "containers: $unhealthy"

  errors=$(compose logs --since 10m 2>/dev/null | grep -cE 'Traceback|"level": "ERROR"|\[emerg\]|CRITICAL' || true)
  [ "${errors:-0}" = 0 ] && ok "no errors in the service logs" || bad "$errors error lines in the logs (compose logs to see them)"

  echo "$fails failed"
  [ "$fails" = 0 ]
}

case "${1:-up}" in
  up)
    write_env
    MSYS_NO_PATHCONV=1 \
      COMPOSE="docker compose -p ra-staging -f docker-compose.prod.yml -f docker-compose.staging.yml --env-file .env.staging" \
      sh scripts/deploy.sh
    echo "Waiting for nginx"
    for _ in $(seq 1 60); do
      https "$APP" / -o /dev/null -w '%{http_code}' 2>/dev/null | grep -q 200 && break
      sleep 2
    done
    sleep 10
    check
    ;;
  check) check ;;
  down) compose down -v --remove-orphans ;;
  *) echo "usage: $0 up|check|down" >&2; exit 2 ;;
esac
