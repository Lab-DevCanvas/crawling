#!/usr/bin/env bash
# scripts/gcp_deploy_airflow.sh — Airflow 전용 GCP 인스턴스를 만들고 오케스트레이터를 올린다.
#
# 역할/범위: 기계 구성 결정(docs/orchestration-options.md 9.5 "안 D")을 그대로 자동화한다 —
# **전용 인스턴스 하나**를 만들고, 거기에 `dags/`·`scripts/`·`pipelines/`를 올리고, 오케스트레이터
# 컨테이너를 띄운다. 기존 두 기계(조회·수집, 색인)는 **건드리지 않는다.**
#
# 이 스크립트가 하지 않는 것:
#   - 기존 기계의 설정 변경. 그 기계를 세우는 일은 scripts/gcp_deploy.sh가 소유한다.
#     (수집 cron과 상시 색인 워커는 전환이 끝나 지금 없다 — 수집 예약은 오케스트레이터가,
#      색인은 수집 회차에 매달린 DAG가 넘겨받았다.)
#   - DAG 켜기. 수집 DAG 외에는 멈춘 상태로 등록되고, 켜는 일은 사람이 화면이나 명령으로 한다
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
#
# 기계 총량(2GB)에서 호스트 몫을 남기는 선이 1500m이다. 상한을 없애지 않는 이유는 위와 같다.
# 이 상한 안에 무엇을 띄우는지와 그 근거는 deploy/airflow/run-components.sh가 소유한다.
MEMORY_LIMIT="${AIRFLOW_MEMORY_LIMIT:-1500m}"

# 기반 이미지. **값을 여기 적지 않는다** — 소유자는 deploy/airflow/Dockerfile의 `ARG
# AIRFLOW_IMAGE`이고, 거기에 왜 그 이미지인지도 적혀 있다. 여기에도 적어 두면 두 값이
# 갈라지고, 갈라진 쪽이 조용히 이긴다(2026-12-12에 실제로 그랬다 — Dockerfile을 slim으로
# 바꿨는데 이 줄이 덮어써서 배포에 닿지 않았고, 아무 오류도 나지 않았다).
#
# `AIRFLOW_IMAGE`를 환경에 주면 그것으로 덮어쓴다 — 그때만 `--build-arg`를 넘긴다.
AIRFLOW_BASE_IMAGE="${AIRFLOW_IMAGE:-}"
BUILD_ARGS=()
if [ -n "$AIRFLOW_BASE_IMAGE" ]; then
  BUILD_ARGS=(--build-arg "AIRFLOW_IMAGE=$AIRFLOW_BASE_IMAGE")
fi

# 실제로 띄우는 이미지는 그 기반 위에 requirements-airflow.txt를 설치한 것이다. 기반 이미지를
# 그대로 띄우면 **고정해 둔 제공자 판본이 배포에 닿지 않는다**(deploy/airflow/Dockerfile).
AIRFLOW_IMAGE_TAG="taco-airflow-image"

# 고정 파일이 요구하는 SSH 제공자 판본. 이미지에 들어간 것이 이 값과 다르면 배포를 멈춘다 —
# 그 어긋남은 아무 오류도 내지 않고, 그때 돌아가는 것은 취약점이 남은 판본이 된다.
EXPECTED_SSH_PROVIDER="$(sed -n 's/^apache-airflow-providers-ssh==//p' \
  "$SCRIPT_DIR/../requirements-airflow.txt")"
: "${EXPECTED_SSH_PROVIDER:?requirements-airflow.txt에서 SSH 제공자 고정 판본을 읽지 못했다}"

REMOTE_DIR="/opt/taco-airflow"

# 자동 배포(`deploy-gcp.yml`)는 코드만 올린다. 기계·방화벽을 새로 만드는 일은 사람이 보고 있어야 한다.
refuse_to_create_in_automation() {
  if [ "${AIRFLOW_DEPLOY_EXISTING_ONLY:-0}" = "1" ]; then
    echo "자동 배포는 $1을(를) 새로 만들지 않는다 — 사람이 이 스크립트를 직접 돌린다" >&2
    exit 1
  fi
}
REVISION="$(git rev-parse HEAD)"

# 실패를 사람에게 알린다. 형제 둘(`gcp_deploy.sh`·`gcp_deploy_rag.sh`)은 알리는데 이 스크립트만
# 알리지 않았다 — 오케스트레이터 배포가 실패하면 일정이 **옛 코드로 계속 돌고**, 아무도
# 듣지 못한 채 "왜 새 DAG가 없나"로 한참 뒤에 드러난다.
#
# 지울 임시 파일은 **이 handler 안에서** 지운다. 따로 `trap`을 한 번 더 걸면 그것이 이 handler를
# **덮어** 알림이 영구히 꺼진다(trap은 겹치지 않고 치환된다). 알림이 실패해도 종료 코드는
# 바꾸지 않는다 — 원래 실패 위에 "알림도 실패"가 덮이면 사람이 보는 사유가 바뀐다.
TARBALL=""
ORCHESTRATOR_ENV=""
notify_deploy_failure() {
  code=$?
  rm -f "$TARBALL" "$ORCHESTRATOR_ENV"
  if [ "$code" -ne 0 ]; then
    python "$SCRIPT_DIR/notify_failure.py" --title '오케스트레이터 배포 실패' \
      --line "커밋: $REVISION" --line "종료 코드: $code" \
      --line '자세한 사유는 배포 로그를 볼 것(이 알림은 사유를 추측하지 않는다).' || true
  fi
  exit "$code"
}
trap notify_deploy_failure EXIT

echo "[1/7] gcloud 프로젝트 설정 확인"
gcloud config set project "$PROJECT_ID"

echo "[2/7] Compute Engine API 활성화"
gcloud services enable compute.googleapis.com

echo "[3/7] 방화벽 규칙 생성 (화면 포트, 없으면 생성)"
# 화면을 공개로 두는 것은 **수용한 위험**이다 — 내부용이고 실사용자가 없다는 판단이며, 조이려면
# `--source-ranges`를 지정 주소로 좁힌다(한 줄이고 언제든 가능하다).
# 근거와 그때 무엇을 감수하는지는 docs/airflow-orchestration-plan.md 11절이 소유한다.
if ! gcloud compute firewall-rules describe "$FIREWALL_RULE_NAME" >/dev/null 2>&1; then
  refuse_to_create_in_automation "방화벽 규칙"
  gcloud compute firewall-rules create "$FIREWALL_RULE_NAME" \
    --allow="tcp:$UI_PORT" --direction=INGRESS --target-tags="$NETWORK_TAG"
else
  echo "  이미 존재 — 건너뜀"
fi

echo "[4/7] Airflow 전용 VM 생성 (없으면 생성, Docker는 startup-script로 자동 설치)"
if ! gcloud compute instances describe "$VM_NAME" --zone="$ZONE" >/dev/null 2>&1; then
  refuse_to_create_in_automation "기계"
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
  echo "  이미 존재 — 만드는 일은 건너뛰고 **권한 범위만 확인한다**"
  # 왜 이미 있는 기계의 권한 범위를 다시 보는가: 이 기계는 다른 기계로 `gcloud compute ssh`를
  # 해서 수집·색인을 띄운다. 그 호출은 `cloud-platform` 범위를 요구하는데, 기계를 **스냅샷에서
  # 다시 만들면 범위가 기본값으로 돌아간다** — 만드는 줄을 거치지 않으므로 위 `--scopes`가
  # 적용되지 않는다. 그러면 기계는 멀쩡히 돌고 화면도 초록인데 모든 회차가 "소스 목록을 얻지
  # 못했다"로 끝난다. 실제로 그 상태로 수집이 나흘 멈췄다.
  #
  # 고치지 않고 거절하는 이유: 범위를 바꾸려면 기계를 멈춰야 하고, 배포가 멋대로 기계를 멈추면
  # 돌고 있던 회차가 함께 죽는다. 사람이 고를 일이다.
  scopes=$(gcloud compute instances describe "$VM_NAME" --zone="$ZONE" \
    --format='value(serviceAccounts[0].scopes)')
  case "$scopes" in
    *cloud-platform*)
      echo "  권한 범위 확인 — cloud-platform 있음"
      ;;
    *)
      echo "[거절] $VM_NAME 의 권한 범위에 cloud-platform이 없다 — 이 기계는 다른 기계로" >&2
      echo "       접속해 회차를 띄우므로 그 범위 없이는 모든 회차가 실패한다." >&2
      echo "       고치는 법: gcloud compute instances stop $VM_NAME --zone=$ZONE &&" >&2
      echo "       gcloud compute instances set-service-account $VM_NAME --zone=$ZONE" >&2
      echo "       --scopes=https://www.googleapis.com/auth/cloud-platform &&" >&2
      echo "       gcloud compute instances start $VM_NAME --zone=$ZONE" >&2
      exit 1
      ;;
  esac
fi

echo "[5/7] 오케스트레이터가 읽는 것만 전송 (dags/ · scripts/ · pipelines/ · 의존성 고정)"
# **전체 저장소를 보내지 않는다.** 오케스트레이터 환경에는 이 저장소의 의존성이 없고
# (requirements-airflow.txt 참고) DAG는 `src.*`를 불러오지 않는다. 보내지 않는 것이 그 제약을
# 기계 수준에서 한 번 더 지킨다 — 보내 두면 누군가 그것을 불러오는 코드를 쓸 수 있다.
TARBALL="$(mktemp /tmp/taco-airflow-release.XXXXXX.tar.gz)"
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
# 수집이 **어느 기계에서** 도는가. 오케스트레이터는 일정을 정하고 시키기만 하고 실제 일은 그
# 서버의 컨테이너가 한다 — 그 기계의 좌표를 여기서 기본값으로 준다. 저장소가 그 값을 갖고 있으면
# 그쪽이 이긴다(`:=`는 비어 있을 때만 채운다).
#
# 비워 두면 오케스트레이터 자신의 기계에서 돌려 하는데, 그 기계에는 수집 이미지가 없다 —
# 그러면 모든 회차가 "소스 목록을 얻지 못했다"로 끝난다.
: "${COLLECTOR_VM_NAME:=${API_VM_NAME:-taco-crawling-vm}}"
: "${COLLECTOR_GCP_ZONE:=$ZONE}"
: "${COLLECTOR_GCP_PROJECT:=$PROJECT_ID}"
# 그 기계에서 **오케스트레이터의 신원으로 읽을 수 있는** 경로다. 배포가 그 기계에 둔 사용자
# 홈의 환경파일은 그 사용자만 읽을 수 있어서, 다른 신원으로 들어온 쪽에서는 보이지 않는다 —
# 실제로 그 때문에 수집 작업이 멈췄다.
: "${COLLECTOR_ENV_FILE:=/etc/taco/collector.env}"
# 오류 사건에 적을 판. 저장소의 값이 아니라 **지금 배포하는 커밋**이다.
BUILD_REVISION="$REVISION"
export COLLECTOR_VM_NAME COLLECTOR_GCP_ZONE COLLECTOR_GCP_PROJECT COLLECTOR_ENV_FILE BUILD_REVISION
ORCHESTRATOR_ENV="$(mktemp /tmp/taco-orchestrator.XXXXXX)"
chmod 600 "$ORCHESTRATOR_ENV"
bash "$SCRIPT_DIR/render_orchestrator_env.sh" >"$ORCHESTRATOR_ENV"
echo "  $(wc -l < "$ORCHESTRATOR_ENV")개 전달"
gcloud compute scp --quiet "$ORCHESTRATOR_ENV" \
  "$VM_NAME:/tmp/taco-orchestrator-$REVISION.env" --zone="$ZONE"

echo "[6/7] 오케스트레이터 컨테이너 기동"
gcloud compute ssh --quiet "$VM_NAME" --zone="$ZONE" --command="sudo bash <<'AIRFLOW_DEPLOY'
  set -eu
  sudo mkdir -p '$REMOTE_DIR/releases/$REVISION'
  sudo tar -xzf '/tmp/taco-airflow-$REVISION.tar.gz' -C '$REMOTE_DIR/releases/$REVISION'
  rm -f '/tmp/taco-airflow-$REVISION.tar.gz'
  cd '$REMOTE_DIR'
  sudo ln -sfn 'releases/$REVISION' current

  # 지난 릴리스를 **다섯 개만** 둔다. 되돌릴 판이 하나는 있어야 하므로 전부 지우지 않고,
  # 전부 두면 배포마다 쌓인다 — 2026-12-12 서른두 벌이 남아 있었다. 지금 가리키고 있는 것은
  # `current` 심링크가 지키므로 목록에서 빠지지 않는다(최신 다섯 안에 든다).
  ls -1dt '$REMOTE_DIR'/releases/*/ 2>/dev/null | tail -n +6 | sudo xargs -r rm -rf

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

  # 접속 키를 릴리스 밖에 보존한다. 컨테이너 안에만 두면 **다시 만들 때마다 사라지고**, 그러면
  # 다음 원격 호출이 키를 새로 만들면서 그 안내를 **표준 출력으로** 쏟는다 — 그 통로는 소스
  # 이름만 나르므로 회차가 이름이 아닌 것이 있다는 오류로 끝난다(실제로 그렇게 끝났다).
  sudo mkdir -p '$REMOTE_DIR/ssh'
  sudo chown -R 50000:0 '$REMOTE_DIR/ssh'
  sudo chmod 700 '$REMOTE_DIR/ssh'

  # 환경값을 릴리스 밖에 둔다 — 릴리스 폴더에 두면 다음 배포에서 함께 사라진다. 권한을 먼저
  # 좁힌 뒤 옮긴다.
  sudo touch '$REMOTE_DIR/orchestrator.env'
  sudo chmod 600 '$REMOTE_DIR/orchestrator.env'
  sudo mv '/tmp/taco-orchestrator-$REVISION.env' '$REMOTE_DIR/orchestrator.env'
  sudo chmod 600 '$REMOTE_DIR/orchestrator.env'

  sudo docker build ${BUILD_ARGS[*]:-} \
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

  # 실행 중인 회차가 끝나기를 기다린 뒤 교체한다. 컨테이너를 바꾸면 그 회차의 작업 프로세스가 사라져
  # 결과를 잃는다(2026-10-31 실제 발생). 40분 안에 끝나지 않으면 교체하지 않고 실패한다.
  # 꼭 끊어야 하면 AIRFLOW_DEPLOY_ALLOW_INTERRUPT=1로 밝힌다.
  #
  # 조회가 실패하면 **회차가 없는 것이 아니라 판정 불가**다. 실패를 빈 값으로 읽으면 그 자리에서
  # 기다림을 끝내고 교체해, 이 대기문이 막으려던 사고가 그대로 재현된다 — 조회가 실패하는 때는
  # 그 컨테이너가 바쁘거나 막 올라오는 때이고, 그때가 회차가 돌고 있을 가능성이 가장 높다.
  # 그래서 판정 불가는 교체하지 않는 쪽으로 읽는다. 끊어야 한다는 판단은 사람이 위 변수로 밝힌다.
  #
  # 이 주석에 **큰따옴표를 쓰지 않는다.** 이 명령 전체가 보내는 쪽의 큰따옴표 한 덩어리라,
  # 주석 안의 큰따옴표가 그 덩어리를 닫고 뒤의 줄들이 통째로 사라진다 — 셸은 오류로 잡지 않는다.
  if [ '${AIRFLOW_DEPLOY_ALLOW_INTERRUPT:-0}' != '1' ] && sudo docker inspect '$CONTAINER_NAME' >/dev/null 2>&1; then
    for attempt in \$(seq 1 240); do
      if active=\$(sudo docker exec '$CONTAINER_NAME' python '/repo/scripts/orchestration/active_runs.py' /opt/airflow/airflow.db); then
        [ -z \"\$active\" ] && break
      else
        active='조회 실패 — 실행 중인 회차를 판정할 수 없다'
      fi
      sleep 10
    done
    if [ -n \"\$active\" ]; then
      echo \"실행 중인 회차가 끝나지 않아 교체하지 않는다: \$active\" >&2
      echo \"끊어야 한다면 AIRFLOW_DEPLOY_ALLOW_INTERRUPT=1로 밝힐 것\" >&2
      exit 1
    fi
  fi

  $LOG_RETENTION_REMOTE_COMMAND

  sudo docker rm -f '$CONTAINER_NAME' >/dev/null 2>&1 || true
  sudo docker run -d --name '$CONTAINER_NAME' \
    --restart unless-stopped \
    --log-driver journald \
    --memory='$MEMORY_LIMIT' --memory-swap='$MEMORY_LIMIT' \
    -p '$UI_PORT:8080' \
    -v '$REMOTE_DIR/current:/repo:ro' \
    -v '$REMOTE_DIR/state:/opt/airflow' \
    -v '$REMOTE_DIR/ssh:/home/airflow/.ssh' \
    --env-file '$REMOTE_DIR/orchestrator.env' \
    -e AIRFLOW__CORE__DAGS_FOLDER=/repo/dags \
    -e AIRFLOW__CORE__LOAD_EXAMPLES=False \
    -e PYTHONPATH=/repo \
    '$AIRFLOW_IMAGE_TAG' \
    bash /repo/deploy/airflow/run-components.sh

  # 재시작 정책은 죽은 컨테이너만 되살린다. 살아 있는데 멈춘 것은 이 감시가 찾아 다시 띄운다.
  sudo install -m 644 '$REMOTE_DIR/current/deploy/airflow/taco-orchestrator-watch.service' \
    '$REMOTE_DIR/current/deploy/airflow/taco-orchestrator-watch.timer' /etc/systemd/system/
  sudo systemctl daemon-reload
  sudo systemctl enable --now taco-orchestrator-watch.timer
  # 감시가 실제로 도는지 여기서 확인한다. 깨진 감시는 스스로 알리지 못한다.
  sudo systemctl start taco-orchestrator-watch.service

  # 지난 판이 남긴 떠도는 이미지를 치운다. 이 기계의 디스크는 10GB이고 이미지 하나가 3GB를
  # 넘으므로 몇 번만 배포해도 디스크가 찬다 — 그러면 다음 배포가 빌드 중에 실패한다.
  # **컨테이너가 뜬 뒤에** 치우는 이유: 전에 치우면 기동이 실패했을 때 되돌릴 판이 사라진다.
  sudo docker image prune -f >/dev/null 2>&1 || true

  # 접속 키를 **여기서** 만들어 둔다. 만드는 일 자체가 안내를 표준 출력으로 쏟으므로, 회차
  # 안에서 처음 일어나면 그 출력이 결과에 섞인다 — 소스 목록 자리에 이름이 아닌 것이 들어온다.
  #
  # 다른 기계에 접속해서 만들지 않는다. 접속으로 만들면 그 기계의 메타데이터에 열쇠가 등록되어
  # **이 배포가 기존 기계를 건드리는 일**이 된다(리허설이 그것을 막는다). 열쇠는 이 기계 안에서
  # 만들 수 있고, 등록은 첫 회차가 알아서 한다.
  sudo docker exec '$CONTAINER_NAME' bash -lc     'test -f ~/.ssh/google_compute_engine || ssh-keygen -q -t rsa -b 3072 -N "" -C orchestrator -f ~/.ssh/google_compute_engine'     && echo '  접속 키 준비됨' || echo '  접속 키를 미리 만들지 못했다'

  printf '%s\n' '$REVISION' | sudo tee '$REMOTE_DIR/deployed-revision' >/dev/null
  sudo docker inspect '$CONTAINER_NAME' --format '{{.Name}} {{.State.Status}}'
AIRFLOW_DEPLOY
"

echo "[디스크] 배포가 끝난 기계의 여유를 본다"
require_disk_headroom "$VM_NAME" "$ZONE"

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
