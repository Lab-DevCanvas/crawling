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
# 어느 인증 기관에 받을지. 기본은 Let's Encrypt다(추가 준비가 필요 없다).
#
# 기본이 아닌 기관을 고르는 이유: Let's Encrypt의 주당 한도는 "등록 도메인"마다 매겨지고, 그
# 등록 도메인이 **공용 하위 도메인 서비스**면 **한도를 모르는 사용자들과 공유한다** — 발급이
# 거절되고 갱신도 같은 추첨이 된다.
#
# | 값 | 자격증명을 어디서 얻는가 |
# |---|---|
# | `letsencrypt`(기본) | 필요 없다 |
# | `gts` | 이 프로젝트의 Public CA에서 아래 [4-1]이 직접 받는다 |
# | `zerossl` | 사람이 그 서비스 화면에서 받아 `ACME_EAB_KID`·`ACME_EAB_HMAC`로 넘긴다 |
# | `eab` | 위와 같되 `ACME_SERVER`까지 직접 넘긴다(다른 기관을 쓸 때) |
ACME="${ACME:-letsencrypt}"
ZEROSSL_DIRECTORY="https://acme.zerossl.com/v2/DV90"
# 비밀값은 들어 있지 않다 — nginx 설정과 설치 절차뿐이다.
BUNDLE="$(mktemp /tmp/taco-api-https.XXXXXX.tar.gz)"
EAB_FILE="$(mktemp /tmp/taco-acme-eab.XXXXXX)"
chmod 600 "$EAB_FILE"
trap 'rm -f "$BUNDLE" "$EAB_FILE"' EXIT
tar -czf "$BUNDLE" -C "$SCRIPT_DIR/.." deploy/api-https scripts/setup_api_https.sh
gcloud compute scp --quiet "$BUNDLE" "$VM_NAME:/tmp/taco-api-https.tar.gz" --zone="$ZONE"

if [ "$ACME" = "gts" ]; then
  echo "[4-1/5] 이 프로젝트의 인증 기관 계정 자격증명 발급"
  gcloud services enable publicca.googleapis.com >/dev/null
  # **한 번만 쓰는 값이다** — 계정을 등록하면 무효가 되고, 받아 두고 쓰지 않으면 이레 뒤 만료된다.
  # 그 뒤의 갱신은 기계에 남은 계정으로 돌아가므로 이 값이 다시 필요하지 않다.
  #
  # 값을 출력하지 않는다. 권한을 좁힌 파일에 쓴 뒤 그 파일만 보낸다 — 명령줄에 두면 같은 기계의
  # 다른 사용자에게 보이고, 로그로 흘러 들어가면 지울 수 없다.
  #
  # **표준 오류를 버리는 이유**: 이 명령은 만들어진 자원을 자기 진행 메시지로 되울리고 그 안에
  # 비밀값이 들어 있다. 실제로 그렇게 로그에 남았다. 받지 못한 경우는 아래에서 파일을 보고
  # 판정하므로, 오류 메시지를 버려도 실패가 조용히 지나가지 않는다.
  gcloud publicca external-account-keys create \
    --format='value[separator="
"](keyId,b64MacKey)' 2>/dev/null \
    | {
      read -r key_id
      read -r mac_key
      {
        echo 'ACME_SERVER=https://dv.acme-v02.api.pki.goog/directory'
        echo "ACME_EAB_KID=$key_id"
        echo "ACME_EAB_HMAC=$mac_key"
        # 이 기관은 계정에 연락처를 요구한다 — 없으면 등록이 거절된다. 지금 이 프로젝트를
        # 다루는 계정을 그대로 쓴다: 그 주소는 이미 같은 제공자에 등록된 것이라 새로 내보내는
        # 정보가 없다. 다른 주소를 쓰려면 ACME_EMAIL로 넘긴다.
        echo "ACME_EMAIL=${ACME_EMAIL:-$(gcloud config get-value account 2>/dev/null)}"
      } >"$EAB_FILE"
    }
  grep -q 'ACME_EAB_KID=.' "$EAB_FILE" || { echo "자격증명을 받지 못했다" >&2; exit 1; }
  gcloud compute scp --quiet "$EAB_FILE" "$VM_NAME:/tmp/taco-acme-eab" --zone="$ZONE"
  echo "  발급됨(값은 출력하지 않는다)"
elif [ "$ACME" = "zerossl" ] || [ "$ACME" = "eab" ]; then
  echo "[4-1/5] 사람이 받아 온 계정 자격증명 전달"
  # **명령줄이 아니라 환경으로 받는다.** 명령줄 인자는 같은 기계의 다른 사용자에게 보이고,
  # 셸 이력에도 남는다. 받은 값은 곧바로 권한을 좁힌 파일로 옮기고 그 파일만 보낸다.
  : "${ACME_EAB_KID:?ACME_EAB_KID를 환경으로 넘겨야 한다}"
  : "${ACME_EAB_HMAC:?ACME_EAB_HMAC를 환경으로 넘겨야 한다}"
  if [ "$ACME" = "zerossl" ]; then
    ACME_SERVER="${ACME_SERVER:-$ZEROSSL_DIRECTORY}"
  else
    : "${ACME_SERVER:?ACME=eab 로는 ACME_SERVER도 넘겨야 한다}"
  fi
  {
    echo "ACME_SERVER=$ACME_SERVER"
    echo "ACME_EAB_KID=$ACME_EAB_KID"
    echo "ACME_EAB_HMAC=$ACME_EAB_HMAC"
    # 연락처는 기관이 요구할 때만 쓰인다. 없으면 설치 쪽이 익명 등록으로 돈다.
    echo "ACME_EMAIL=${ACME_EMAIL:-$(gcloud config get-value account 2>/dev/null)}"
  } >"$EAB_FILE"
  gcloud compute scp --quiet "$EAB_FILE" "$VM_NAME:/tmp/taco-acme-eab" --zone="$ZONE"
  echo "  전달됨(값은 출력하지 않는다) — $ACME_SERVER"
fi

echo "[5/5] 기계에서 설치 (이름이 이 기계를 가리키지 않으면 여기서 멈춘다)"
gcloud compute ssh --quiet "$VM_NAME" --zone="$ZONE" --command="
  set -eu
  rm -rf /tmp/taco-api-https && mkdir -p /tmp/taco-api-https
  tar -xzf /tmp/taco-api-https.tar.gz -C /tmp/taco-api-https
  rm -f /tmp/taco-api-https.tar.gz
  sudo bash /tmp/taco-api-https/scripts/setup_api_https.sh '$API_DOMAIN'
"
