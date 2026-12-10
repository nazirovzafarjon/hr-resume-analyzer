# Stage 1: Build the Landing static application
FROM node:26-alpine AS builder

WORKDIR /app

COPY package*.json ./
RUN npm ci

# Vite inlines VITE_* values at build time, and .env files are not part of the
# build context, so they arrive as build args (see docker-compose.prod.yml).
# VITE_SITE_URL is required: the build prerenders canonical/hreflang links,
# Open Graph tags and sitemap.xml from it, and fails without it.
ARG VITE_SITE_URL
ARG VITE_APP_URL
ARG VITE_API_BASE_URL
ARG VITE_CONTACT_EMAIL

COPY . .
RUN npm run build

# Stage 2: Serve with minimal hardened Nginx
FROM nginx:1.31-alpine AS runner

# Apply pending Alpine security updates: the base image lags behind them
# (e.g. libxml2), the same as the backend image's apt-get upgrade.
RUN apk upgrade --no-cache

COPY --from=builder /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY security-headers.conf /etc/nginx/security-headers.conf

# The CSP's connect-src must allow the API the Contact form posts to: the
# origin of VITE_API_BASE_URL (unset: the app's default, src/lib/config.ts).
# Only scheme://host[:port] characters get through, so a build arg can never
# inject another directive into the header.
ARG VITE_API_BASE_URL
RUN api_origin="$(printf '%s' "${VITE_API_BASE_URL:-http://localhost:8000/api}" | sed -nE 's#^(https?://[A-Za-z0-9.:-]+)(/.*)?$#\1#p')" \
    && sed -i "s#__API_ORIGIN__#${api_origin}#" /etc/nginx/security-headers.conf \
    && ! grep -q __API_ORIGIN__ /etc/nginx/security-headers.conf

EXPOSE 80

HEALTHCHECK --interval=15s --timeout=3s --retries=3 \
    CMD wget --no-verbose --tries=1 --spider http://127.0.0.1:80/ || exit 1

CMD ["nginx", "-g", "daemon off;"]
