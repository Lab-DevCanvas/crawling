#!/usr/bin/env bash
# scripts/smoke_image.sh — 배포할 이미지를 **실제로 빌드해서 띄워 보고** 요청이 처리되는지 본다.
#
# 역할/범위: "배포하면 뜨는가"를 배포하기 전에 묻는다. 지금까지 이 저장소의 검증은 테스트와 정적
# 검사였고, 그것들은 **이미지가 실제로 기동하는지는 말해 주지 않는다** — 의존성 설치가 깨지거나,
# 이미지에 빠진 파일이 있거나, 운영 메모리 상한에서 뜨지 못하는 경우가 전부 통과한다.
#
# 무엇을 보는가:
#   1. 이미지가 빌드된다.
#   2. **운영과 같은 메모리 상한**에서 기동한다 — 상한 안에서 못 뜨면 배포 후에야 알게 된다.
#   3. `/health`가 응답한다.
#   4. **DB를 거치는 경로**가 응답한다. `/health`는 저장소를 건드리지 않으므로, 그것만 보면
#      DB 배선이 깨져도 통과한다.
#
# 쓰는 저장소는 **일회용 컨테이너**다 — 운영 원장에 닿지 않는다.
#
# 사용법: ./scripts/smoke_image.sh

set -euo pipefail

IMAGE="${SMOKE_IMAGE:-taco-api:smoke}"
NETWORK="${SMOKE_NETWORK:-taco-smoke}"
MONGO_NAME="${SMOKE_MONGO_NAME:-taco-smoke-mongo}"
API_NAME="${SMOKE_API_NAME:-taco-smoke-api}"
API_PORT="${SMOKE_API_PORT:-18000}"

# 운영이 쓰는 상한과 같은 값. 여기서 뜨지 못하면 배포해도 뜨지 못한다.
# 이 값의 단일 출처는 scripts/gcp_deploy.sh의 API_MEMORY_LIMIT이고, 어긋나면 확인이 잡는다.
MEMORY_LIMIT="${SMOKE_MEMORY_LIMIT:-300m}"

cleanup() {
  docker rm -f "$API_NAME" "$MONGO_NAME" >/dev/null 2>&1 || true
  docker network rm "$NETWORK" >/dev/null 2>&1 || true
}
trap cleanup EXIT
cleanup

echo "[1/5] 이미지 빌드"
docker build --build-arg BUILD_REVISION="$(git rev-parse HEAD)" -t "$IMAGE" .

echo "[2/5] 일회용 저장소 기동"
docker network create "$NETWORK" >/dev/null
docker run -d --name "$MONGO_NAME" --network "$NETWORK" --memory=512m mongo:7 >/dev/null
for _ in $(seq 1 30); do
  if docker exec "$MONGO_NAME" mongosh --quiet --eval "db.adminCommand('ping').ok" >/dev/null 2>&1; then
    break
  fi
  sleep 2
done
docker exec "$MONGO_NAME" mongosh --quiet --eval "db.adminCommand('ping').ok" >/dev/null

echo "[3/5] 운영과 같은 메모리 상한($MEMORY_LIMIT)으로 기동"
# 맞바꿈을 열어 두면 상한을 넘겨도 느려지기만 해서 **사고가 보이지 않는다** — 운영과 같게 막는다.
docker run -d --name "$API_NAME" --network "$NETWORK" \
  --memory="$MEMORY_LIMIT" --memory-swap="$MEMORY_LIMIT" \
  -p "$API_PORT:8000" \
  -e MONGODB_URI="mongodb://$MONGO_NAME:27017" \
  -e MONGODB_DB_NAME=smoke \
  -e API_ENV=smoke \
  "$IMAGE" >/dev/null

echo "[4/5] /health 응답 확인"
for _ in $(seq 1 30); do
  if curl -fsS "http://localhost:$API_PORT/health" >/dev/null 2>&1; then break; fi
  sleep 2
done
if ! curl -fsS "http://localhost:$API_PORT/health" >/dev/null; then
  echo "  기동하지 못했다 — 컨테이너 기록:" >&2
  docker logs "$API_NAME" 2>&1 | tail -40 >&2
  echo "  종료 상태(137이면 메모리 상한을 넘겨 죽은 것이다):" >&2
  docker inspect "$API_NAME" --format '{{.State.Status}} exit={{.State.ExitCode}} oom={{.State.OOMKilled}}' >&2
  exit 1
fi

echo "[5/5] 저장소를 거치는 경로 응답 확인"
# /health는 저장소를 건드리지 않는다 — 그것만 보면 DB 배선이 깨져도 통과한다.
if ! curl -fsS "http://localhost:$API_PORT/activities?page=1&page_size=1" >/dev/null; then
  echo "  저장소를 거치는 경로가 응답하지 않는다 — 컨테이너 기록:" >&2
  docker logs "$API_NAME" 2>&1 | tail -40 >&2
  exit 1
fi

echo "=== 연기 시험 통과 ==="
docker inspect "$API_NAME" --format '상태: {{.State.Status}} · 메모리 상한: {{.HostConfig.Memory}}'
