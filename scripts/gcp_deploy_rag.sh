#!/usr/bin/env bash
# CI가 검증한 커밋을 기존 RAG VM에 배포한다. 비밀 설정과 DB 볼륨은 서버에 유지한다.
# 실행: bash scripts/gcp_deploy_rag.sh <project> [commit]
set -euo pipefail
PROJECT_ID="$(printf '%s' "${1:?project required}" | tr -d '[:space:]')"
REVISION="$(git rev-parse "${2:-HEAD}^{commit}")"
ZONE="${ZONE:-us-central1-a}"
VM_NAME="${RAG_VM_NAME:-taco-rag-pilot-vm}"
RAG_DIR="/home/johnhan/rag-pilot"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/gcp_vm_ready.sh
source "$SCRIPT_DIR/gcp_vm_ready.sh"
ARCHIVE="$(mktemp /tmp/rag-release.XXXXXX)"
trap 'rm -f "$ARCHIVE"' EXIT
git archive --format=tar.gz --output="$ARCHIVE" "$REVISION"
gcloud compute scp --project="$PROJECT_ID" --zone="$ZONE" --quiet "$ARCHIVE" "$VM_NAME:/tmp/rag-release-$REVISION.tgz"
gcloud compute ssh --project="$PROJECT_ID" --zone="$ZONE" --quiet "$VM_NAME" \
  --command="$LOG_RETENTION_REMOTE_COMMAND"
gcloud compute ssh --project="$PROJECT_ID" --zone="$ZONE" --quiet "$VM_NAME" \
  --command="sudo bash -s -- '$RAG_DIR' '$REVISION'" <<'RAG_DEPLOY'
set -euo pipefail
RAG_DIR="$1"
REVISION="$2"
exec 9>/run/taco-rag-maintenance.lock
flock -x 9
mkdir -p "$RAG_DIR/releases/$REVISION"
tar -xzf "/tmp/rag-release-$REVISION.tgz" -C "$RAG_DIR/releases/$REVISION"
rm "/tmp/rag-release-$REVISION.tgz"
cd "$RAG_DIR"
compose() {
  docker compose --env-file .env.rag-gcp --env-file .env.rag-source-runtime \
    -f docker-compose.rag-gcp.yml -p taco-rag-pilot --profile sync "$@"
}
docker build --build-arg BUILD_REVISION="$REVISION" -t "taco-rag-pilot:$REVISION" "releases/$REVISION"
docker tag taco-rag-pilot:local taco-rag-pilot:previous-release
docker tag "taco-rag-pilot:$REVISION" taco-rag-pilot:local
cp "releases/$REVISION/docker-compose.rag-gcp.yml" docker-compose.rag-gcp.yml
compose up -d --no-deps api sync-worker
healthy=false
for attempt in 1 2 3 4 5 6 7 8 9 10; do
  if curl -fsS http://localhost:8001/health >/dev/null; then healthy=true; break; fi
  sleep 3
done
if [ "$healthy" != true ]; then
  docker tag taco-rag-pilot:previous-release taco-rag-pilot:local
  compose up -d --no-deps api sync-worker
  exit 1
fi
printf '%s\n' "$REVISION" > deployed-revision
docker inspect taco-rag-pilot-api-1 taco-rag-pilot-sync-worker-1 \
  --format '{{.Name}} {{index .Config.Labels "org.opencontainers.image.revision"}} {{.State.Status}}'
install -d -m 755 /opt/taco-rag-maintenance
install -m 644 "releases/$REVISION/scripts/cleanup_rag_images.py" /opt/taco-rag-maintenance/
install -m 644 "releases/$REVISION/deploy/rag-maintenance/"*.service \
  "releases/$REVISION/deploy/rag-maintenance/"*.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now taco-rag-cleanup.timer
flock -u 9
systemctl start taco-rag-cleanup.service
RAG_DEPLOY
