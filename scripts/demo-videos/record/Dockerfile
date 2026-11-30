# Headless Chromium + Playwright for the demo recordings. Built from Debian
# packages (the official Playwright image is a 1 GB pull).
FROM node:22-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends chromium fonts-inter fonts-noto-core fonts-noto-color-emoji fonts-dejavu-core \
 && rm -rf /var/lib/apt/lists/*
COPY fonts.conf /etc/fonts/local.conf
WORKDIR /rec
RUN npm init -y >/dev/null && npm i --no-audit --no-fund playwright-core@1.65.1 >/dev/null
ENV CHROMIUM_PATH=/usr/bin/chromium
