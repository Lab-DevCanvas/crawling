#!/usr/bin/env bash
# scripts/gcp_deploy_airflow.sh — Airflow 전용 GCP 인스턴스를 만들고 오케스트레이터를 올린다.
#
# 역할/범위: 기계 구성 결정(docs/orchestration-options.md 9.5 "안 D")을 그대로 자동화한다 —
# **전용 인스턴스 하나**를 만들고, 거기에 `dags/`·`scripts/`·`pipelines/`를 올리고, 오케스트레이터
# 컨테이너를 띄운다. 기존 두 기계(조회·수집, 색인)는 **건드리지 않는다.**
#
# 이 스크립트가 하지 않는 것:
#   - 기존 기계의 설정 변경. 수집 cron도 상시 색인 워커도 그대로 둔다.
#   - DAG 켜기. 모든 DAG는 멈춘 상태로 등록되고, 켜는 일은 사람이 화면이나 명령으로 한다
#     (왜 코드가 아닌지는 docs/airflow-operations.md "전환"이 소유한다).
#
# 전제조건(사람이 먼저):
#   1. `gcloud auth login` + `gcloud config set project <PROJECT_ID>`
#   2. 이 기계가 두 기계에 명령을 보낼 수 있어야 한다 — 그 권한 부여는 아래 [6/7]이 안내만 한다.
#      자동으로 주지 않는 이유: 권한을 코드가 조용히 넓히면 누가 언제 넓혔는지 남지 않는다.
#
# 사용법:
#   ./scripts/gcp_deploy_airflow.sh <PROJECT_ID>
#
# 환경으로 조정: ZONE, AIRFLOW_VM_NAME, AIRFLOW_MACHINE_TYPE, AIRFLOW_UI_PORT,
#               AIRFLOW_MEMORY_LIMIT, AIRFLOW_IMAGE

set -euo pipefail

# 이 스크립트와 함께 배포되는 파일들(기계 기동 스크립트, 준비 확인)을 **이 파일 기준으로**
# 찾는다 — 호출한 사람의 작업 디렉터리에 의존하면 다른 곳에서 부를 때 조용히 못 찾는다.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/gcp_vm_ready.sh
source "$SCRIPT_DIR/gcp_vm_ready.sh"

PROJECT_ID="${1:?사용법: ./scripts/gcp_deploy_airflow.sh <PROJECT_ID>}"
ZONE="${ZONE:-us-central1-a}"
VM_NAME="${AIRFLOW_VM_NAME:-taco-airflow-vm}"

# **왜 e2-small인가**: 오케스트레이터는 스케줄과 관측만 하고 실제 일은 다른 기계의 컨테이너가
# 한다. 그래도 e2-micro(1GB)로는 모자란다 — 조사에서 확인한 권고 하한이 그보다 위다. 작업을
# 이 기계에서 돌리지 않으므로 그 이상은 필요하지 않다.
MACHINE_TYPE="${AIRFLOW_MACHINE_TYPE:-e2-small}"

FIREWALL_RULE_NAME="taco-allow-airflow-ui"
NETWORK_TAG="taco-airflow"
UI_PORT="${AIRFLOW_UI_PORT:-8080}"
CONTAINER_NAME="taco-airflow"

# 컨테이너 메모리 상한. 상한이 없으면 오케스트레이터가 기계 전체 메모리를 먹을 수 있고, 이
# 저장소에는 그렇게 기계가 통째로 응답 불능이 된 기록이 있다(cron/README.md).
MEMORY_LIMIT="${AIRFLOW_MEMORY_LIMIT:-1200m}"

# 기반 이미지. 버전을 정확히 고정하는 이유는 requirements-airflow.txt에 적혀 있다 — 범위로
# 열어 두면 로컬과 원격이 다른 것을 설치해 한쪽에서만 재현되는 실패가 생긴다.
AIRFLOW_BASE_IMAGE="${AIRFLOW_IMAGE:-apache/airflow:3.3.2}"

# 실제로 띄우는 이미지는 그 기반 위에 requirements-airflow.txt를 설치한 것이다. 기반 이미지를
# 그대로 띄우면 **고정해 둔 제공자 판본이 배포에 닿지 않는다**(deploy/airflow/Dockerfile).
AIRFLOW_IMAGE_TAG="taco-airflow-image"

# 고정 파일이 요구하는 SSH 제공자 판본. 이미지에 들어간 것이 이 값과 다르면 배포를 멈춘다 —
# 그 어긋남은 아무 오류도 내지 않고, 그때 돌아가는 것은 취약점이 남은 판본이 된다.
EXPECTED_SSH_PROVIDER="$(sed -n 's/^apache-airflow-providers-ssh==//p' \
  "$SCRIPT_DIR/../requirements-airflow.txt")"
: "${EXPECTED_SSH_PROVIDER:?requirements-airflow.txt에서 SSH 제공자 고정 판본을 읽지 못했다}"

REMOTE_DIR="/opt/taco-airflow"
REVISION="$(git rev-parse HEAD)"

echo "[1/7] gcloud 프로젝트 설정 확인"
gcloud config set project "$PROJECT_ID"

echo "[2/7] Compute Engine API 활성화"
gcloud services enable compute.googleapis.com

echo "[3/7] 방화벽 규칙 생성 (화면 포트, 없으면 생성)"
# 화면을 공개로 두는 것은 **수용한 위험**이다 — 내부용이고 실사용자가 없다는 판단이며, 조이려면
# `--source-ranges`를 지정 주소로 좁힌다(한 줄이고 언제든 가능하다).
# 근거와 그때 무엇을 감수하는지는 docs/airflow-orchestration-plan.md 11절이 소유한다.
if ! gcloud compute firewall-rules describe "$FIREWALL_RULE_NAME" >/dev/null 2>&1; then
  gcloud compute firewall-rules create "$FIREWALL_RULE_NAME" \
    --allow="tcp:$UI_PORT" --direction=INGRESS --target-tags="$NETWORK_TAG"
else
  echo "  이미 존재 — 건너뜀"
fi

echo "[4/7] Airflow 전용 VM 생성 (없으면 생성, Docker는 startup-script로 자동 설치)"
if ! gcloud compute instances describe "$VM_NAME" --zone="$ZONE" >/dev/null 2>&1; then
  gcloud compute instances create "$VM_NAME" \
    --zone="$ZONE" \
    --machine-type="$MACHINE_TYPE" \
    --image-family=debian-12 --image-project=debian-cloud \
    --tags="$NETWORK_TAG" \
    --scopes=https://www.googleapis.com/auth/cloud-platform \
    --metadata-from-file=startup-script="$SCRIPT_DIR/../deploy/vm-startup/install-docker.sh"
  echo "  기계가 명령을 받고 Docker가 들어올 때까지 기다린다"
  wait_for_docker "$VM_NAME" "$ZONE"
else
  echo "  이미 존재 — 건너뜀"
fi

echo "[5/7] 오케스트레이터가 읽는 것만 전송 (dags/ · scripts/ · pipelines/ · 의존성 고정)"
# **전체 저장소를 보내지 않는다.** 오케스트레이터 환경에는 이 저장소의 의존성이 없고
# (requirements-airflow.txt 참고) DAG는 `src.*`를 불러오지 않는다. 보내지 않는 것이 그 제약을
# 기계 수준에서 한 번 더 지킨다 — 보내 두면 누군가 그것을 불러오는 코드를 쓸 수 있다.
TARBALL="$(mktemp /tmp/taco-airflow-release.XXXXXX.tar.gz)"
trap 'rm -f "$TARBALL"' EXIT
git archive --format=tar.gz --output="$TARBALL" "$REVISION" \
  dags scripts pipelines requirements-airflow.txt deploy/airflow

gcloud compute scp --quiet "$TARBALL" "$VM_NAME:/tmp/taco-airflow-$REVISION.tar.gz" --zone="$ZONE"

echo "[5-1/7] 오케스트레이터 환경값 전달 (값은 출력하지 않는다)"
# 이름은 `dags/_config.py`에서 뽑고 값은 **지금 환경**에서 읽는다. 값의 단일 출처는 비밀값
# 저장소이므로, 이 스크립트를 부르기 전에 그 값들이 환경에 있어야 한다
# (`scripts/export_infisical_env.py`). 없으면 그 손잡이는 `dags/_config.py`의 기본값으로 돈다.
#
# 손으로 키를 적어 두지 않는 이유: 손잡이를 하나 더하면서 그 목록에 넣는 것을 빠뜨리면 저장소에
# 값을 넣어도 **기계에 도달하지 않는다** — 기능만 조용히 꺼진 채 배포가 성공한다.
#
# 수집 컨테이너가 읽을 환경파일의 **위치**는 이 스크립트가 정하는 경로다. 다만 저장소가 그
# 값을 갖고 있으면 그쪽이 이긴다 — `:=`는 비어 있을 때만 채운다.
#
# 릴리스 폴더 밖에 두는 이유: 안에 두면 **다음 배포에서 함께 사라진다**.
: "${COLLECTOR_ENV_FILE:=$REMOTE_DIR/.env.collector}"
export COLLECTOR_ENV_FILE
ORCHESTRATOR_ENV="$(mktemp /tmp/taco-orchestrator.XXXXXX)"
COLLECTOR_ENV="$(mktemp /tmp/taco-collector.XXXXXX)"
chmod 600 "$ORCHESTRATOR_ENV" "$COLLECTOR_ENV"
trap 'rm -f "$TARBALL" "$ORCHESTRATOR_ENV" "$COLLECTOR_ENV"' EXIT
bash "$SCRIPT_DIR/render_orchestrator_env.sh" >"$ORCHESTRATOR_ENV"
echo "  $(wc -l < "$ORCHESTRATOR_ENV")개 전달"
gcloud compute scp --quiet "$ORCHESTRATOR_ENV" \
  "$VM_NAME:/tmp/taco-orchestrator-$REVISION.env" --zone="$ZONE"

echo "[5-2/7] 수집 컨테이너가 읽을 환경파일 배치"
# 그 컨테이너는 이 저장소의 이미지를 그대로 돌리므로 **API와 같은 키 집합**을 읽는다. 그래서
# 같은 렌더러를 쓴다 — 키 목록의 단일 출처는 `.env.example`이다.
#
# 값이 없으면 **놓지 않는다.** 빈 값으로 채운 파일을 놓으면 수집이 돌긴 하는데 저장소에 닿지
# 못해 매 회차가 실패하고, 그 실패는 "설정이 없다"가 아니라 "연결 실패"로 보인다. 그보다는 이미
# 있는 파일을 그대로 두는 것이 낫다.
if [ -n "${MONGODB_URI:-}" ]; then
  bash "$SCRIPT_DIR/render_deploy_env.sh" "$SCRIPT_DIR/../.env.example" >"$COLLECTOR_ENV"
  echo "  $(wc -l < "$COLLECTOR_ENV")개 전달 (값은 출력하지 않는다)"
  gcloud compute scp --quiet "$COLLECTOR_ENV" \
    "$VM_NAME:/tmp/taco-collector-$REVISION.env" --zone="$ZONE"
else
  echo "  MONGODB_URI가 환경에 없다 — 건너뛴다(이미 있는 파일을 그대로 둔다)"
fi

echo "[6/7] 오케스트레이터 컨테이너 기동"
gcloud compute ssh --quiet "$VM_NAME" --zone="$ZONE" --command="sudo bash <<'AIRFLOW_DEPLOY'
  set -eu
  sudo mkdir -p '$REMOTE_DIR/releases/$REVISION'
  sudo tar -xzf '/tmp/taco-airflow-$REVISION.tar.gz' -C '$REMOTE_DIR/releases/$REVISION'
  rm -f '/tmp/taco-airflow-$REVISION.tar.gz'
  cd '$REMOTE_DIR'
  sudo ln -sfn 'releases/$REVISION' current

  # 오케스트레이터가 쓰는 상태(메타데이터·로그)를 릴리스 밖에 둔다 — 릴리스 폴더에 두면
  # 다음 배포에서 **DAG의 멈춤 상태와 이력이 함께 사라진다.**
  sudo mkdir -p '$REMOTE_DIR/state'
  # 그 폴더의 주인을 컨테이너 안의 사용자로 바꾼다. 이 이미지는 root가 아닌 UID 50000으로
  # 돌기 때문에, root가 만든 폴더를 그대로 붙이면 **설정 파일조차 만들지 못해 즉시 죽는다**
  # — 그리고 재시작 정책이 그것을 되살리므로 겉보기로는 돌고 있는 컨테이너가 끝없이 재시작한다.
  #
  # 이 안에서 역따옴표를 쓰지 않는 이유: 아래 원격 명령 전체가 **큰따옴표 안**이라, 역따옴표를
  # 적으면 그것이 이 기계에서 명령으로 실행된다(실제로 그렇게 깨졌다).
  sudo chown -R 50000:0 '$REMOTE_DIR/state'

  # 환경값을 릴리스 밖에 둔다 — 릴리스 폴더에 두면 다음 배포에서 함께 사라진다. 권한을 먼저
  # 좁힌 뒤 옮긴다.
  sudo touch '$REMOTE_DIR/orchestrator.env'
  sudo chmod 600 '$REMOTE_DIR/orchestrator.env'
  sudo mv '/tmp/taco-orchestrator-$REVISION.env' '$REMOTE_DIR/orchestrator.env'
  sudo chmod 600 '$REMOTE_DIR/orchestrator.env'

  # 수집 컨테이너용 환경파일. 보내지 않은 회차에서는 이미 있는 것을 그대로 둔다.
  if [ -f '/tmp/taco-collector-$REVISION.env' ]; then
    sudo touch '$COLLECTOR_ENV_FILE'
    sudo chmod 600 '$COLLECTOR_ENV_FILE'
    sudo mv '/tmp/taco-collector-$REVISION.env' '$COLLECTOR_ENV_FILE'
    sudo chmod 600 '$COLLECTOR_ENV_FILE'
  fi

  sudo docker build \
    --build-arg AIRFLOW_IMAGE='$AIRFLOW_BASE_IMAGE' \
    -f '$REMOTE_DIR/current/deploy/airflow/Dockerfile' \
    -t '$AIRFLOW_IMAGE_TAG' '$REMOTE_DIR/current'

  # 고정값이 **실제로 들어갔는지** 확인한다. 아래 변수 이름 앞에 역슬래시를 붙이는 이유: 이
  # 원격 명령 전체가 보내는 쪽의 큰따옴표 안이라, 붙이지 않으면 보내는 기계에서 먼저 비워진다.
  installed=\$(sudo docker run --rm --entrypoint pip '$AIRFLOW_IMAGE_TAG' \
    show apache-airflow-providers-ssh | sed -n 's/^Version: //p')
  if [ \"\$installed\" != '$EXPECTED_SSH_PROVIDER' ]; then
    echo \"SSH 제공자 판본이 고정값과 다르다: \$installed (기대: $EXPECTED_SSH_PROVIDER)\" >&2
    exit 1
  fi
  echo \"  SSH 제공자 \$installed 확인\"

  sudo docker rm -f '$CONTAINER_NAME' >/dev/null 2>&1 || true
  sudo docker run -d --name '$CONTAINER_NAME' \
    --restart unless-stopped \
    --memory='$MEMORY_LIMIT' --memory-swap='$MEMORY_LIMIT' \
    -p '$UI_PORT:8080' \
    -v '$REMOTE_DIR/current:/repo:ro' \
    -v '$REMOTE_DIR/state:/opt/airflow' \
    --env-file '$REMOTE_DIR/orchestrator.env' \
    -e AIRFLOW__CORE__DAGS_FOLDER=/repo/dags \
    -e AIRFLOW__CORE__LOAD_EXAMPLES=False \
    -e PYTHONPATH=/repo \
    '$AIRFLOW_IMAGE_TAG' \
    bash -lc 'airflow db migrate && airflow standalone'

  # 지난 판이 남긴 떠도는 이미지를 치운다. 이 기계의 디스크는 10GB이고 이미지 하나가 3GB를
  # 넘으므로 몇 번만 배포해도 디스크가 찬다 — 그러면 다음 배포가 빌드 중에 실패한다.
  # **컨테이너가 뜬 뒤에** 치우는 이유: 전에 치우면 기동이 실패했을 때 되돌릴 판이 사라진다.
  sudo docker image prune -f >/dev/null 2>&1 || true

  printf '%s\n' '$REVISION' | sudo tee '$REMOTE_DIR/deployed-revision' >/dev/null
  sudo docker inspect '$CONTAINER_NAME' --format '{{.Name}} {{.State.Status}}'
AIRFLOW_DEPLOY
"

echo "[7/7] 남은 일 — 사람이 해야 하는 것"
EXTERNAL_IP=$(gcloud compute instances describe "$VM_NAME" --zone="$ZONE" \
  --format='get(networkInterfaces[0].accessConfigs[0].natIP)')
SERVICE_ACCOUNT=$(gcloud compute instances describe "$VM_NAME" --zone="$ZONE" \
  --format='get(serviceAccounts[0].email)')

cat <<NEXT
  화면: http://$EXTERNAL_IP:$UI_PORT
  이 기계의 신원: $SERVICE_ACCOUNT

  1) **이 기계가 두 기계에 명령을 보낼 권한**을 준다. 자동으로 주지 않는 이유: 권한을 코드가
     조용히 넓히면 누가 언제 넓혔는지 남지 않는다.
       gcloud projects add-iam-policy-binding $PROJECT_ID \\
         --member="serviceAccount:$SERVICE_ACCOUNT" --role="roles/compute.osLogin"
       gcloud projects add-iam-policy-binding $PROJECT_ID \\
         --member="serviceAccount:$SERVICE_ACCOUNT" --role="roles/compute.viewer"

  2) 수집 컨테이너가 읽을 환경파일을 이 기계에 둔다(권한 600):
       $REMOTE_DIR/current/.env.collector
     전송하지 않는 이유: 비밀값은 저장소를 거치지 않는다(docs/secrets-and-config.md).

  3) **DAG는 멈춘 상태다.** 켜는 일은 사람이 한다 — 코드의 값을 내려도 이미 등록된 DAG는
     멈춘 채로 남는다. 순서는 docs/airflow-operations.md "전환"을 그대로 따른다.
       sudo docker exec $CONTAINER_NAME airflow dags unpause collect_sources
NEXT
