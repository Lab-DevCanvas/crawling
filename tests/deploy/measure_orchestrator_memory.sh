#!/usr/bin/env bash
# 오케스트레이터가 메모리 상한 안에서 여유를 갖고 뜨는지 실제로 띄워 재는 CI 관문.
#
# 왜 필요한가: 구성요소 목록은 단위 테스트가 보지만 "그 구성으로 실제 얼마를 쓰는가"는 띄워 봐야
# 안다. 유휴 사용량이 높으면 작업이 얹히는 순간 OOM으로 죽고, 그때 남은 회차가 이후 예정을 막는다
# (2026-10-31 실제 발생, 당시 유휴 사용량은 상한의 88%).
#
# 판정: 유휴 사용량이 상한의 60% 이하, OOM 0회, 화면·스케줄러가 건강하다고 응답.
# 60%인 이유: 작업 하나가 프로세스·클라우드 명령줄로 300MiB 안팎을 더 쓰고, 그래도 운영 기준(피크 85%)
# 안에 들어와야 한다.
#
# 사용법: bash tests/deploy/measure_orchestrator_memory.sh <이미지> [유휴 대기 초]
set -euo pipefail

IMAGE="${1:?이미지 이름이 필요하다}"
SETTLE_SECONDS="${2:-150}"
LIMIT_MIB=1500
MAX_IDLE_PERCENT=60
NAME="orchestrator-memory-probe"

cleanup() { docker rm -f "$NAME" >/dev/null 2>&1 || true; }
trap cleanup EXIT
cleanup

STATE="$(mktemp -d)"
chmod 777 "$STATE"

docker run -d --name "$NAME" \
  --memory="${LIMIT_MIB}m" --memory-swap="${LIMIT_MIB}m" \
  -v "$PWD:/repo:ro" -v "$STATE:/opt/airflow" \
  -e AIRFLOW__CORE__DAGS_FOLDER=/repo/dags \
  -e AIRFLOW__CORE__LOAD_EXAMPLES=False \
  -e PYTHONPATH=/repo \
  "$IMAGE" bash /repo/deploy/airflow/run-components.sh >/dev/null

sleep "$SETTLE_SECONDS"

if [ "$(docker inspect "$NAME" --format '{{.State.Running}}')" != "true" ]; then
  echo "컨테이너가 떠 있지 않다" >&2
  docker logs --tail 40 "$NAME" >&2
  exit 1
fi
if [ "$(docker inspect "$NAME" --format '{{.State.OOMKilled}}')" = "true" ]; then
  echo "메모리 상한에 걸려 죽었다" >&2
  exit 1
fi

health="$(docker exec "$NAME" python -c "import urllib.request as u; print(u.urlopen('http://localhost:8080/api/v2/monitor/health', timeout=10).read().decode())")"
echo "상태: $health"
case "$health" in
  *'"scheduler":{"status":"healthy"'*) ;;
  *) echo "스케줄러가 건강하지 않다" >&2; exit 1 ;;
esac

usage_mib="$(docker stats --no-stream --format '{{.MemUsage}}' "$NAME" | awk '{print $1}' | awk '/GiB/{sub("GiB","");printf "%d", $1*1024; exit} /MiB/{sub("MiB","");printf "%d", $1; exit}')"
percent=$(( usage_mib * 100 / LIMIT_MIB ))
echo "유휴 사용량: ${usage_mib}MiB / ${LIMIT_MIB}MiB (${percent}%)"
if [ "$percent" -gt "$MAX_IDLE_PERCENT" ]; then
  echo "유휴 사용량이 ${MAX_IDLE_PERCENT}%를 넘는다 — 작업이 얹히면 상한에 걸린다" >&2
  exit 1
fi
