#!/bin/sh
# Runs after the template step. Without a certificate the HTTPS server would stop nginx from starting,
# so it is dropped until `certbot certonly` has produced one; with a certificate the domain names redirect to HTTPS.
set -e
CERT=/etc/letsencrypt/live/terraxis.ink/fullchain.pem
if [ -f "$CERT" ]; then
  cat > /etc/nginx/conf.d/http-redirect.inc <<'INC'
if ($host ~* ^(www\.)?terraxis\.ink$) { return 301 https://terraxis.ink$request_uri; }
INC
  echo "ssl-guard: certificate found, HTTPS enabled"
else
  rm -f /etc/nginx/conf.d/ssl.conf
  echo "ssl-guard: no certificate yet, serving HTTP only"
fi
