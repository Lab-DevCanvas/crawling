#!/usr/bin/env bash
# 자동 수정 고리가 실행될 준비를 한다 — 고리 이미지와 작업 복사본.
#
# 실행: 수집 서버에서 `bash <릴리스 폴더>/deploy/repair/prepare.sh`. `scripts/gcp_deploy.sh`가 배포마다
# 부른다. 여러 번 실행해도 결과가 같다.
#
# 이름과 경로는 `dags/_config.py`의 `RepairConfig` 기본값과 같아야 한다(시험이 대조한다).
set -euo pipefail

IMAGE="taco-repair-loop"
WORKSPACE="/opt/taco/repair-workspace"
IO_DIR="/opt/taco/repair-io"
OWNER="1000:1000"
REPOSITORY="https://github.com/Lab-DevCanvas/crawling.git"
INPUTS_LABEL="taco.repair.inputs"

cd "$(dirname "${BASH_SOURCE[0]}")/../.."

# 이미지에 들어가는 것이 바뀌었을 때만 다시 만든다. 이 기계는 메모리 2GB와 디스크 10GB를 사용자
# API와 함께 쓰므로 배포마다 만들지 않는다. 저장소 코드는 이미지가 아니라 작업 복사본에서 읽는다.
wanted="$(cat requirements.txt requirements-dev.txt Dockerfile deploy/repair/Dockerfile | sha256sum | cut -c1-16)"
built="$(sudo docker image inspect "$IMAGE" --format "{{index .Config.Labels \"$INPUTS_LABEL\"}}" 2>/dev/null || true)"
if [ "$wanted" = "$built" ]; then
  echo "  고리 이미지: 바뀐 것이 없어 다시 만들지 않는다 ($built)"
else
  sudo docker build --label "$INPUTS_LABEL=$wanted" -f deploy/repair/Dockerfile -t "$IMAGE" .
  # 이름을 잃은 앞 이미지를 지운다.
  sudo docker image prune -f >/dev/null
  echo "  고리 이미지: 새로 만들었다 ($wanted)"
fi

if sudo test -d "$WORKSPACE/.git"; then
  echo "  작업 복사본: 이미 있다 — 회차가 시작할 때 main의 최신 커밋으로 맞춘다"
else
  # 컨테이너의 사용자가 소유해야 git이 거절하지 않으므로 그 사용자로 복제한다.
  sudo install -d -o "${OWNER%:*}" -g "${OWNER#*:}" "$WORKSPACE"
  sudo docker run --rm --user "$OWNER" -e HOME=/tmp -v "$WORKSPACE:/workspace" \
    --entrypoint git "$IMAGE" clone --quiet "$REPOSITORY" /workspace
  echo "  작업 복사본: 새로 만들었다"
fi
# 회차의 입력을 적는 폴더. 오케스트레이터의 계정은 docker 묶음에 속한다. `/tmp` 아래에 두면 먼저
# 만든 계정이 소유자가 되어 다른 계정이 쓰지 못한다.
sudo install -d -o root -g docker -m 2775 "$IO_DIR"
# 작업 복사본에 비밀값 파일이 있으면 모형이 쓴 코드가 읽을 수 있다.
sudo rm -f "$WORKSPACE/.env"
