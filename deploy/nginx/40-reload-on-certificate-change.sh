#!/bin/sh
# Runs from the nginx image's entrypoint (/docker-entrypoint.d) before nginx
# starts. Reloads nginx whenever the TLS certificate changes: the certbot
# service replaces the placeholder with a Let's Encrypt certificate and renews
# it, and nginx only reads certificates at (re)load.
cert=/etc/nginx/ssl/live/app/fullchain.pem

(
  last=$(stat -L -c %Y "$cert" 2>/dev/null || echo none)
  while :; do
    sleep 60
    now=$(stat -L -c %Y "$cert" 2>/dev/null || echo none)
    if [ "$now" != "none" ] && [ "$now" != "$last" ]; then
      if nginx -t -q; then
        nginx -s reload && echo "$0: certificate changed, nginx reloaded"
      else
        echo "$0: certificate changed but the configuration test failed; not reloading" >&2
      fi
      last=$now
    fi
  done
) &
