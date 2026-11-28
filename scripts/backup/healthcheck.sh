#!/bin/sh
# Healthy while the last successful backup run (scheduler.sh) is under 26
# hours old: a nightly run that failed or did not happen shows up as an
# "unhealthy" backup container.
[ -n "$(find /backups/.last-success -mmin -1560 2>/dev/null)" ]
