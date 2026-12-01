#!/usr/bin/env bash
# RAG 기계에서 **주소가 바뀌었을 때** 인증서를 그 주소로 다시 받는다.
#
# 실행법: 이 파일을 RAG 기계의 `/opt/taco/on-ip-change.sh`로 두면 `report_ip.sh`가 부른다.
#   sudo bash scripts/rag_on_ip_change.sh install   # 그 자리에 설치한다
#
# ## 왜 필요한가
#
# 이 기계의 인증서는 **도메인이 아니라 주소 자체로** 발급된다(RAG에는 이름이 없다). 유동
# 주소를 쓰기로 했으므로 기계가 다시 뜰 때마다 주소가 달라지고, 그러면 **직전 주소로 받은
# 인증서가 더 이상 맞지 않는다.** 바깥에서 부르는 쪽은 인증서 오류로 막히고, 사람이
# 알아차려 다시 발급할 때까지 검색이 죽는다.
#
# 그 사이를 사람 없이 메운다. 주소가 바뀐 것을 안 그 순간에 같은 기계에서 다시 받는다.
#
# 설치 묶음(`deploy/rag-https`)과 발급 스크립트를 `/opt/taco/rag-https`에 함께 둔다 —
# `/tmp`에 두면 재부팅에 사라져, 정작 주소가 바뀌는 그때 없다.
set -eu

HOME_DIR="/opt/taco/rag-https"

if [ "${1:-}" = "install" ]; then
  here="$(cd "$(dirname "$0")/.." && pwd)"
  install -d -m 755 "$HOME_DIR/scripts" "$HOME_DIR/deploy/rag-https"
  install -m 755 "$here/scripts/setup_rag_https.sh" "$HOME_DIR/scripts/setup_rag_https.sh"
  cp -f "$here"/deploy/rag-https/* "$HOME_DIR/deploy/rag-https/"
  install -m 755 "$0" /opt/taco/on-ip-change.sh
  echo "설치 완료 — $HOME_DIR"
  exit 0
fi

NEW_IP="${1:-}"
if [ -z "$NEW_IP" ]; then
  echo "쓰는 법: $0 <새 주소>" >&2
  exit 2
fi

if [ ! -x "$HOME_DIR/scripts/setup_rag_https.sh" ]; then
  echo "발급 스크립트가 없다 — $HOME_DIR (install 을 먼저 돌린다)" >&2
  exit 1
fi

cd "$HOME_DIR/scripts"
# 발급은 바깥 기관을 부르므로 실패할 수 있다. 실패를 **삼키지 않는다** — 부르는 쪽이 그것을
# 알림에 적어야 사람이 손댈 수 있다.
bash setup_rag_https.sh "$NEW_IP"
