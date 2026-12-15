#!/usr/bin/env bash
# 기계의 **환경파일만** 다시 쓴다. 코드·이미지·컨테이너는 건드리지 않는다.
#
# 실행: bash scripts/refresh_machine_env.sh <GCP 프로젝트>
#
# 이 스크립트가 있는 이유: 비밀값은 배포 때만 기계에 도달했다. 그래서 키를 비밀값 저장소에
# 넣어도 **코드가 바뀌기 전까지는 켜지지 않았다.** 켜는 일이 배포를 요구하면 "키만 넣으면
# 된다"가 거짓이 된다.
#
# 렌더링은 배포와 **같은 렌더러**를 쓴다(`render_deploy_env.sh`) — 다른 경로로 만들면 두
# 환경파일이 조용히 달라지고, 어느 쪽이 맞는지 알 수 없게 된다.
set -euo pipefail

PROJECT_ID="${1:?GCP 프로젝트가 필요하다}"
VM_NAME="${COLLECTOR_VM_NAME:-taco-crawling-vm}"
ZONE="${COLLECTOR_GCP_ZONE:-us-central1-a}"
HERE="$(cd "$(dirname "$0")" && pwd)"

# 권한을 먼저 좁힌 뒤 쓰고, 끝나면 지운다. 표준 입력으로 흘려보내지 않는 이유는 배포 쪽과 같다 —
# 값에 따라 셸이 해석을 바꿀 수 있다.
ENV_TRANSFER="$(mktemp /tmp/taco-env-refresh.XXXXXX)"
chmod 600 "$ENV_TRANSFER"
trap 'rm -f "$ENV_TRANSFER"' EXIT

bash "$HERE/render_deploy_env.sh" "$HERE/../.env.example" > "$ENV_TRANSFER"
echo "[1/2] 환경변수 $(wc -l < "$ENV_TRANSFER")개 전달 (값은 출력하지 않는다)"

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
gcloud compute scp --quiet --project="$PROJECT_ID" --zone="$ZONE" \
  "$ENV_TRANSFER" "$VM_NAME:/tmp/taco-refresh-$STAMP.env"

# 두 자리에 같은 값을 둔다. 홈의 파일은 사람과 상시 컨테이너가 쓰고, `/etc/taco/collector.env`는
# 오케스트레이터가 이 기계에서 회차 컨테이너를 띄울 때 쓴다(다른 신원이라 홈의 600 파일을 못 읽는다).
# 배포가 두 자리에 두는 것과 **같은 규칙**이다.
gcloud compute ssh --quiet --project="$PROJECT_ID" --zone="$ZONE" "$VM_NAME" --command="
  set -eu
  umask 077
  mkdir -p ~/crawling
  mv /tmp/taco-refresh-$STAMP.env ~/crawling/.env
  chmod 600 ~/crawling/.env
  sudo install -d -m 755 /etc/taco
  sudo install -m 640 -o root -g docker ~/crawling/.env /etc/taco/collector.env
  # 고리의 자격증명만 **따로** 둔다(`/opt/taco/repair.env`).
  #
  # 왜 쪼개는가: 자동 수정 고리의 컨테이너는 이 파일 하나를 통째로 받는다. 수집용 환경파일을
  # 그대로 주면 고리가 DB 비밀번호도, 플랫폼 토큰도, 결제가 걸린 키도 함께 들고 돈다 — 고리는
  # 모형이 쓴 코드를 실행하는 자리이므로 그 폭이 그대로 위험이 된다. 그래서 고리가 쓰는 한
  # 가지만 넣는다.
  #
  # 특히 `ANTHROPIC_API_KEY`가 섞이면 안 된다 — 그 변수는 구독 자격증명보다 우선해서, 구독으로
  # 돌 줄 알았던 고리가 종량 과금으로 돌고 그 사실은 청구서가 올 때까지 아무 신호도 내지 않는다.
  sudo install -d -m 755 /opt/taco
  if grep -q '^CLAUDE_CODE_OAUTH_TOKEN=' ~/crawling/.env; then
    umask 077
    grep '^CLAUDE_CODE_OAUTH_TOKEN=' ~/crawling/.env > /tmp/taco-repair.env
    sudo install -m 640 -o root -g docker /tmp/taco-repair.env /opt/taco/repair.env
    rm -f /tmp/taco-repair.env
  fi
"
echo "[2/2] 환경파일 교체 완료 — 다음 회차부터 새 값이 듣는다(컨테이너는 재시작하지 않았다)"
