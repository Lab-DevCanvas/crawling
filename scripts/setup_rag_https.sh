#!/usr/bin/env bash
# GCP RAG VM에서 실행: sudo bash scripts/setup_rag_https.sh <고정 IPv4>
# nginx는 인증된 검색 경로만 제공한다. API·DB 컨테이너 포트는 변경하지 않는다.
set -euo pipefail
RAG_IP="${1:?static IPv4 required}"
python3 -c 'import ipaddress,sys; assert ipaddress.ip_address(sys.argv[1]).version == 4' "$RAG_IP"
DEPLOY_FILES="$(cd "$(dirname "$0")/../deploy/rag-https" && pwd)"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq nginx python3-venv
python3 -m venv /opt/taco-certbot
/opt/taco-certbot/bin/pip install --disable-pip-version-check 'certbot==5.8.0'
install -d -m 755 /var/www/rag-acme
install -d -m 700 /etc/taco-rag
python3 - <<'PY'
from pathlib import Path
import secrets
root = Path('/etc/taco-rag')
p = root / 'service-token'
if not p.exists():
    p.write_text(secrets.token_urlsafe(48))
p.chmod(0o600)
token = p.read_text().strip()
assert len(token) >= 48 and all(c.isalnum() or c in '_-' for c in token)
config = root / 'auth-map.conf'
config.write_text('map $http_authorization $rag_authorized {\n    default 0;\n    "Bearer ' + token + '" 1;\n}\n')
config.chmod(0o600)
PY
rm -f /etc/nginx/sites-enabled/default
install -m 644 "$DEPLOY_FILES/bootstrap.conf" /etc/nginx/conf.d/rag-http.conf
nginx -t
systemctl enable --now nginx
systemctl reload nginx
/opt/taco-certbot/bin/certbot certonly --non-interactive --agree-tos --register-unsafely-without-email \
  --preferred-profile shortlived --webroot --webroot-path /var/www/rag-acme \
  --ip-address "$RAG_IP" --cert-name rag-ip --keep-until-expiring
sed "s/__RAG_IP__/$RAG_IP/g" "$DEPLOY_FILES/api.conf.template" > /etc/nginx/conf.d/rag-api.conf
nginx -t
systemctl reload nginx
install -d -m 755 /etc/letsencrypt/renewal-hooks/deploy
printf '%s\n' '#!/bin/sh' 'nginx -t && systemctl reload nginx' > /etc/letsencrypt/renewal-hooks/deploy/rag-nginx
chmod 755 /etc/letsencrypt/renewal-hooks/deploy/rag-nginx
install -m 644 "$DEPLOY_FILES/rag-cert-renew.service" /etc/systemd/system/
install -m 644 "$DEPLOY_FILES/rag-cert-renew.timer" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now rag-cert-renew.timer
systemctl is-active nginx rag-cert-renew.timer
