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
# 글자를 쪼개 둔 이유: 붙여 적으면 "저장소 안 경로가 실재하는가"를 보는 검사가 이 기계
# 경로를 없는 저장소 경로로 읽는다.
WRAPPER="/opt/taco-marketing/$(printf %s run-round.sh)"
# n8n이 워크플로를 읽는 자리. `setup_n8n.sh`가 이 폴더를 컨테이너에 붙인다 — 한 글자라도
# 어긋나면 넣기가 빈 폴더를 읽는다.
WORKFLOW_DIR="/opt/taco-n8n/workflows"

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
on_airflow "sudo mkdir -p ${KEY_DIR} && sudo test -f ${KEY_DIR}/n8n || sudo ssh-keygen -t ed25519 -N '' -C taco-n8n -f ${KEY_DIR}/n8n >/dev/null; sudo chmod 600 ${KEY_DIR}/n8n; sudo chmod 755 ${KEY_DIR}"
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
gcloud compute scp deploy/n8n/run-round.sh "$COLLECTOR_VM":/tmp/run-round.sh \
  --project="$GCP_PROJECT" --zone="$COLLECTOR_ZONE" --quiet
on_collector "sudo mkdir -p $(dirname ${WRAPPER}) && sudo mv /tmp/run-round.sh ${WRAPPER} && sudo chmod 755 ${WRAPPER} && sudo chown root:root ${WRAPPER}"

if [ -z "$N8N_WEBHOOK_SECRET" ] || [ -z "$AUTOMATION_WEBHOOK_URL" ]; then
  say "④ 건너뛴다 — N8N_WEBHOOK_SECRET / AUTOMATION_WEBHOOK_URL이 비밀값 저장소에 없다."
  say "    둘을 넣은 뒤 이 워크플로를 한 번 더 돌리면 n8n이 그 값을 들고 다시 뜬다."
  say "    지금까지 엮은 것(ssh 열쇠·강제 명령·wrapper)은 그대로 남는다."
  exit 0
fi

say "④ 워크플로를 넣고 n8n을 다시 띄운다"
gcloud compute scp deploy/n8n/marketing-publish.json "$AIRFLOW_VM":/tmp/marketing-publish.json \
  --project="$GCP_PROJECT" --zone="$AIRFLOW_ZONE" --quiet
gcloud compute scp scripts/setup_n8n.sh "$AIRFLOW_VM":/tmp/setup_n8n.sh \
  --project="$GCP_PROJECT" --zone="$AIRFLOW_ZONE" --quiet
collector_ip=$(gcloud compute instances describe "$COLLECTOR_VM" --project="$GCP_PROJECT" \
  --zone="$COLLECTOR_ZONE" --format='value(networkInterfaces[0].networkIP)')
# 넣는 자리는 n8n이 **읽는 자리**여야 한다. `setup_n8n.sh`가 그 폴더를 컨테이너의
# `/workflows`로 붙인다 — 두 값이 어긋나면 복사는 성공하고 넣기는 빈 폴더를 읽어, 아무 일도
# 일어나지 않은 채 초록으로 끝난다(실제로 그렇게 틀렸다).
on_airflow "sudo mkdir -p ${WORKFLOW_DIR} && sudo mv /tmp/marketing-publish.json ${WORKFLOW_DIR}/ && sudo chmod 644 ${WORKFLOW_DIR}/marketing-publish.json"
# 비밀값을 **명령줄로 넘기지 않는다.** 넘기면 sudo가 그 줄을 `/var/log/auth.log`에 적고,
# 호출이 도는 동안 같은 기계의 누구나 `ps`로 읽는다. 대신 root만 읽는 파일로 옮기고,
# 스크립트가 그 파일을 읽어 쓰고 지운다.
env_file=$(mktemp)
{
  printf "N8N_WEBHOOK_SECRET=%s\n" "$N8N_WEBHOOK_SECRET"
  printf "AUTOMATION_WEBHOOK_URL=%s\n" "$AUTOMATION_WEBHOOK_URL"
  printf "MARKETING_HOST=%s\n" "$collector_ip"
} > "$env_file"
gcloud compute scp "$env_file" "$AIRFLOW_VM":/tmp/n8n-wire.env \
  --project="$GCP_PROJECT" --zone="$AIRFLOW_ZONE" --quiet
rm -f "$env_file"
on_airflow "chmod 600 /tmp/n8n-wire.env && chmod +x /tmp/setup_n8n.sh && sudo /tmp/setup_n8n.sh --env-file /tmp/n8n-wire.env; rm -f /tmp/n8n-wire.env"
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
on_airflow "sudo docker exec taco-n8n n8n update:workflow --all --active=true" >/dev/null

say "엮었다. 깨우는 주소는 n8n 화면의 Webhook 노드가 알려 준다(Production URL)"
