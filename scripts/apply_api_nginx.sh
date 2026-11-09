#!/usr/bin/env bash
# scripts/apply_api_nginx.sh — 앞단(nginx) 설정 **만** 기계에 반영한다. 인증서는 건드리지 않는다.
#
# 역할/범위: 저장소의 `deploy/api-https/api.conf.template`을 도메인으로 렌더해
# `/etc/nginx/conf.d/api.conf`로 설치하고, 문법 검사 뒤 reload한다. 그게 전부다.
#
# ## 왜 따로 있는가
#
# 템플릿을 live 설정으로 만드는 자리가 `setup_api_https.sh` 하나뿐이었는데, 그 스크립트는
# **인증서를 발급한다.** 발급에는 기관의 횟수 제한이 있어 문서가 "다시 돌리지 말라"고 적어 두었고,
# 그래서 앞단 설정을 고쳐도 기계에 올릴 길이 문서상 없었다. 실제로 작업대 경로(`/workbench`)를
# 열 때 사람이 손으로 설치했고, 그 사실은 저장소 어디에도 남지 않았다 — 그런 단계는 다음 사람이
# 재현할 수 없고, 템플릿과 live 설정이 갈라져도 아무도 알아채지 못한다.
#
# ## 왜 배포가 자동으로 부르지 않는가
#
# 이 스크립트는 **sudo가 필요하고 기계 위에서 돈다.** 배포는 그 기계에 ssh로 들어가지만,
# 앞단 설정을 매 배포마다 덮어쓰면 사람이 기계에서 급히 고친 것(장애 대응)이 말없이 날아간다.
# 그래서 사람이 의도를 갖고 부르는 자리로 둔다 — 대신 **무엇을 바꿀지 먼저 보여 준다.**
#
# 실행(기계 위에서):
#   sudo bash scripts/apply_api_nginx.sh <도메인>            # 차이만 보여 준다
#   sudo bash scripts/apply_api_nginx.sh <도메인> --apply    # 설치하고 reload한다
set -euo pipefail

API_DOMAIN="${1:-}"
MODE="${2:-}"
if [ -z "$API_DOMAIN" ]; then
  echo "사용법: sudo bash scripts/apply_api_nginx.sh <도메인> [--apply]" >&2
  exit 2
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TEMPLATE="$SCRIPT_DIR/../deploy/api-https/api.conf.template"
LIVE=/etc/nginx/conf.d/api.conf
RENDERED="$(mktemp)"
trap 'rm -f "$RENDERED"' EXIT

sed "s/__API_DOMAIN__/$API_DOMAIN/g" "$TEMPLATE" > "$RENDERED"

if [ ! -f "$LIVE" ]; then
  echo "지금 설치된 설정이 없다: $LIVE"
elif diff -u "$LIVE" "$RENDERED"; then
  echo "이미 같다 — 할 일이 없다."
  exit 0
fi

if [ "$MODE" != "--apply" ]; then
  echo
  echo "위가 적용될 차이다. 적용하려면 --apply 를 붙여 다시 부른다."
  exit 0
fi

# 되돌릴 사본을 먼저 남긴다. 앞단이 깨지면 API 전체가 바깥에서 사라진다.
if [ -f "$LIVE" ]; then
  cp -a "$LIVE" "$LIVE.bak-$(date +%Y%m%dT%H%M%S)"
fi
install -m 644 "$RENDERED" "$LIVE"
if ! nginx -t; then
  echo "문법 검사 실패 — 직전 설정으로 되돌린다" >&2
  LAST_BACKUP="$(ls -1t "$LIVE".bak-* 2>/dev/null | head -1 || true)"
  if [ -n "$LAST_BACKUP" ]; then cp -a "$LAST_BACKUP" "$LIVE"; fi
  exit 1
fi
systemctl reload nginx
echo "적용했다: $LIVE"
