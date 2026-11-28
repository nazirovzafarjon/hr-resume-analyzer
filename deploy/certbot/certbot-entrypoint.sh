#!/bin/sh
# Keeps one valid TLS certificate for APP_DOMAIN and SITE_DOMAIN in the certs
# volume as the "app" lineage (live/app/{fullchain,privkey}.pem), which nginx
# serves. nginx reloads itself when the file changes.
#
#   1. First start: a self-signed placeholder, so nginx can start and answer
#      the ACME challenge on port 80.
#   2. With LETSENCRYPT_EMAIL set: replace the placeholder with a Let's Encrypt
#      certificate (webroot challenge). On failure the placeholder is restored
#      and the issue retried hourly. LETSENCRYPT_STAGING=1 uses the staging CA
#      (no rate limits, untrusted certificates) to try a new setup safely.
#   3. Then renew twice a day; certbot only renews within 30 days of expiry.
#
# Without LETSENCRYPT_EMAIL (a local rehearsal) the placeholder is kept and
# regenerated before it expires.
set -u

: "${APP_DOMAIN:?APP_DOMAIN is required}"
: "${SITE_DOMAIN:?SITE_DOMAIN is required}"
LIVE=/etc/letsencrypt/live/app
WEBROOT=/var/www/certbot
MARKER="$LIVE/.placeholder"

placeholder() {
  mkdir -p "$LIVE"
  openssl req -x509 -nodes -newkey rsa:2048 -days 30 \
    -subj "/CN=$APP_DOMAIN" \
    -addext "subjectAltName=DNS:$APP_DOMAIN,DNS:$SITE_DOMAIN" \
    -keyout "$LIVE/privkey.pem.new" -out "$LIVE/fullchain.pem.new" 2>/dev/null || return 1
  # Swap in both files only once both exist, so nginx never sees half a pair.
  mv "$LIVE/privkey.pem.new" "$LIVE/privkey.pem"
  mv "$LIVE/fullchain.pem.new" "$LIVE/fullchain.pem"
  touch "$MARKER"
  echo "certbot: self-signed placeholder for $APP_DOMAIN, $SITE_DOMAIN"
}

issue() {
  staging=""
  [ -n "${LETSENCRYPT_STAGING:-}" ] && staging="--staging"
  # certbot will not write over a live directory it does not manage: move the
  # placeholder aside and clear any half-finished earlier attempt.
  rm -rf "$LIVE.placeholder" /etc/letsencrypt/archive/app /etc/letsencrypt/renewal/app.conf
  mv "$LIVE" "$LIVE.placeholder"
  if certbot certonly --webroot -w "$WEBROOT" \
      -d "$APP_DOMAIN" -d "$SITE_DOMAIN" --cert-name app \
      --email "$LETSENCRYPT_EMAIL" --agree-tos --no-eff-email \
      --non-interactive --keep-until-expiring $staging; then
    rm -rf "$LIVE.placeholder"
    echo "certbot: Let's Encrypt certificate issued for $APP_DOMAIN, $SITE_DOMAIN"
    return 0
  fi
  rm -rf "$LIVE" /etc/letsencrypt/archive/app /etc/letsencrypt/renewal/app.conf
  mv "$LIVE.placeholder" "$LIVE"
  echo "certbot: issuing failed (DNS pointing here? port 80 reachable?); keeping the placeholder, retrying in an hour" >&2
  return 1
}

if [ ! -s "$LIVE/fullchain.pem" ]; then
  placeholder || { echo "certbot: could not create the placeholder" >&2; exit 1; }
fi

# Give nginx time to start before the first ACME challenge.
sleep 15

while :; do
  wait_for=43200
  if [ -f "$MARKER" ]; then
    if [ -n "${LETSENCRYPT_EMAIL:-}" ]; then
      issue || wait_for=3600
    elif ! openssl x509 -checkend 172800 -noout -in "$LIVE/fullchain.pem" >/dev/null 2>&1; then
      placeholder
    fi
  else
    certbot renew --webroot -w "$WEBROOT" --quiet || echo "certbot: renew failed, retrying later" >&2
  fi
  sleep "$wait_for" &
  wait $!
done
