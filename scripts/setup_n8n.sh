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
# ## 왜 바깥에 여는가 — 그리고 그 대가로 무엇을 해야 하는가
#
# 개발자가 바깥에서 이 화면을 자주 본다. 터널을 거치게 하면 화면을 보는 일마다 손이 하나 더
# 들고, 그 손 때문에 결국 아무도 보지 않게 된다. 그래서 `0.0.0.0`에 묶는다.
#
# 대가: **n8n 자기 로그인이 유일한 울타리**가 된다. 그래서 이 자리에서 반드시 지킬 것이 하나
# 있다 — **소유자 계정을 먼저 만들어 두는 것.** n8n은 소유자가 없는 동안 첫 방문자를 소유자로
# 받아들인다. 포트를 먼저 열고 계정을 나중에 만들면, 그 사이에 들어온 낯선 사람이 주인이 되고
# 거기 저장된 자격증명을 함께 가져간다. 이 스크립트가 계정까지 만들지는 않는다(사람의 비밀번호다)
# — 대신 끝에서 **소유자가 없으면 그 사실을 소리내어 알린다.**
#
# `N8N_SECURE_COOKIE=false`인 이유: n8n은 기본값으로 로그인 쿠키에 `Secure`를 붙여 **HTTPS가
# 아니면 로그인이 되지 않는다.** 이 자리는 아직 인증서가 없는 평문 HTTP라, 끄지 않으면 화면이
# 열려도 들어갈 수 없다. 인증서를 붙이는 날 이 줄을 지우는 것이 **되돌리는 방법**이다.
#
# ## 실행 상한과 기록 정리 — **워크플로가 생기기 전에 심는다**
#
# n8n의 기본 실행 상한은 **무제한**이다. 지금은 워크플로가 하나도 없어 피해가 0이고, 그래서
# 가장 위험하다 — 사람이 화면에서 첫 워크플로를 엮는 순간, 매달린 실행이 끝나지 않고 아래
# 메모리 상한을 향해 가는데 이 기계에는 Airflow가 함께 산다.
#
# `EXECUTIONS_TIMEOUT=1800`(30분): 이 기계의 다른 배치와 같은 자리에 둔다 — 수집 소스 하나의
# 상한이 30분이고, 워크플로가 그보다 무거울 이유가 없다.
# `EXECUTIONS_TIMEOUT_MAX=3600`: 이미지 기본값과 같은 값을 **적어 둔다.** 적지 않으면 판을
# 올릴 때 조용히 바뀐다.
# `EXECUTIONS_DATA_PRUNE=true` + `EXECUTIONS_DATA_MAX_AGE=720`(30일): 이 저장소의 "작업
# 이력 1개월" 정책과 **같은 숫자**를 쓴다. 다른 숫자를 쓰면 정책이 둘이 된다.
#
# **알림은 사람이 엮어야 한다.** 워크플로의 실패는 `FAILURE_WEBHOOK_URL`로 가지 않는다 —
# n8n은 오류 워크플로를 각 워크플로 설정에서 지정해야 한다. 그 절차는 배포 문서가 소유한다.
#
# ## 왜 상한을 거는가
#
# 이 기계에는 Airflow가 함께 산다. 상한이 없으면 워크플로 하나가 호스트 메모리를 먹고
# **수집을 깨우는 쪽까지 멈춘다** — 상한 없이 돌리다 호스트가 멈춘 사고가 이 저장소에 있다.
set -euo pipefail

NAME="taco-n8n"
IMAGE="n8nio/n8n:1.70.1"
HOME_DIR="/opt/taco-n8n"

# `--env-file <경로>`로 값을 받는다. 명령줄로 받지 않는 이유: sudo가 그 줄을 로그에 적고
# 도는 동안 `ps`로 읽힌다. 파일은 읽은 뒤 부르는 쪽이 지운다.
if [ "${1:-}" = "--env-file" ] && [ -n "${2:-}" ]; then
  # shellcheck disable=SC1090 - 경로는 부르는 쪽이 만든 임시 파일이다
  set -a; . "$2"; set +a
  shift 2
fi

if [ "$(id -u)" -ne 0 ]; then
  echo "root 권한이 필요하다 — sudo 로 다시 실행한다" >&2
  exit 2
fi

install -d -m 755 "$HOME_DIR"
# 마운트할 자리를 **먼저** 만든다. 없는 경로를 마운트하면 도커가 빈 폴더를 만들고, 그 뒤에
# 열쇠를 넣어도 컨테이너는 이미 다른 것을 보고 있다.
install -d -m 755 /opt/taco-n8n/keys /opt/taco-n8n/workflows

# 환경값을 **이미 떠 있는 컨테이너에서 이어받는다.**
#
# 왜 필요한가: 이 스크립트는 "여러 번 돌려도 된다"고 적혀 있고 실제로 그렇게 쓰인다(상한을
# 하나 바꾸러 다시 돌리는 일). 그런데 비밀값을 넘기지 않고 다시 돌리면 컨테이너가 **빈
# 머리말 값**을 들고 되살아나고, 워크플로는 볼륨에 살아남아 켜진 채로 남는다. 그러면 주소를
# 아는 누구나 발행을 돌릴 수 있다. 그래서 넘기지 않은 값은 지우는 대신 이어받는다.
#
# (워크플로 쪽에도 같은 사고를 막는 조건이 하나 더 있다 — 머리말 값이 비어 있으면 아예
#  통과시키지 않는다. 두 겹으로 막는 이유는 어느 한쪽만으로는 이 사고가 조용하기 때문이다.)
inherit() {
  docker inspect "$NAME" --format "{{range .Config.Env}}{{println .}}{{end}}" 2>/dev/null |
    sed -n "s/^$1=//p" | head -1
}
N8N_WEBHOOK_SECRET="${N8N_WEBHOOK_SECRET:-$(inherit N8N_WEBHOOK_SECRET)}"
AUTOMATION_WEBHOOK_URL="${AUTOMATION_WEBHOOK_URL:-$(inherit AUTOMATION_WEBHOOK_URL)}"
MARKETING_HOST="${MARKETING_HOST:-$(inherit MARKETING_HOST)}"
# 알림 끝에 붙는 찾아갈 자리 — n8n이 스스로 죽었을 때 보내는 글에도 같은 주소가 붙는다.
N8N_BASE_URL="${N8N_BASE_URL:-$(inherit N8N_BASE_URL)}"
AIRFLOW_BASE_URL="${AIRFLOW_BASE_URL:-$(inherit AIRFLOW_BASE_URL)}"
REPO_BASE_URL="${REPO_BASE_URL:-$(inherit REPO_BASE_URL)}"

docker volume create taco-n8n-data >/dev/null
docker pull "$IMAGE" >/dev/null 2>&1 || true
docker rm -f "$NAME" >/dev/null 2>&1 || true

docker run -d \
  --name "$NAME" \
  --restart unless-stopped \
  -p 0.0.0.0:5678:5678 \
  -v taco-n8n-data:/home/node/.n8n \
  -v /opt/taco-n8n/keys:/keys:ro \
  -v /opt/taco-n8n/workflows:/workflows:ro \
  -e N8N_HOST=0.0.0.0 \
  -e N8N_SECURE_COOKIE=false \
  -e N8N_PORT=5678 \
  -e N8N_PROTOCOL=http \
  -e N8N_DIAGNOSTICS_ENABLED=false \
  -e N8N_RUNNERS_ENABLED=true \
  -e N8N_BLOCK_ENV_ACCESS_IN_NODE=false \
  -e DB_SQLITE_POOL_SIZE=5 \
  -e N8N_GIT_NODE_DISABLE_BARE_REPOS=true \
  -e EXECUTIONS_TIMEOUT=1800 \
  -e EXECUTIONS_TIMEOUT_MAX=3600 \
  -e EXECUTIONS_DATA_PRUNE=true \
  -e EXECUTIONS_DATA_MAX_AGE=720 \
  -e GENERIC_TIMEZONE=Asia/Seoul \
  -e TZ=Asia/Seoul \
  -e N8N_WEBHOOK_SECRET="${N8N_WEBHOOK_SECRET:-}" \
  -e AUTOMATION_WEBHOOK_URL="${AUTOMATION_WEBHOOK_URL:-}" \
  -e MARKETING_HOST="${MARKETING_HOST:-}" \
  -e N8N_BASE_URL="${N8N_BASE_URL:-}" \
  -e AIRFLOW_BASE_URL="${AIRFLOW_BASE_URL:-}" \
  -e REPO_BASE_URL="${REPO_BASE_URL:-}" \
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

# 소유자가 없으면 **그 사실을 알린다.** 포트가 열린 채 주인이 없는 상태가 이 설치의 유일한
# 되돌릴 수 없는 위험이라, 조용히 넘기지 않는다.
if curl -fsS -m 5 http://127.0.0.1:5678/rest/settings 2>/dev/null   | grep -q '"showSetupOnFirstLoad":true'; then
  echo "[경고] n8n에 소유자 계정이 없다 — 지금 화면을 열어 계정을 선점할 것." >&2
  echo "       주인이 없는 동안에는 첫 방문자가 주인이 된다." >&2
fi

echo "n8n이 떴다 — 이 기계의 5678 포트"
