#!/usr/bin/env bash
# 일반 API VM에서 실행: sudo bash scripts/setup_api_https.sh <도메인>
#
# 이 기계 앞에 nginx를 세우고, 그 도메인의 인증서를 받아 443을 열고 컨테이너(8000)로 넘긴다.
# 컨테이너와 수집 cron은 건드리지 않는다 — 8000 포트도 그대로 남는다.
#
# **왜 도메인이 필요한가**: 구글은 OAuth 리디렉션 주소에 원시 IP를 허용하지 않고(localhost만
# 예외) 평문 HTTP도 허용하지 않는다. 그래서 이 기계에 HTTPS와 이름이 붙기 전까지는 브라우저
# 로그인 경로를 **제공자 콘솔에 등록조차 할 수 없다**. 근거와 남은 손일은
# docs/accounts-and-auth.md가 소유한다.
#
# 먼저 되어 있어야 하는 것(이 스크립트는 확인만 한다):
#   1. 그 도메인의 A 레코드가 이 기계의 고정 주소를 가리킨다.
#   2. 80·443 포트가 열려 있다. 그 방화벽 규칙은 scripts/gcp_enable_api_https.sh가 만든다.
set -euo pipefail

API_DOMAIN="${1:?사용법: sudo bash scripts/setup_api_https.sh <도메인>}"
# 이름만 받는다. 주소를 받으면 인증 기관이 거절하고, 그 실패는 한참 뒤 갱신 때 드러난다.
printf '%s' "$API_DOMAIN" | grep -Eq '^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$' \
  || { echo "도메인 이름이 아니다: $API_DOMAIN" >&2; exit 1; }

DEPLOY_FILES="$(cd "$(dirname "$0")/../deploy/api-https" && pwd)"
export DEBIAN_FRONTEND=noninteractive

# 이름이 **이 기계**를 가리키는지 먼저 본다. 틀린 채로 진행하면 인증 기관이 거절하는데, 그
# 거절은 발급 시도 횟수를 깎는다 — 몇 번 반복하면 그 이름으로는 한동안 받을 수 없다.
MY_IP="$(curl -fsS -H 'Metadata-Flavor: Google' \
  'http://metadata.google.internal/computeMetadata/v1/instance/network-interfaces/0/access-configs/0/external-ip')"
RESOLVED="$(getent ahostsv4 "$API_DOMAIN" | awk 'NR==1 {print $1}')"
if [ "$RESOLVED" != "$MY_IP" ]; then
  echo "$API_DOMAIN 이 이 기계를 가리키지 않는다 (가리키는 곳: ${RESOLVED:-없음}, 이 기계: $MY_IP)" >&2
  echo "도메인 관리 화면에서 A 레코드를 $MY_IP 로 맞춘 뒤 다시 실행한다." >&2
  exit 1
fi

apt-get -o Acquire::ForceIPv4=true update -qq
apt-get -o Acquire::ForceIPv4=true install -y -qq nginx python3-venv
python3 -m venv /opt/taco-certbot
/opt/taco-certbot/bin/pip install --disable-pip-version-check 'certbot==5.8.0'
install -d -m 755 /var/www/api-acme

# 기본 사이트를 지우는 이유: 두 설정이 같은 80 포트에 default_server로 앉으면 nginx가 뜨지 않는다.
rm -f /etc/nginx/sites-enabled/default
install -m 644 "$DEPLOY_FILES/bootstrap.conf" /etc/nginx/conf.d/api-http.conf
nginx -t
systemctl enable --now nginx
systemctl reload nginx

/opt/taco-certbot/bin/certbot certonly --non-interactive --agree-tos \
  --register-unsafely-without-email --webroot --webroot-path /var/www/api-acme \
  -d "$API_DOMAIN" --cert-name taco-api --keep-until-expiring

# 인증서가 생긴 뒤에야 평문 요청을 돌려보낸다. 순서를 바꾸면 인증 기관이 돌려보냄에 걸려
# 인증서를 발급하지 못한다.
rm -f /etc/nginx/conf.d/api-http.conf
sed "s/__API_DOMAIN__/$API_DOMAIN/g" "$DEPLOY_FILES/api.conf.template" > /etc/nginx/conf.d/api.conf
nginx -t
systemctl reload nginx

RENEW_HOOK_DIR=/etc/letsencrypt/renewal-hooks/deploy
install -d -m 755 "$RENEW_HOOK_DIR"
printf '%s\n' '#!/bin/sh' 'nginx -t && systemctl reload nginx' > "$RENEW_HOOK_DIR/api-nginx"
chmod 755 "$RENEW_HOOK_DIR/api-nginx"
install -m 644 "$DEPLOY_FILES/api-cert-renew.service" /etc/systemd/system/
install -m 644 "$DEPLOY_FILES/api-cert-renew.timer" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now api-cert-renew.timer
systemctl is-active nginx api-cert-renew.timer

echo ""
echo "=== HTTPS 적용됨: https://$API_DOMAIN ==="
echo "확인: curl https://$API_DOMAIN/health"
echo ""
echo "남은 일 — 이 기계의 .env에 아래 넷을 넣고 컨테이너를 다시 띄운다:"
echo "  GOOGLE_OAUTH_REDIRECT_URI=https://$API_DOMAIN/auth/google/callback"
echo "  OAUTH_SUCCESS_REDIRECT=<프런트의 로그인 후 화면 주소>"
echo "  OAUTH_COOKIE_CROSS_SITE=true"
echo "  CORS_ALLOW_ORIGINS=[\"<프런트 주소>\"]"
echo "그리고 같은 주소를 구글 콘솔의 '승인된 리디렉션 URI'에 **한 글자도 다르지 않게** 넣는다."
