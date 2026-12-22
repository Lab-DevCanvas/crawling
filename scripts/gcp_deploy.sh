#!/usr/bin/env bash
# scripts/gcp_deploy.sh — GCP Compute Engine VM에 API 서버를 배포하는 스크립트.
#
# 역할/범위: docs/deployment-gcp.md의 "제가(에이전트) 할 일" 단계를 gcloud CLI로 자동화한다.
# 이 스크립트가 하는 일: Compute Engine API 활성화 → 방화벽 규칙 생성 → VM 생성(Docker
# 자동 설치하는 startup-script 포함) → 저장소 파일을 VM으로 전송(.env는 전송하지 않음, 별도로 VM에서
# 직접 생성) → VM에서 Docker 이미지 빌드·컨테이너 실행 → 묵은 릴리스 정리.
#
# **수집 예약은 심지 않는다** — 그 일은 오케스트레이터가 넘겨받았고, 이 스크립트는 이미 심겨
# 있던 수집 줄을 오히려 **치운다**(두 자리가 같은 수집을 깨우면 요청이 두 배로 간다). cron에
# 심는 것은 로그 보관 하나뿐이다.
#
# 전제조건(사람이 먼저 해야 함, docs/deployment-gcp.md "사람이 직접 할 일" 참고):
#   1. GCP 프로젝트 생성 + 결제 계정 연결(Always Free 한도 내에서는 과금 없음)
#   2. `gcloud auth login` 로 본인 계정으로 로그인(브라우저 인증 필요 — 에이전트가 대신 할 수 없음)
#   3. `gcloud config set project <PROJECT_ID>`
#
# 사용법:
#   MONGODB_URI="mongodb+srv://..." \
#   [DATA_GO_KR_SERVICE_KEY_DECODING="..."] [YOUTHCENTER_API_KEY="..."] \
#   ./scripts/gcp_deploy.sh <PROJECT_ID>
#
# MONGODB_URI는 필수(운영 담당자에게 받은 Atlas 접속 문자열). 나머지 키는 없으면 그 기능만 꺼진다 —
# 두 API 키가 없으면 해당 소스만 건너뛰고, DATABASE_URL이 없으면 정제 결과를 관계형 저장소에 쓰는
# 경로만 꺼진다(수집과 정제 자체는 그대로 돈다).
# (docs/secrets-and-config.md, src/collectors/factory.py의 build_collectors() 참고).

set -euo pipefail

# 이 스크립트와 함께 배포되는 파일들(기계 기동 스크립트, 준비 확인)을 **이 파일 기준으로**
# 찾는다 — 호출한 사람의 작업 디렉터리에 의존하면 다른 곳에서 부를 때 조용히 못 찾는다.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/gcp_vm_ready.sh
source "$SCRIPT_DIR/gcp_vm_ready.sh"

PROJECT_ID="${1:?사용법: ./scripts/gcp_deploy.sh <PROJECT_ID> (MONGODB_URI 환경변수 필수)}"
ZONE="${ZONE:-us-central1-a}"          # us-west1/us-central1/us-east1 중 하나

# 머신 타입. **e2-micro(1GB)로는 모자라다.** 호스트 약 250MB + API 300MB + 수집 400MB로 이미
# 꽉 차는데, 같은 기계에 작업대 컨테이너가 하나 더 올라간다(docs/evaluation-workbench-plan.md).
# e2-small(2GB)에서 그 합이 약 800MB를 남긴다. e2-micro와 달리 과금되며, 그 대가를 알고 올렸다.
MACHINE_TYPE="${API_MACHINE_TYPE:-e2-small}"
VM_NAME="${VM_NAME:-taco-crawling-vm}"
FIREWALL_RULE_NAME="taco-allow-api-8000"
CONTAINER_NAME="taco-api"
IMAGE_NAME="taco-infocroll-api"

# Instagram 카드 그림이 **기계에 쌓이는 자리.** 컨테이너 안에만 쓰면 `--rm`과 함께 사라지고,
# 사라지면 이미 올라간 게시물의 그림이 깨진다. 컨테이너 안에서 보이는 경로는 선언
# (`marketing/cards.toml`)이 쥔다 — 그 둘이 어긋나지 않는지는 시험이 본다.
CARDS_DIR="/opt/taco/marketing-cards"

# 평가 작업대 컨테이너. **같은 이미지를 다른 실행 명령으로** 띄운다 — 이미지 이름이 같아야
# 아래 이미지 정리 루프가 작업대 세대까지 함께 치운다. 이름·포트의 단일 출처는
# src/shared/config/containers.py이고, 그것과 이 파일이 어긋나지 않는지는 시험이 본다.
WORKBENCH_CONTAINER_NAME="taco-workbench"
WORKBENCH_PORT="8002"
WORKBENCH_MEMORY_LIMIT="${WORKBENCH_MEMORY_LIMIT:-300m}"
TARBALL="/tmp/taco_crawling_deploy.tar.gz"

# API 컨테이너 메모리 상한. VM(e2-small)의 총 RAM은 2GB이고 호스트(Debian + dockerd)가 약 250MB를
# 쓴다. 남는 약 750MB를 API(상시)와 수집(하루 2회, cron/collect_all.sh에서 400MB 상한)이 나눠
# 쓰도록 API에 300MB를 준다. 상한을 거는 목적은 "컨테이너를 죽이는 것"이 아니라 **호스트가 죽지
# 않게** 하는 것이다 — 상한이 없으면 컨테이너 하나가 VM 전체 메모리를 먹고 dockerd까지 멈춰
# SSH조차 받지 않는 상태가 된다(2026-09-19 실제 사고, cron/README.md "사고 이력" 참고).
# 상한 안에서 죽으면 아래 `--restart unless-stopped`가 컨테이너를 되살린다.
API_MEMORY_LIMIT="${API_MEMORY_LIMIT:-300m}"
REDIS_MEMORY_LIMIT="${REDIS_MEMORY_LIMIT:-128m}"

: "${MONGODB_URI:?MONGODB_URI 환경변수가 필요하다 (운영 담당자에게 받은 Atlas 접속 문자열)}"

echo "[1/6] gcloud 프로젝트 설정 확인"
gcloud config set project "$PROJECT_ID"

echo "[2/6] Compute Engine API 활성화"
gcloud services enable compute.googleapis.com

echo "[3/6] 방화벽 규칙 생성 (8000번 포트, 없으면 생성)"
if ! gcloud compute firewall-rules describe "$FIREWALL_RULE_NAME" >/dev/null 2>&1; then
  gcloud compute firewall-rules create "$FIREWALL_RULE_NAME" \
    --allow=tcp:8000 --direction=INGRESS --target-tags=taco-api
else
  echo "  이미 존재 — 건너뜀"
fi

echo "[4/6] VM 생성 (없으면 생성, Docker는 startup-script로 자동 설치)"
if ! gcloud compute instances describe "$VM_NAME" --zone="$ZONE" >/dev/null 2>&1; then
  gcloud compute instances create "$VM_NAME" \
    --zone="$ZONE" \
    --machine-type="$MACHINE_TYPE" \
    --image-family=debian-12 --image-project=debian-cloud \
    --tags=taco-api \
    --metadata-from-file=startup-script="$SCRIPT_DIR/../deploy/vm-startup/install-docker.sh"
  echo "  기계가 명령을 받고 Docker가 들어올 때까지 기다린다"
  wait_for_docker "$VM_NAME" "$ZONE"
else
  echo "  이미 존재 — 건너뜀"
fi

echo "[5/6] 저장소 파일 전송 (.env, .git 등 제외) + .env는 VM에서 직접 생성"
# 참고: Windows의 gcloud는 scp 백엔드로 pscp를 쓰는데, pscp는 OpenSSH scp 플래그
# (-o StrictHostKeyChecking=no 등)와 원격 경로의 "~" 확장을 지원하지 않는다 — 그래서 저장소를
# tar로 묶어 절대경로로 전송한 뒤 VM에서 풀어내는 방식을 쓴다(OS 무관하게 동작).
REVISION="$(git rev-parse HEAD)"
# 실패를 사람에게 알린다. `trap`으로 거는 이유: 되돌림 분기 하나에만 붙이면 그 앞에서 죽는
# 경우(인자 오류, scp 실패, 렌더러 거절)는 조용히 끝난다 — 배포가 실패했다는 사실을 아무도
# 모르고, 서버에는 옛 버전이 남아 "왜 새 기능이 없나"로 뒤늦게 드러난다.
#
# 알림이 실패해도 종료 코드를 바꾸지 않는다(그 진입점이 늘 0으로 끝난다) — 원래 실패 위에
# "알림도 실패"가 덮이면 사람이 보는 사유가 바뀐다.
#
# 지울 임시 파일은 **이 handler 안에서** 지운다. 따로 `trap`을 한 번 더 걸면 그것이 이 handler를
# **덮어** 알림이 영구히 꺼진다(trap은 겹치지 않고 치환된다) — 그래서 배포가 실패해도 아무도
# 듣지 못했다. 이름을 미리 비워 두는 이유: 아직 만들지 않은 파일 이름으로 handler가 들어와도
# `rm -f`가 조용히 넘어가야 한다.
ENV_TRANSFER=""
notify_deploy_failure() {
  code=$?
  rm -f "$TARBALL" "$ENV_TRANSFER"
  if [ "$code" -ne 0 ]; then
    python "$SCRIPT_DIR/notify_failure.py" --title '메인 API 배포 실패'       --line "커밋: $REVISION" --line "종료 코드: $code"       --line '자세한 사유는 배포 로그를 볼 것(이 알림은 사유를 추측하지 않는다).' || true
  fi
  exit "$code"
}
trap notify_deploy_failure EXIT

git archive --format=tar.gz --output="$TARBALL" "$REVISION"
gcloud compute scp --quiet "$TARBALL" "$VM_NAME":/home/"$(whoami)"/taco_crawling_deploy.tar.gz --zone="$ZONE"
rm -f "$TARBALL"

# 컨테이너에 넘길 환경변수를 **`.env.example`이 선언한 키에서 뽑아** 만든다. 키를 이 자리에
# 손으로 적어 두면, 새 환경변수를 비밀값 저장소에 넣어도 **서버에는 도달하지 않는다** — 목록에
# 추가하는 것을 빠뜨리면 그 기능만 조용히 꺼진 채 배포가 성공한다. 키 집합의 단일 출처는
# `.env.example`이고 그 파일은 `Settings` 필드와 1:1로 맞춰져 있다.
#
# 부트스트랩 자격증명(`INFISICAL_*`)은 넘기지 않는다 — 서버는 비밀값 저장소에 직접 접속하지
# 않고, 넘기면 그 자격증명이 VM 디스크에 남는다.
#
# 파일로 만들어 전송하는 이유: 표준 입력으로 흘려보내면 값에 따라 셸이 해석을 바꿀 수 있다.
# 권한을 먼저 좁힌 뒤 쓰고, 끝나면 지운다.
ENV_TRANSFER="$(mktemp /tmp/taco-env.XXXXXX)"
chmod 600 "$ENV_TRANSFER"

bash "$(dirname "$0")/render_deploy_env.sh" "$(dirname "$0")/../.env.example" > "$ENV_TRANSFER"

echo "[5-1/6] 컨테이너 환경변수 $(wc -l < "$ENV_TRANSFER")개 전달 (값은 출력하지 않는다)"
gcloud compute scp --quiet "$ENV_TRANSFER" "$VM_NAME:/tmp/taco-deploy-$REVISION.env" --zone="$ZONE"

gcloud compute ssh --quiet "$VM_NAME" --zone="$ZONE" --command="
  mkdir -p ~/crawling
  mkdir -p ~/crawling/releases/$REVISION
  tar -xzf ~/taco_crawling_deploy.tar.gz -C ~/crawling/releases/$REVISION
  cp -R ~/crawling/releases/$REVISION/cron ~/crawling/
  umask 077
  rm -f ~/taco_crawling_deploy.tar.gz
  mv /tmp/taco-deploy-$REVISION.env ~/crawling/.env
  chmod 600 ~/crawling/.env
  # 고리의 자격증명은 이 파일에서 빼서 따로 둔다 — 아래에서 수집용 파일로 복사되기 전에 뺀다.
  $REPAIR_CREDENTIALS_REMOTE_COMMAND
  # 같은 값을 **기계 수준 경로**에도 둔다. 오케스트레이터가 이 기계에서 수집 컨테이너를 띄울 때
  # 쓰는 경로다 — 그쪽은 다른 신원으로 들어오므로 이 사용자 홈의 파일(600)을 읽을 수 없다.
  # docker 그룹에만 열어 둔다: 컨테이너를 띄울 수 있는 신원과 같은 범위다.
  sudo install -d -m 755 /etc/taco
  sudo install -m 640 -o root -g docker ~/crawling/.env /etc/taco/collector.env
"

echo "[6/6] VM에서 이미지 빌드 + 컨테이너 실행 + 묵은 수집 예약 정리"
gcloud compute ssh --quiet "$VM_NAME" --zone="$ZONE" --command="
  set -e
  cd ~/crawling
  sudo docker build --build-arg BUILD_REVISION=$REVISION -t $IMAGE_NAME:$REVISION releases/$REVISION
  if sudo docker image inspect $IMAGE_NAME >/dev/null 2>&1; then
    sudo docker tag $IMAGE_NAME $IMAGE_NAME:previous-release
  fi
  sudo docker tag $IMAGE_NAME:$REVISION $IMAGE_NAME
  $LOG_RETENTION_REMOTE_COMMAND
  sudo docker network inspect taco-cache >/dev/null 2>&1 || sudo docker network create taco-cache
  if sudo docker container inspect taco-redis >/dev/null 2>&1; then
    sudo docker start taco-redis
  else
    sudo docker run -d --name taco-redis --network taco-cache --restart unless-stopped --memory=$REDIS_MEMORY_LIMIT --memory-swap=$REDIS_MEMORY_LIMIT redis:7-alpine redis-server --save '' --appendonly no --maxmemory 64mb --maxmemory-policy allkeys-lru
  fi
  sudo docker rm -f $CONTAINER_NAME 2>/dev/null || true
  # 카드 그림 폴더. **회차 컨테이너가 쓰고 API가 읽는다** — 둘이 같은 폴더를 보지 않으면
  # 회차가 그린 그림을 Meta가 가져갈 수 없고, Instagram만 매일 건너뛴다. API 쪽은 읽기만
  # 하면 되므로 읽기 전용으로 건다.
  sudo mkdir -p $CARDS_DIR && sudo chmod 755 $CARDS_DIR
  sudo docker run -d --name $CONTAINER_NAME --restart unless-stopped --log-driver journald \
    --memory=$API_MEMORY_LIMIT --memory-swap=$API_MEMORY_LIMIT \
    -v $CARDS_DIR:/app/marketing-cards:ro \
    -p 8000:8000 --network taco-cache --env-file .env -e ACTIVITY_REDIS_URL=redis://taco-redis:6379/0 $IMAGE_NAME
  for attempt in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30; do
    if curl -fsS --max-time 5 http://localhost:8000/health >/dev/null; then break; fi
    sleep 3
  done
  if ! curl -fsS --max-time 5 http://localhost:8000/health >/dev/null; then
    sudo docker rm -f $CONTAINER_NAME || true
    sudo docker tag $IMAGE_NAME:previous-release $IMAGE_NAME
    sudo docker run -d --name $CONTAINER_NAME --restart unless-stopped --log-driver journald \
      --memory=$API_MEMORY_LIMIT --memory-swap=$API_MEMORY_LIMIT \
      -v $CARDS_DIR:/app/marketing-cards:ro \
      -p 8000:8000 --network taco-cache --env-file .env -e ACTIVITY_REDIS_URL=redis://taco-redis:6379/0 $IMAGE_NAME
    exit 1
  fi
  # 평가 작업대 — **loopback에만** 묶는다. 바깥에 열면 nginx를 우회하는 입구가 하나 더 생기고,
  # 그 입구에는 운영 API에 걸어 둔 요청 크기·시간 제한이 없다. 방화벽도 열지 않는다.
  sudo docker rm -f $WORKBENCH_CONTAINER_NAME 2>/dev/null || true
  sudo docker run -d --name $WORKBENCH_CONTAINER_NAME --restart unless-stopped --log-driver journald \
    --memory=$WORKBENCH_MEMORY_LIMIT --memory-swap=$WORKBENCH_MEMORY_LIMIT \
    -p 127.0.0.1:$WORKBENCH_PORT:$WORKBENCH_PORT --env-file .env $IMAGE_NAME \
    uvicorn src.api.workbench:app --host 0.0.0.0 --port $WORKBENCH_PORT
  for attempt in 1 2 3 4 5 6 7 8 9 10; do
    if curl -fsS http://127.0.0.1:$WORKBENCH_PORT/workbench/health >/dev/null; then break; fi
    sleep 3
  done
  if ! curl -fsS http://127.0.0.1:$WORKBENCH_PORT/workbench/health >/dev/null; then
    echo '작업대 컨테이너가 기동하지 않았다' >&2
    sudo docker logs --tail 40 $WORKBENCH_CONTAINER_NAME >&2 || true
    # 깨진 컨테이너를 남기지 않는다. 남기면 다음 배포의 사전 점검이 실행 중이 아닌
    # 컨테이너로 걸려, 고장이 수리를 막는다. 운영 API는 위에서 이미 health를
    # 통과했으므로 여기서 지우는 것은 작업대 하나뿐이다.
    sudo docker rm -f $WORKBENCH_CONTAINER_NAME >/dev/null 2>&1 || true
    WORKBENCH_FAILED=1
  fi
  # 작업대가 안 떴으면 리비전을 적지 않는다 — 사람이 이 파일로 지금 무엇이 도는지
  # 판단하므로, 틀린 답을 주느니 낡은 답을 그대로 두는 편이 낫다.
  #
  # 이 원격 명령 전체가 큰따옴표 한 덩어리다. 그래서 여기 안에서는 큰따옴표를 쓰지 않는다 —
  # 쓰면 문자열이 그 자리에서 끊기고 뒤의 줄들이 명령에서 통째로 빠진다(셸은 그것을 오류로
  # 보지 않는다).
  if [ \${WORKBENCH_FAILED:-0} -eq 0 ]; then printf '%s\\n' '$REVISION' > deployed-revision; fi
  # 묵은 세대를 치운다. **작업대가 안 떴어도 돈다** — 치우지 않으면 고장난 동안 머지마다
  # 이미지 하나와 릴리스 디렉터리 하나가 쌓이고, 10GB가 차면 배포가 전송 단계에서 죽는다(전례).
  # 운영 API의 health는 이 줄에 닿기 전에 이미 통과했으므로, 되돌릴 이미지는 아래 규칙이 남긴다.
  #
  # 이것이 없으면 커밋마다 이미지 하나가 쌓인다 — 실제로 이 기계의 9.7G가 가득 차서 **배포가
  # 전송 단계에서 죽었고** 그 상태로 며칠이 지났다. 그동안 서버는 멀쩡해 보였고(옛 이미지가
  # 계속 돌았다) CI도 초록이었다. 증상이 디스크였을 뿐, 원인은 배포가 자기 쓰레기를 치우지
  # 않는 것이다.
  #
  # 지우는 대상은 **커밋 해시로 태그된 것 중 최근 둘을 뺀 나머지**다. 이름이 붙은 태그
  # (latest·previous-release, 사람이 손으로 남긴 복구용 태그)는 건드리지 않는다 — 누군가 의도를
  # 담아 붙인 이름이고, 자동 정리가 사람의 의도를 지워서는 안 된다. 컨테이너가 붙잡고 있는
  # 이미지는 docker가 거절하므로 그대로 남는다.
  sudo docker images $IMAGE_NAME --format '{{.Tag}} {{.CreatedAt}}' \
    | grep -E '^[0-9a-f]{40} ' | sort -k2 -r | tail -n +3 | cut -d' ' -f1 \
    | while read -r stale; do sudo docker rmi $IMAGE_NAME:\$stale >/dev/null 2>&1 || true; done
  # 전송된 소스 꾸러미도 같이 쌓인다. 되돌리기는 이미지로 하므로 묵은 것을 보관할 이유가 없다.
  ls -1dt releases/*/ 2>/dev/null | tail -n +4 | xargs -r rm -rf || true
  # **수집 예약을 심지 않는다.** 그 일은 오케스트레이터가 넘겨받았다(dags/collect_sources.py).
  # 이미 심겨 있던 줄은 여기서 치운다 — 두 자리가 같은 수집을 깨우면 요청이 두 배로 간다.
  # 되돌리는 절차는 docs/airflow-operations.md의 되돌리기 절이 소유한다.
  ( crontab -l 2>/dev/null | grep -v -e run_collectors.py -e collect_all.sh || true ) | crontab -
  # cron으로 되돌렸을 때 쌓이는 수집 로그도 같은 보관 기간을 따른다.
  printf '#!/bin/sh\\nfind /home -maxdepth 2 -name cron-run_collectors.log -mtime +30 -delete\\n' | sudo tee /etc/cron.daily/taco-log-retention >/dev/null
  sudo chmod 755 /etc/cron.daily/taco-log-retention
"

EXTERNAL_IP=$(gcloud compute instances describe "$VM_NAME" --zone="$ZONE" \
  --format='get(networkInterfaces[0].accessConfigs[0].natIP)')

echo ""
# 배포된 이미지로 어느 기능이 켜지는지 기록을 남긴다. 값이 없으면 예외가 아니라 그 기능만
# 조용히 꺼지므로, 한 번 찍어 두지 않으면 꺼진 것을 알아채려면 그 기능을 직접 호출해 봐야 한다.
# 꺼진 기능이 있어도 배포를 멈추지 않는다 — 일부러 끈 것과 빠뜨린 것을 여기서 가릴 수 없다.
echo "[확인] 전달한 값으로 켜지는 기능 확인(배포를 멈추지는 않는다)"
gcloud compute ssh --quiet "$VM_NAME" --zone="$ZONE" --command="
  cd ~/crawling
  sudo docker run --rm --env-file .env $IMAGE_NAME python scripts/check_env_readiness.py || true
" || true

echo "[고리] 자동 수정 고리의 이미지와 작업 복사본을 준비한다"
# 사용자 API는 이미 배포됐으므로, 준비가 실패하면 배포를 실패로 끝내지 않고 따로 알린다.
if ! gcloud compute ssh --quiet "$VM_NAME" --zone="$ZONE" \
    --command="bash ~/crawling/releases/$REVISION/deploy/repair/prepare.sh"; then
  python "$SCRIPT_DIR/notify_failure.py" --title '자동 수정 고리 준비 실패' \
    --line "커밋: $REVISION" \
    --line '사용자 API 배포는 끝났다. 사유는 배포 로그의 [고리] 단계에 있다.' || true
fi

echo "[디스크] 배포가 끝난 기계의 여유를 본다"
require_disk_headroom "$VM_NAME" "$ZONE"

echo "=== 배포 완료 ==="
echo "API 베이스 URL: http://${EXTERNAL_IP}:8000"
echo "Swagger UI:    http://${EXTERNAL_IP}:8000/docs"
echo "확인: curl http://${EXTERNAL_IP}:8000/health"
