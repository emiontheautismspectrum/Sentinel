# Build context is the repository root (see deploy/docker-compose.yml): the image carries the SPA and the Nginx template.
FROM node:22-alpine AS build
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ .
# Real mode: the deployed site never falls back to demo data. Same-origin API under /api, no token in the bundle.
ENV VITE_API_MODE=real VITE_BACKEND_URL=/api
RUN npx vite build

FROM nginx:1.27-alpine
COPY --from=build /web/dist /usr/share/nginx/html
COPY deploy/nginx/default.conf.template deploy/nginx/ssl.conf.template deploy/nginx/locations.inc.template /etc/nginx/templates/
COPY deploy/nginx/90-ssl-guard.sh /docker-entrypoint.d/90-ssl-guard.sh
RUN chmod +x /docker-entrypoint.d/90-ssl-guard.sh
COPY api/openapi.yaml /usr/share/nginx/html/openapi.yaml
# envsubst only fills API_TOKEN; nginx's own $variables stay untouched
ENV NGINX_ENVSUBST_FILTER=API_TOKEN API_TOKEN=
