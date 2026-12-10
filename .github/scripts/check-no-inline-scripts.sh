#!/bin/sh
# Fail when a built HTML file carries an inline <script> (one without src=).
#
# The Content-Security-Policy of the CRM and the landing (crm/nginx.conf,
# landing/security-headers.conf, deploy/nginx/templates/default.conf.template)
# allows scripts from the site's own origin only, so a browser would refuse to
# run an inline one. JSON-LD blocks (type="application/ld+json") are data, not
# script, and are allowed.
#
# Usage: check-no-inline-scripts.sh <dist directory>
set -eu

dist="${1:?usage: check-no-inline-scripts.sh <dist directory>}"

found=$(find "$dist" -name '*.html' -exec grep -HoE '<script[^>]*>' {} + \
  | grep -v 'src=' \
  | grep -v 'application/ld+json' || true)

if [ -n "$found" ]; then
  echo "::error::Inline <script> in the build; the CSP would block it. Move it to a file in public/:"
  echo "$found"
  exit 1
fi
echo "No inline scripts in $dist"
