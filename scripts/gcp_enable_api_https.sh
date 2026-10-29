#!/usr/bin/env bash
# scripts/gcp_enable_api_https.sh — 일반 API 기계에 이름과 HTTPS를 붙인다.
#
# 역할/범위: 바깥에서 할 수 있는 일만 한다 — 포트를 열고, 설정 파일과 설치 스크립트를 기계에
# 보내고, 거기서 실행한다. 인증서를 받고 nginx를 세우는 일은 scripts/setup_api_https.sh가
# 기계 안에서 한다.
#
# **왜 필요한가**: 구글은 OAuth 리디렉션 주소에 원시 IP도 평문 HTTP도 허용하지 않는다. 그래서
# 브라우저 로그인 경로는 이 기계에 이름과 HTTPS가 붙은 뒤에야 제공자 콘솔에 등록할 수 있다.
#
# 사용법:
#   ./scripts/gcp_enable_api_https.sh <PROJECT_ID> <도메인>
#
# 먼저 되어 있어야 하는 것: 그 도메인의 A 레코드가 이 기계의 고정 주소를 가리킨다. 그 주소는
# 아래 [1/5]가 찍어 준다 — 가리키지 않으면 [5/5]가 거절한다.
set -euo pipefail

PROJECT_ID="${1:?사용법: ./scripts/gcp_enable_api_https.sh <PROJECT_ID> <도메인>}"
API_DOMAIN="${2:?사용법: ./scripts/gcp_enable_api_https.sh <PROJECT_ID> <도메인>}"
ZONE="${ZONE:-us-central1-a}"
VM_NAME="${VM_NAME:-taco-crawling-vm}"
FIREWALL_RULE_NAME="taco-allow-api-https"
NETWORK_TAG="taco-api-https"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "[1/5] 기계 확인"
gcloud config set project "$PROJECT_ID" >/dev/null
EXTERNAL_IP="$(gcloud compute instances describe "$VM_NAME" --zone="$ZONE" \
  --format='get(networkInterfaces[0].accessConfigs[0].natIP)')"
echo "  $VM_NAME 의 주소: $EXTERNAL_IP"
echo "  $API_DOMAIN 의 A 레코드가 이 주소여야 한다."

echo "[2/5] 방화벽 규칙 (80·443, 없으면 생성)"
if ! gcloud compute firewall-rules describe "$FIREWALL_RULE_NAME" >/dev/null 2>&1; then
  gcloud compute firewall-rules create "$FIREWALL_RULE_NAME" \
    --allow=tcp:80,tcp:443 --direction=INGRESS --target-tags="$NETWORK_TAG"
else
  echo "  이미 존재 — 건너뜀"
fi

echo "[3/5] 기계에 그 규칙이 걸리도록 태그 추가"
# 태그를 **더한다**. 덮어쓰면 8000 포트를 여는 기존 태그가 사라져 지금 쓰는 주소가 끊긴다.
gcloud compute instances add-tags "$VM_NAME" --zone="$ZONE" --tags="$NETWORK_TAG" >/dev/null
echo "  $NETWORK_TAG 적용됨"

echo "[4/5] 설정 파일과 설치 스크립트 전송"
# 비밀값은 들어 있지 않다 — nginx 설정과 설치 절차뿐이다.
BUNDLE="$(mktemp /tmp/taco-api-https.XXXXXX.tar.gz)"
trap 'rm -f "$BUNDLE"' EXIT
tar -czf "$BUNDLE" -C "$SCRIPT_DIR/.." deploy/api-https scripts/setup_api_https.sh
gcloud compute scp --quiet "$BUNDLE" "$VM_NAME:/tmp/taco-api-https.tar.gz" --zone="$ZONE"

echo "[5/5] 기계에서 설치 (이름이 이 기계를 가리키지 않으면 여기서 멈춘다)"
gcloud compute ssh --quiet "$VM_NAME" --zone="$ZONE" --command="
  set -eu
  rm -rf /tmp/taco-api-https && mkdir -p /tmp/taco-api-https
  tar -xzf /tmp/taco-api-https.tar.gz -C /tmp/taco-api-https
  rm -f /tmp/taco-api-https.tar.gz
  sudo bash /tmp/taco-api-https/scripts/setup_api_https.sh '$API_DOMAIN'
"
