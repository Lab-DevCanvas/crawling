#!/usr/bin/env bash
# 오케스트레이터 기계에 **n8n을 세운다.**
#
# 실행법(저장소를 기계에 전달한 다음):
#   sudo bash scripts/setup_n8n.sh
#
# 여러 번 돌려도 된다 — 이미 있으면 내리고 다시 띄운다. 워크플로는 볼륨에 남아 살아남는다.
#
# ## 왜 compose 가 아니라 docker run 인가
#
# 이 기계의 Docker에는 compose 플러그인이 없다(20.10). 플러그인을 깔아도 되지만, 컨테이너가
# 하나뿐이라 compose 가 해 줄 일이 없다 — 설치할 것을 늘리는 쪽이 손해다.
#
# ## 왜 바깥에 열지 않는가
#
# `127.0.0.1`에만 묶는다. 바깥에 열면 **주소를 아는 누구나 게시를 깨울 수 있고**, 그중에는
# 건당 과금이 붙는 플랫폼이 있다. 오케스트레이터 화면이 인증 없이 열려 있어 겪은 것과 같은
# 부류의 위험이라 되풀이하지 않는다.
#
# 닫아 두어도 되는 이유: 이 자리를 부르는 것은 **같은 기계의 Airflow**다. 그리고 플랫폼
# 토큰을 OAuth가 아니라 비밀값 저장소에서 받기로 해서, 바깥에서 들어오는 콜백을 받을 일이 없다.
#
# 사람이 화면을 볼 때는 접속 터널을 쓴다.
#
# ## 왜 상한을 거는가
#
# 이 기계에는 Airflow가 함께 산다. 상한이 없으면 워크플로 하나가 호스트 메모리를 먹고
# **수집을 깨우는 쪽까지 멈춘다** — 상한 없이 돌리다 호스트가 멈춘 사고가 이 저장소에 있다.
set -euo pipefail

NAME="taco-n8n"
IMAGE="n8nio/n8n:1.70.1"
HOME_DIR="/opt/taco-n8n"

if [ "$(id -u)" -ne 0 ]; then
  echo "root 권한이 필요하다 — sudo 로 다시 실행한다" >&2
  exit 2
fi

install -d -m 755 "$HOME_DIR"

docker volume create taco-n8n-data >/dev/null
docker pull "$IMAGE" >/dev/null 2>&1 || true
docker rm -f "$NAME" >/dev/null 2>&1 || true

docker run -d \
  --name "$NAME" \
  --restart unless-stopped \
  -p 127.0.0.1:5678:5678 \
  -v taco-n8n-data:/home/node/.n8n \
  -e N8N_HOST=127.0.0.1 \
  -e N8N_PORT=5678 \
  -e N8N_PROTOCOL=http \
  -e N8N_DIAGNOSTICS_ENABLED=false \
  -e N8N_RUNNERS_ENABLED=true \
  -e N8N_BLOCK_ENV_ACCESS_IN_NODE=false \
  -e DB_SQLITE_POOL_SIZE=5 \
  -e N8N_GIT_NODE_DISABLE_BARE_REPOS=true \
  -e GENERIC_TIMEZONE=Asia/Seoul \
  -e TZ=Asia/Seoul \
  --memory 1g \
  --cpus 1.0 \
  "$IMAGE" >/dev/null

# 떴는지 **확인하고 끝낸다.** 확인하지 않으면 "설치했다"는 말만 남고 실제로는 죽어 있을 수 있다.
ready=false
for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18; do
  if curl -fsS -m 5 http://127.0.0.1:5678/healthz >/dev/null 2>&1; then
    ready=true
    break
  fi
  sleep 5
done

if [ "$ready" != true ]; then
  echo "n8n이 뜨지 않았다 — docker logs $NAME 을 본다" >&2
  exit 1
fi

echo "n8n이 떴다 — http://127.0.0.1:5678 (이 기계 안에서만 닿는다)"
