#!/usr/bin/env bash
# CI가 검증한 커밋을 기존 RAG VM에 배포한다. 비밀 설정과 DB 볼륨은 서버에 유지한다.
# 실행: bash scripts/gcp_deploy_rag.sh <project> [commit]
set -euo pipefail
PROJECT_ID="$(printf '%s' "${1:?project required}" | tr -d '[:space:]')"
REVISION="$(git rev-parse "${2:-HEAD}^{commit}")"
ZONE="${ZONE:-us-central1-a}"
VM_NAME="${RAG_VM_NAME:-taco-rag-pilot-vm}"
RAG_DIR="/home/johnhan/rag-pilot"

# 남길 회차 이미지의 개수.
#
# **왜 정리가 필요한가**: 이 스크립트는 배포마다 `taco-rag-pilot:<커밋>` 태그를 새로 만들고
# 지우지 않았다. 그래서 이미지가 서른일곱 개까지 쌓여 19GB 디스크에 1.4GB만 남았고, 그 상태로는
# **다음 배포의 이미지 빌드가 실패할 수 있다.** 쌓이는 것을 아무것도 막지 않았다.
#
# 셋을 남기는 이유: 지금 도는 것(`:local`)과 되돌릴 것(`:previous-release`)은 태그로 따로
# 지키므로, 회차 태그는 그보다 더 거슬러 올라갈 여유로 둔다. 바꿀 때는 이 한 줄을 바꾼다 —
# 어긋나면 tests/unit/test_image_retention.py가 잡는다.
IMAGE_RETENTION="${RAG_IMAGE_RETENTION:-3}"
# 남길 개수 다음 줄부터 지운다. **여기서 미리 계산하는 이유**: 아래 원격 명령은 큰따옴표
# 문자열이라 산술이 로컬에서 전개된다 — 그 자리에 두면 읽는 사람이 원격에서 계산되는 줄로
# 오해한다.
PRUNE_FROM="$((IMAGE_RETENTION + 1))"
ARCHIVE="$(mktemp /tmp/rag-release.XXXXXX)"
trap 'rm -f "$ARCHIVE"' EXIT
git archive --format=tar.gz --output="$ARCHIVE" "$REVISION"
gcloud compute scp --project="$PROJECT_ID" --zone="$ZONE" --quiet "$ARCHIVE" "$VM_NAME:/tmp/rag-release-$REVISION.tgz"
gcloud compute ssh --project="$PROJECT_ID" --zone="$ZONE" --quiet "$VM_NAME" --command="sudo bash <<'RAG_DEPLOY'
  set -eu
  sudo mkdir -p '$RAG_DIR/releases/$REVISION'
  sudo tar -xzf '/tmp/rag-release-$REVISION.tgz' -C '$RAG_DIR/releases/$REVISION'
  rm '/tmp/rag-release-$REVISION.tgz'
  cd '$RAG_DIR'
  sudo docker build --build-arg BUILD_REVISION='$REVISION' -t 'taco-rag-pilot:$REVISION' 'releases/$REVISION'
  sudo docker tag taco-rag-pilot:local taco-rag-pilot:previous-release
  sudo docker tag 'taco-rag-pilot:$REVISION' taco-rag-pilot:local
  sudo cp 'releases/$REVISION/docker-compose.rag-gcp.yml' docker-compose.rag-gcp.yml
  sudo docker compose --env-file .env.rag-gcp --env-file .env.rag-source-runtime -f docker-compose.rag-gcp.yml -p taco-rag-pilot --profile sync up -d --no-deps api sync-worker
  healthy=false
  for attempt in 1 2 3 4 5 6 7 8 9 10; do
    if curl -fsS http://localhost:8001/health >/dev/null; then healthy=true; break; fi
    sleep 3
  done
  if [ \"\$healthy\" != true ]; then
    sudo docker tag taco-rag-pilot:previous-release taco-rag-pilot:local
    sudo docker compose --env-file .env.rag-gcp --env-file .env.rag-source-runtime -f docker-compose.rag-gcp.yml -p taco-rag-pilot --profile sync up -d --no-deps api sync-worker
    exit 1
  fi
  printf '%s\\n' '$REVISION' | sudo tee deployed-revision >/dev/null
  # 여기서 정리한다 — **되돌리기가 끝난 뒤**다. 되돌릴 가능성이 남은 동안 지우면 되돌릴 것이
  # 사라진다. `:local`과 `:previous-release`가 가리키는 것은 태그가 있어 지워지지 않는다.
  sudo docker images taco-rag-pilot --format '{{.Tag}} {{.CreatedAt}}' \
    | grep -vE '^(local|previous-release|<none>) ' \
    | sort -k2 -r \
    | tail -n +$PRUNE_FROM \
    | awk '{print \$1}' \
    | while read -r stale; do sudo docker image rm \"taco-rag-pilot:\$stale\" >/dev/null 2>&1 || true; done
  sudo docker image prune -f >/dev/null
  sudo docker inspect taco-rag-pilot-api-1 taco-rag-pilot-sync-worker-1 --format '{{.Name}} {{index .Config.Labels \"org.opencontainers.image.revision\"}} {{.State.Status}}'
RAG_DEPLOY
"
