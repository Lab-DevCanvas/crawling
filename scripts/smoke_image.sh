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
#   5. **같은 이미지의 다른 앱**(평가 작업대)도 기동한다. 한 이미지가 앱 둘을 담으므로, 운영 앱만
#      띄워 보면 작업대가 import조차 안 되는 상태로 배포된다 — 그것은 배포 뒤에야 드러난다.
#
#   6. 수집용 로컬 OCR이 한글과 영문을 읽는다.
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
# 평가 작업대 — 이름·포트의 단일 출처는 src/shared/config/containers.py이고, 그것과 배포
# 스크립트가 어긋나지 않는지는 tests/unit/test_deployed_containers.py가 본다.
WORKBENCH_NAME="${SMOKE_WORKBENCH_NAME:-taco-smoke-workbench}"
WORKBENCH_PORT="${SMOKE_WORKBENCH_PORT:-18002}"

# 운영이 쓰는 상한과 같은 값. 여기서 뜨지 못하면 배포해도 뜨지 못한다.
# 이 값의 단일 출처는 scripts/gcp_deploy.sh의 API_MEMORY_LIMIT이고, 어긋나면 확인이 잡는다.
MEMORY_LIMIT="${SMOKE_MEMORY_LIMIT:-300m}"

cleanup() {
  docker rm -f "$API_NAME" "$WORKBENCH_NAME" "$MONGO_NAME" >/dev/null 2>&1 || true
  docker network rm "$NETWORK" >/dev/null 2>&1 || true
}
trap cleanup EXIT
cleanup

echo "[1/6] 이미지 빌드"
docker build --build-arg BUILD_REVISION="$(git rev-parse HEAD)" -t "$IMAGE" .
# 수집 컨테이너의 로컬 OCR과 두 언어 모델을 네트워크 없이 실제로 실행한다.
docker run --rm -i --network none --memory=400m "$IMAGE" python - <<'PYTHON'
from io import BytesIO
from PIL import Image, ImageDraw, ImageFont
from src.infra.local_ocr import TesseractOCR
image = Image.new("RGB", (800, 220), "white")
font = ImageFont.truetype("/usr/share/fonts/truetype/nanum/NanumGothic.ttf", 50)
ImageDraw.Draw(image).text((40, 60), "신입 사원 모집 TEST", font=font, fill="black")
buffer = BytesIO()
image.save(buffer, format="PNG")
text = TesseractOCR().recognize(buffer.getvalue()).replace(" ", "")
assert "모집" in text and "TEST" in text, text
PYTHON


echo "[2/6] 일회용 저장소 기동"
docker network create "$NETWORK" >/dev/null
docker run -d --name "$MONGO_NAME" --network "$NETWORK" --memory=512m mongo:7 >/dev/null
for _ in $(seq 1 30); do
  if docker exec "$MONGO_NAME" mongosh --quiet --eval "db.adminCommand('ping').ok" >/dev/null 2>&1; then
    break
  fi
  sleep 2
done
docker exec "$MONGO_NAME" mongosh --quiet --eval "db.adminCommand('ping').ok" >/dev/null

echo "[3/6] 운영과 같은 메모리 상한($MEMORY_LIMIT)으로 기동"
# 맞바꿈을 열어 두면 상한을 넘겨도 느려지기만 해서 **사고가 보이지 않는다** — 운영과 같게 막는다.
docker run -d --name "$API_NAME" --network "$NETWORK" \
  --memory="$MEMORY_LIMIT" --memory-swap="$MEMORY_LIMIT" \
  -p "$API_PORT:8000" \
  -e MONGODB_URI="mongodb://$MONGO_NAME:27017" \
  -e MONGODB_DB_NAME=smoke \
  -e API_ENV=smoke \
  "$IMAGE" >/dev/null

echo "[4/6] /health 응답 확인"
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

echo "[5/6] 저장소를 거치는 경로 응답 확인"
# /health는 저장소를 건드리지 않는다 — 그것만 보면 DB 배선이 깨져도 통과한다.
if ! curl -fsS "http://localhost:$API_PORT/activities?page=1&page_size=1" >/dev/null; then
  echo "  저장소를 거치는 경로가 응답하지 않는다 — 컨테이너 기록:" >&2
  docker logs "$API_NAME" 2>&1 | tail -40 >&2
  exit 1
fi

echo "[6/6] 같은 이미지로 평가 작업대 기동 확인"
docker run -d --name "$WORKBENCH_NAME" --network "$NETWORK"   --memory="$MEMORY_LIMIT" --memory-swap="$MEMORY_LIMIT"   -p "$WORKBENCH_PORT:8002"   -e MONGODB_URI="mongodb://$MONGO_NAME:27017"   -e MONGODB_DB_NAME=smoke   -e API_ENV=smoke   "$IMAGE" uvicorn src.api.workbench:app --host 0.0.0.0 --port 8002 >/dev/null
for _ in $(seq 1 30); do
  if curl -fsS "http://localhost:$WORKBENCH_PORT/workbench/health" >/dev/null 2>&1; then break; fi
  sleep 2
done
if ! curl -fsS "http://localhost:$WORKBENCH_PORT/workbench/health" >/dev/null; then
  echo "  작업대가 기동하지 못했다 — 컨테이너 기록:" >&2
  docker logs "$WORKBENCH_NAME" 2>&1 | tail -40 >&2
  exit 1
fi
# 저장소를 거치는 경로도 본다 — health는 저장소를 건드리지 않는다.
if ! curl -fsS "http://localhost:$WORKBENCH_PORT/workbench/dashboard/sources" >/dev/null; then
  echo "  작업대의 저장소 경로가 응답하지 않는다 — 컨테이너 기록:" >&2
  docker logs "$WORKBENCH_NAME" 2>&1 | tail -40 >&2
  exit 1
fi

echo "=== 연기 시험 통과 ==="
docker inspect "$API_NAME" --format '상태: {{.State.Status}} · 메모리 상한: {{.HostConfig.Memory}}'
