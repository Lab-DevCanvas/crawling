#!/usr/bin/env bash
# cron/collect_all.sh — 배포 서버(GCP e2-micro VM)의 cron이 호출하는 수집 실행 루프.
#
# 역할/범위: "어떤 소스를 어떤 순서로 수집하고 무엇을 저장하는가"는 여기서 정하지 않는다
# (그건 src/core/services/collection/crawl_runner.py의 몫이다). 이 스크립트가 정하는 것은 단 하나,
# **수집을 어떤 프로세스 경계에서 돌리는가**다 — 소스마다 수명이 짧은 별도 컨테이너를 띄워
# 순차 실행하고, 각 컨테이너에 메모리 상한을 건다.
#
# 왜 `docker exec taco-api`가 아니라 소스별 `docker run`인가:
#   1. 메모리 누적 차단 — 전체를 한 프로세스에서 돌리면 한 소스가 파싱에 쓴 메모리가 파이썬
#      프로세스에 남아 다음 소스로 누적된다(RAM 1GB에서는 이 차이가 크다). 컨테이너가 소스마다
#      끝나면 메모리가 전부 OS로 반환된다.
#   2. API 서버 보호 — `docker exec`는 API 컨테이너의 cgroup 안에서 돌기 때문에, 수집이
#      메모리 상한에 부딪히면 커널이 그 cgroup에서 가장 큰 프로세스(=uvicorn)를 죽일 수 있다.
#      별도 컨테이너로 분리하면 터져도 그 컨테이너만 죽고 API는 영향을 받지 않는다.
#   3. 호스트 보호 — 상한이 없으면 수집이 VM 전체 메모리를 먹고 dockerd/containerd까지 멈춰
#      서버가 통째로 응답 불능이 된다(2026-09-19에 실제로 발생 — cron/README.md "사고 이력" 참고).
#      그 경우 `--restart` 정책조차 무용지물이다. 되살릴 도커 자체가 죽기 때문이다.
#
# 소스 목록은 여기에 적지 않는다 — `run_collectors.py --list`가 `build_collectors()`에서 뽑아
# 출력한 것을 그대로 쓴다. 셸 스크립트에 소스 이름을 복사해두면 collector를 추가할 때 두 곳을
# 고쳐야 하고, 한쪽을 빠뜨려도 조용히 누락된다.
#
# 한 소스가 실패해도 다음 소스로 계속 진행한다(전체가 한 소스 때문에 멈추면 안 된다). 실패가
# 하나라도 있으면 마지막에 1로 끝나므로 cron 로그에서 성공/실패가 구분된다.
#
# 사용법(VM에서 cron이 호출하는 형태 그대로):
#   cd ~/crawling && sudo bash cron/collect_all.sh
# 환경변수로 조정 가능: IMAGE_NAME, ENV_FILE, COLLECTOR_MEMORY_LIMIT.

set -uo pipefail

IMAGE_NAME="${IMAGE_NAME:-taco-infocroll-api}"
ENV_FILE="${ENV_FILE:-.env}"

# 수집 컨테이너 하나의 메모리 상한. VM 총 1GB에서 호스트(Debian + dockerd)가 약 250MB를 쓰고
# API 컨테이너가 상한 300MB를 잡으므로(scripts/gcp_deploy.sh의 API_MEMORY_LIMIT), 남는 범위
# 안에서 400MB를 준다. 상한을 넘기면 그 수집 컨테이너만 커널에 종료되고 다음 소스로 넘어간다 —
# 호스트나 API가 함께 죽는 것보다 낫다는 판단이다.
COLLECTOR_MEMORY_LIMIT="${COLLECTOR_MEMORY_LIMIT:-400m}"

# 소스 하나가 컨테이너 안에서 스스로 끝낼 시간(초). 없으면 응답 없는 컨테이너 하나가 이후 소스를
# 무한히 막는다. 값은 DAG 배선과 같아야 한다(scripts/checks/collection_parity.py가 맞춰 본다).
COLLECTOR_TIME_LIMIT_SECONDS="${COLLECTOR_TIME_LIMIT_SECONDS:-1740}"

# `--memory-swap`을 `--memory`와 같게 둬 스왑 사용을 막는다. 이 VM에는 스왑이 없지만, 나중에
# 스왑을 켜더라도 수집이 스왑으로 흘러들어가 디스크를 때리며 호스트를 느리게 만드는 일이
# 없어야 한다(위 3번 사고의 증상이 정확히 그것이었다).
# `--rm`은 컨테이너가 끝나면 그 **로그까지** 지운다. 그래서 기계의 journald로 보낸다 —
# 꼬리표로 회차를 거를 수 있고, 보관 기간은 기계가 소유한다(`scripts/gcp_vm_ready.sh`).
# 오케스트레이터 경로도 같은 값을 붙인다(`scripts/orchestration/containers.py`). 두 경로가
# 다르면 "되돌렸을 때 결과가 전과 같다"를 말할 수 없고, 관문이 그 어긋남을 막는다.
DOCKER_RUN_OPTS=(
  --rm
  --log-driver journald
  --log-opt "tag=$IMAGE_NAME"
  --memory="$COLLECTOR_MEMORY_LIMIT"
  --memory-swap="$COLLECTOR_MEMORY_LIMIT"
  --env-file "$ENV_FILE"
  "$IMAGE_NAME"
)

echo "=== [collect_all] 시작 $(date -Is) (소스별 컨테이너, 상한 ${COLLECTOR_MEMORY_LIMIT}) ==="

sources=$(docker run "${DOCKER_RUN_OPTS[@]}" python scripts/run_collectors.py --list)
if [ -z "$sources" ]; then
  echo "[collect_all] 실행 가능한 소스가 없다 — 이미지나 .env를 확인하라"
  exit 1
fi

failed=()
for source in $sources; do
  echo "--- [collect_all] $source 시작 $(date -Is) ---"
  # `if ! cmd` 안에서는 $?가 부정 연산의 결과(0)라 원래 종료 코드를 볼 수 없다 — 따로 받는다.
  status=0
  docker run "${DOCKER_RUN_OPTS[@]}" timeout -k 30 "$COLLECTOR_TIME_LIMIT_SECONDS" python scripts/run_collectors.py "$source" || status=$?
  if [ "$status" -ne 0 ]; then
    # 컨테이너가 메모리 상한에 걸려 커널에 죽으면 종료 코드 137(=128+SIGKILL)로 나온다.
    if [ "$status" -eq 137 ]; then
      echo "[collect_all] $source: 메모리 상한(${COLLECTOR_MEMORY_LIMIT}) 초과로 종료됨"
    fi
    failed+=("$source")
  fi
done

if [ ${#failed[@]} -gt 0 ]; then
  echo "=== [collect_all] 종료 $(date -Is) — 실패한 소스: ${failed[*]} ==="
  exit 1
fi

echo "=== [collect_all] 종료 $(date -Is) — 전체 소스 성공 ==="
