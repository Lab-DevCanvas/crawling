#!/usr/bin/env bash
# n8n이 **이것만** 돌릴 수 있다 — 수집 기계의 `authorized_keys`가 이 명령을 강제한다.
#
# ## 왜 강제 명령인가
#
# n8n은 평문 HTTP로 바깥에 열려 있고 울타리가 자기 로그인뿐이다. 그 n8n에 이 기계의 셸을 주면,
# n8n이 뚫리는 날 기계가 함께 넘어간다. 강제 명령(`command="..."`)을 걸면 그 열쇠로는 **이
# 스크립트만** 돌 수 있고, 넘겨받은 글자는 아래에서 모양을 검사한 뒤에만 쓰인다.
#
# 넘어오는 글자: `<n8n 실행 식별자> <airflow 회차 식별자> <창(일)>`
# 그 셋은 전부 **알림에서 실행 기록으로 돌아가는 손잡이**이고, 그 밖의 것은 받지 않는다.
set -euo pipefail

IMAGE="${MARKETING_IMAGE:-taco-infocroll-api}"
# 환경파일은 **기계 공용 사본**을 읽는다(`/etc/taco/collector.env`, root:docker 640).
#
# 홈의 사본을 읽지 않는 이유: 그 사본은 **배포하는 사람의 홈**에 있고, 이 열쇠로 들어오는
# 사용자는 그 사람이 아니다. 공용 사본은 docker 그룹이 읽을 수 있고 이 사용자는 그 그룹에
# 속한다 — 즉 회차를 돌릴 권한과 값을 읽을 권한이 **같은 한 가지**로 묶인다.
ENV_FILE="${MARKETING_ENV_FILE:-/etc/taco/collector.env}"
MEMORY="${MARKETING_MEMORY_LIMIT:-500m}"
STATE_DIR="${MARKETING_STATE_DIR:-$HOME/crawling/state}"
# Instagram 카드 그림이 **쌓이는 자리.** 기계의 폴더를 걸지 않으면 그린 그림이 `--rm`과 함께
# 사라지고, Meta가 가져갈 주소가 없어 그 플랫폼만 매일 건너뛴다. API 컨테이너가 같은 폴더를
# 읽기 전용으로 걸어 바깥에 내놓는다(`scripts/gcp_deploy.sh`).
CARDS_DIR="${MARKETING_CARDS_DIR:-/opt/taco/marketing-cards}"

# 허용 글자에 `+`가 들어 있는 이유: Airflow 회차 식별자는
# `scheduled__2026-12-10T03:00:00+00:00` 꼴이다. 빼면 **실제 회차를 전부 거부**하고,
# 그 거부는 발행이 한 번도 돌지 않는 모습으로만 드러난다.

# 넘어온 글자는 **강제 명령의 원래 인자**로 들어온다. 직접 인자로 받지 않는 이유: 강제 명령이
# 걸린 열쇠에서는 사용자가 적은 명령이 이 변수로만 전달된다.
read -r -a given <<<"${SSH_ORIGINAL_COMMAND:-}"
execution="${given[0]:-}"
run_id="${given[1]:-}"
lookback="${given[2]:-3}"

# **모양을 검사한다.** 넘어온 글자는 바깥에서 온 것이고, 검사 없이 명령에 넣으면 그 자리가
# 명령 주입 자리가 된다 — 강제 명령을 걸어 좁힌 것을 그 한 줄로 다시 넓히는 셈이다.
for value in "$execution" "$run_id"; do
  if [[ -n "$value" && ! "$value" =~ ^[A-Za-z0-9_.:+-]{1,80}$ ]]; then
    echo "받을 수 없는 식별자다: ${value:0:40}" >&2
    exit 2
  fi
done
if [[ ! "$lookback" =~ ^[0-9]{1,3}$ ]]; then
  echo "받을 수 없는 창이다: ${lookback:0:10}" >&2
  exit 2
fi

mkdir -p "$STATE_DIR" "$CARDS_DIR"
# 시간 상한을 **여기서** 건다.
#
# n8n의 실행 상한(30분)은 n8n의 기다림만 끊는다 — ssh 쪽을 죽여도 이 기계에서 이미 뜬
# 컨테이너는 계속 돈다. 그러면 n8n은 재시도로 두 번째 회차를 돌리고, 두 회차가 같은 글을
# 함께 올린다. 그리고 한 시간 뒤 끝난 첫 회차가 쪽지를 남겨 침묵 감시까지 조용해진다.
#
# 25분으로 두는 이유: n8n이 포기하는 30분보다 **먼저** 끝나야 이 상한이 의미를 갖는다.
TIME_LIMIT="${MARKETING_TIME_LIMIT_SECONDS:-1500}"

# 출력을 기계의 로그 체계로 보낸다. `--rm`이 컨테이너를 지우면 그 안의 로그도 함께 사라지고,
# 회차가 무엇을 왜 건너뛰었는지는 이 출력에만 있다.
exec timeout --signal=TERM --kill-after=60 "$TIME_LIMIT" docker run --rm \
  --log-driver journald --log-opt tag=taco-marketing \
  --memory="$MEMORY" --memory-swap="$MEMORY" \
  --env-file "$ENV_FILE" \
  -v "$STATE_DIR":/root/crawling/state \
  -v "$CARDS_DIR":/app/marketing-cards \
  "$IMAGE" \
  python scripts/marketing/run_round.py \
  --lookback-days "$lookback" \
  --n8n-execution-id "$execution" \
  --airflow-run-id "$run_id"
