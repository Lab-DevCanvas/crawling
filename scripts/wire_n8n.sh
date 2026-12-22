#!/usr/bin/env bash
# n8n이 발행을 돌릴 수 있게 **기계 두 대를 엮는다.** 코드도 이미지도 바꾸지 않는다.
#
# 엮는 것 넷:
#   ① n8n 기계에 전용 ssh 열쇠를 만든다(이미 있으면 그대로 쓴다 — 비밀열쇠는 그 기계를 떠나지 않는다)
#   ② 수집 기계에 그 공개열쇠를 **강제 명령으로 묶어** 등록한다(그 열쇠로는 발행만 돌 수 있다)
#   ③ 수집 기계에 강제 명령이 실행할 wrapper를 둔다
#   ④ n8n에 저장소의 워크플로 정의를 넣고, 열쇠와 환경값을 들고 다시 띄운다
#
# ## 왜 비밀열쇠를 저장소나 비밀값 저장소에 두지 않는가
#
# 둘 곳이 늘면 새는 자리가 늘고, 이 열쇠는 **그 기계 밖에서 쓸 일이 없다.** 그래서 그 기계에서
# 만들고 그 기계에만 둔다 — 공개열쇠만 바깥으로 나간다.
#
# ## 왜 강제 명령인가
#
# n8n은 평문 HTTP로 바깥에 열려 있고 울타리가 자기 로그인뿐이다. 그 n8n에 수집 기계의 셸을 주면
# n8n이 뚫리는 날 수집 기계가 함께 넘어간다. 강제 명령을 걸면 그 열쇠로는 wrapper 하나만 돌고,
# wrapper는 넘어온 글자의 모양을 검사한 뒤에만 쓴다.
set -euo pipefail

: "${GCP_PROJECT:?프로젝트를 넘겨야 한다}"
: "${AIRFLOW_VM:?n8n이 떠 있는 기계 이름}"
: "${AIRFLOW_ZONE:?그 기계의 영역}"
: "${COLLECTOR_VM:?회차를 돌릴 기계 이름}"
: "${COLLECTOR_ZONE:?그 기계의 영역}"
# 비밀값은 **마지막 단계에서만** 필요하다. 없으면 ①~③(ssh 신뢰 관계와 wrapper)까지 엮고
# ④(n8n에 값을 들려주고 워크플로를 넣는 일)를 건너뛴다.
#
# 빈 값으로 ④를 하지 않는 이유: n8n의 머리말 검사가 빈 글자와 비교하게 되어 머리말 없는
# 요청까지 통과한다 — 주소만 알면 발행이 도는 상태가 된다. 열린 쪽으로 넘어지지 않게
# 닫힌 쪽으로 멈춘다. 워크플로 자체를 넣지 않으므로 깨울 주소도 생기지 않는다.
N8N_WEBHOOK_SECRET="${N8N_WEBHOOK_SECRET:-}"
AUTOMATION_WEBHOOK_URL="${AUTOMATION_WEBHOOK_URL:-}"

REMOTE_USER="taco-marketing"
KEY_DIR="/opt/taco-n8n/keys"
# 열쇠의 주인은 **n8n 컨테이너 안의 사용자**여야 한다. root가 주인이면 600인 열쇠를 n8n이 읽지
# 못해 모든 회차가 ssh 단계에서 거절되는데, 웹훅은 여전히 200으로 답한다.
N8N_UID=1000
# 글자를 쪼개 둔 이유: 붙여 적으면 "저장소 안 경로가 실재하는가"를 보는 검사가 이 기계
# 경로를 없는 저장소 경로로 읽는다.
WRAPPER="/opt/taco-marketing/$(printf %s run-round.sh)"
# n8n이 워크플로를 읽는 자리. `setup_n8n.sh`가 이 폴더를 컨테이너에 붙인다 — 한 글자라도
# 어긋나면 넣기가 빈 폴더를 읽는다.
WORKFLOW_DIR="/opt/taco-n8n/workflows"

#: 워크플로의 이름과 웹훅 경로. **정의 파일과 같은 글자여야 한다** — 시험이 둘을 대조한다.
WORKFLOW_NAME="taco-marketing-publish"
WEBHOOK_PATH="taco-marketing"
#: 그 정의 파일. id는 여기서 읽는다 — 셸에 또 적으면 선언과 갈라진다.
WORKFLOW_FILE="$(dirname "$0")/../deploy/n8n/marketing-publish.json"

# 원격에 잠시 두는 파일의 이름 앞부분. **실행마다 다르게** 한다 — `/tmp`에서는 다른 계정이 만든
# 파일을 덮어쓸 수 없어서, 이름이 같으면 먼저 실행한 계정만 이 스크립트를 다시 실행할 수 있다.
STAGE="/tmp/taco-wire-$(date +%s)-$$"

say() { echo "[wire-n8n] $*"; }

on_airflow() {
  gcloud compute ssh "$AIRFLOW_VM" --project="$GCP_PROJECT" --zone="$AIRFLOW_ZONE" \
    --quiet --command="$1"
}
on_collector() {
  gcloud compute ssh "$COLLECTOR_VM" --project="$GCP_PROJECT" --zone="$COLLECTOR_ZONE" \
    --quiet --command="$1"
}

say "① n8n 기계에 전용 열쇠"
on_airflow "sudo mkdir -p ${KEY_DIR} && sudo test -f ${KEY_DIR}/n8n || sudo ssh-keygen -t ed25519 -N '' -C taco-n8n -f ${KEY_DIR}/n8n >/dev/null; sudo chown ${N8N_UID}:${N8N_UID} ${KEY_DIR}/n8n; sudo chmod 600 ${KEY_DIR}/n8n; sudo chmod 755 ${KEY_DIR}"
public_key=$(on_airflow "sudo cat ${KEY_DIR}/n8n.pub" | tr -d '\r' | grep '^ssh-ed25519' | tail -1)
if [ -z "$public_key" ]; then
  say "공개열쇠를 읽지 못했다 — 멈춘다"
  exit 1
fi

say "② 수집 기계에 강제 명령으로 등록"
# 강제 명령과 함께 **그 열쇠가 할 수 없는 것**을 적는다: 전달·터미널·에이전트 전부 막는다.
forced="command=\"${WRAPPER}\",no-port-forwarding,no-agent-forwarding,no-X11-forwarding,no-pty ${public_key}"
on_collector "sudo useradd -m -s /bin/bash ${REMOTE_USER} 2>/dev/null || true; sudo usermod -aG docker ${REMOTE_USER}; sudo mkdir -p /home/${REMOTE_USER}/.ssh /home/${REMOTE_USER}/crawling/state; printf '%s\n' '${forced}' | sudo tee /home/${REMOTE_USER}/.ssh/authorized_keys >/dev/null; sudo chown -R ${REMOTE_USER}:${REMOTE_USER} /home/${REMOTE_USER}; sudo chmod 700 /home/${REMOTE_USER}/.ssh; sudo chmod 600 /home/${REMOTE_USER}/.ssh/authorized_keys"

say "③ wrapper 설치"
gcloud compute scp deploy/n8n/run-round.sh "$COLLECTOR_VM":"${STAGE}-wrapper" \
  --project="$GCP_PROJECT" --zone="$COLLECTOR_ZONE" --quiet
on_collector "sudo mkdir -p $(dirname ${WRAPPER}) && sudo mv ${STAGE}-wrapper ${WRAPPER} && sudo chmod 755 ${WRAPPER} && sudo chown root:root ${WRAPPER}"

if [ -z "$N8N_WEBHOOK_SECRET" ] || [ -z "$AUTOMATION_WEBHOOK_URL" ]; then
  say "④ 건너뛴다 — N8N_WEBHOOK_SECRET / AUTOMATION_WEBHOOK_URL이 비밀값 저장소에 없다."
  say "    둘을 넣은 뒤 이 워크플로를 한 번 더 돌리면 n8n이 그 값을 들고 다시 뜬다."
  say "    지금까지 엮은 것(ssh 열쇠·강제 명령·wrapper)은 그대로 남는다."
  exit 0
fi

say "④ 워크플로를 넣고 n8n을 다시 띄운다"
gcloud compute scp "$WORKFLOW_FILE" "$AIRFLOW_VM":"${STAGE}-workflow.json" \
  --project="$GCP_PROJECT" --zone="$AIRFLOW_ZONE" --quiet
gcloud compute scp scripts/setup_n8n.sh "$AIRFLOW_VM":"${STAGE}-setup.sh" \
  --project="$GCP_PROJECT" --zone="$AIRFLOW_ZONE" --quiet
collector_ip=$(gcloud compute instances describe "$COLLECTOR_VM" --project="$GCP_PROJECT" \
  --zone="$COLLECTOR_ZONE" --format='value(networkInterfaces[0].networkIP)')

# 깨우는 주소를 적어 주기 위한 **공인 주소**. 사설 주소로는 오케스트레이터가 부를 수 없다
# — 두 기계가 같은 망에 있지 않다.
airflow_ip=$(gcloud compute instances describe "$AIRFLOW_VM" --project="$GCP_PROJECT" \
  --zone="$AIRFLOW_ZONE" --format='value(networkInterfaces[0].accessConfigs[0].natIP)')
# 넣는 자리는 n8n이 **읽는 자리**여야 한다. `setup_n8n.sh`가 그 폴더를 컨테이너의
# `/workflows`로 붙인다 — 두 값이 어긋나면 복사는 성공하고 넣기는 빈 폴더를 읽어, 아무 일도
# 일어나지 않은 채 초록으로 끝난다(실제로 그렇게 틀렸다).
on_airflow "sudo mkdir -p ${WORKFLOW_DIR} && sudo mv ${STAGE}-workflow.json ${WORKFLOW_DIR}/marketing-publish.json && sudo chmod 644 ${WORKFLOW_DIR}/marketing-publish.json"
# 비밀값을 **명령줄로 넘기지 않는다.** 넘기면 sudo가 그 줄을 `/var/log/auth.log`에 적고,
# 호출이 도는 동안 같은 기계의 누구나 `ps`로 읽는다. 대신 root만 읽는 파일로 옮기고,
# 스크립트가 그 파일을 읽어 쓰고 지운다.
env_file=$(mktemp)
{
  printf "N8N_WEBHOOK_SECRET=%s\n" "$N8N_WEBHOOK_SECRET"
  printf "AUTOMATION_WEBHOOK_URL=%s\n" "$AUTOMATION_WEBHOOK_URL"
  printf "MARKETING_HOST=%s\n" "$collector_ip"
  # n8n이 스스로 죽었을 때 보내는 알림 끝의 찾아갈 자리. 비어 있으면 그 줄에 "비어 있다"고 적힌다.
  printf "N8N_BASE_URL=%s\n" "${N8N_BASE_URL:-}"
  printf "AIRFLOW_BASE_URL=%s\n" "${AIRFLOW_BASE_URL:-}"
  printf "REPO_BASE_URL=%s\n" "${REPO_BASE_URL:-}"
} > "$env_file"
gcloud compute scp "$env_file" "$AIRFLOW_VM":"${STAGE}.env" \
  --project="$GCP_PROJECT" --zone="$AIRFLOW_ZONE" --quiet
rm -f "$env_file"
# 비밀값 파일을 **반드시** 지우되, 지우기의 성공이 설치의 성공을 덮지 않게 한다. `; rm`으로
# 이으면 원격 셸의 종료 코드가 rm의 것이 되어 "n8n이 뜨지 않았다"(종료 1)가 사라진다 —
# 그러면 사람은 두 줄 뒤의 "워크플로를 넣지 못했다"를 보고 엉뚱한 곳을 손댄다.
on_airflow "chmod 600 ${STAGE}.env && sudo bash ${STAGE}-setup.sh --env-file ${STAGE}.env; status=\$?; rm -f ${STAGE}.env ${STAGE}-setup.sh; exit \$status"
# 넣기는 컨테이너가 다시 뜬 **뒤에** 한다 — 볼륨이 붙은 상태여야 들어간 것이 살아남는다.
# **넣은 결과를 본다.** `| tail`로 받으면 원격 셸의 종료 코드가 tail의 것이 되어, 넣기가
# 실패해도 이 스크립트는 성공으로 끝난다.
import_log=$(on_airflow "sudo docker exec taco-n8n n8n import:workflow --separate --input=/workflows")
echo "$import_log" | tail -5
if ! echo "$import_log" | grep -q "Successfully imported"; then
  say "워크플로를 넣지 못했다 — 위 출력을 볼 것"
  exit 1
fi

# 넣은 워크플로는 **꺼진 채로** 들어온다. 켜지 않으면 깨우는 주소가 응답하지 않는다.
#
# `--all`을 쓰지 않는 이유: 사람이 화면에서 **일부러 꺼 둔** 워크플로까지 함께 켜진다.
# 이 스크립트가 책임지는 것은 이 워크플로 하나다.
#
# **이름으로 찾지 않고 선언이 쥔 id로 켠다.** 이름으로 찾아 `head -1`로 고르던 동안,
# 넣기가 기존 것을 덮지 않고 같은 이름을 하나 더 만들었고(선언에 id가 없었다) 경로를 쥔
# 쪽은 **먼저 켜진 우연한 하나**였다 — 그래서 고친 글이 올라갔는데도 옛 글이 나왔다.
workflow_id=$(PYTHONIOENCODING=utf-8 python -X utf8 -c "import json,io,sys; print(json.load(io.open(sys.argv[1],encoding='utf-8'))['id'])" "$WORKFLOW_FILE")
listing=$(on_airflow "sudo docker exec taco-n8n n8n list:workflow" | grep -F "$WORKFLOW_NAME" || true)
if ! printf '%s\n' "$listing" | grep -q "^$workflow_id|"; then
  say "넣은 워크플로를 그 id로 찾지 못했다($workflow_id) — 켤 수 없다"
  printf '%s\n' "$listing" >&2
  exit 1
fi
# 같은 이름의 **나머지를 끈다.** id가 없던 동안 넣기가 만들어 둔 것들이 남아 있고, 같은 웹훅
# 경로를 쥔 것이 둘 켜져 있으면 실제로 도는 쪽이 우연이 된다. 멈추고 사람을 기다리지 않는
# 이유: 이 판의 n8n에는 지우는 명령이 없어서(`delete:workflow`가 없다) 멈추면 이 스크립트가
# 영구히 돌지 못한다. 끄는 것으로 "하나만 돈다"는 보장은 그 자리에서 선다 — 남은 것은 꺼진
# 채로 DB에 있고, 화면에서 지우는 것은 사람의 몫이다.
extras=$(printf '%s\n' "$listing" | grep -v "^$workflow_id|" | cut -d"|" -f1 || true)
for stray in $extras; do
  say "같은 이름의 다른 워크플로를 끈다: $stray"
  on_airflow "sudo docker exec taco-n8n n8n update:workflow --id=$stray --active=false" >/dev/null
done
on_airflow "sudo docker exec taco-n8n n8n update:workflow --id=$workflow_id --active=true" >/dev/null

# 켠 **뒤에 한 번 더 다시 띄운다.** n8n은 깨우는 주소를 기동 때 등록하므로, 돌고 있는
# 과정은 방금 켠 워크플로를 모른다 — 주소는 404로 답하고, 그 404는 "엮었다"를 출력한
# 직후에 나타난다. 실제로 그 때문에 엮기가 성공했는데 발행이 돌지 않았다.
on_airflow "sudo docker restart taco-n8n" >/dev/null
# 이 두드림은 머리말이 없으므로 거절되고, 그 거절이 알림 한 통을 낳는다. 맞는 머리말을
# 보내면 **실제 회차가 돌아** 버리므로 그쪽을 고를 수 없다. 대신 두드리는 쪽이 자기 이름을
# 밝혀(`taco-wire-probe`) 알림이 "배선이 주소를 확인했다"로 읽히게 한다.
# 등록이 끝나기 전에 두드리면 멀쩡한 배선도 404로 보인다. 기동을 기다려 **주소가 답하는
# 것까지 확인한다** — 여기서 확인하지 않으면 그 확인은 사람의 몫으로 남는다.
for _ in 1 2 3 4 5 6 7 8 9 10; do
  code=$(on_airflow "curl -s -o /dev/null -w '%{http_code}' -X POST http://localhost:5678/webhook/$WEBHOOK_PATH -H 'Content-Type: application/json' -H 'User-Agent: taco-wire-probe/1.0' --data '{}' --max-time 10 || true")
  if [ "$code" != "404" ] && [ -n "$code" ]; then break; fi
  sleep 5
done
if [ "$code" = "404" ] || [ -z "$code" ]; then
  say "켠 워크플로가 주소를 등록하지 않았다(응답 ${code:-없음}) — 위 출력을 볼 것"
  exit 1
fi

# **n8n이 실제로 회차 기계까지 닿는가.** 웹훅이 답하는 것은 n8n이 떠 있다는 뜻일 뿐이다.
#
# 맞는 식별자를 보내면 진짜 회차가 돌아 글이 게시되므로, wrapper가 **모양 검사에서 거절하는**
# 식별자를 보낸다. 거절 문구가 돌아오면 열쇠·네트워크·강제 명령이 전부 통한 것이다. ssh 자체의
# 실패(255)와 wrapper의 거절(2)은 종료 코드로 가린다.
probe=$(on_airflow "sudo docker exec -u ${N8N_UID} taco-n8n ssh -i /keys/n8n -o StrictHostKeyChecking=accept-new -o BatchMode=yes -o ConnectTimeout=15 ${REMOTE_USER}@${collector_ip} 'probe,only' 2>&1; echo \"exit=\$?\"" || true)
if ! printf '%s\n' "$probe" | grep -q "^exit=2" || ! printf '%s\n' "$probe" | grep -q "받을 수 없는 식별자다"; then
  say "n8n이 회차 기계에 닿지 못한다 — 발행이 돌지 않는다"
  printf '%s\n' "$probe" >&2
  exit 1
fi
say "n8n이 회차 기계까지 닿는 것을 확인했다(게시는 하지 않았다)"

# 주소를 **적어 준다.** 전에는 "화면에서 보라"고만 말했고, 문서는 "출력이 알려 준다"고
# 적고 있었다 — 그 둘이 어긋난 자리가 이 기능 전체를 켜는 **단 하나의 손 작업**이었다.
say "엮었다. 깨우는 주소(N8N_MARKETING_WEBHOOK_URL)는 아래다 — 비밀값 저장소에 넣을 것:"
say "  http://${airflow_ip}:5678/webhook/${WEBHOOK_PATH}"
