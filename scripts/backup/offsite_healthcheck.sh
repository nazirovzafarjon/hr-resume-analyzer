#!/bin/sh
# Healthy while the last off-site run that succeeded is under 28 hours old.
[ -n "$(find /state/.last-success -mmin -1680 2>/dev/null)" ]
