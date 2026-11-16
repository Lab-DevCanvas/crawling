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
RAG_ENV_RENDERED="$(mktemp /tmp/rag-env.XXXXXX)"
chmod 600 "$RAG_ENV_RENDERED"
trap 'rm -f "$ARCHIVE" "$RAG_ENV_RENDERED"' EXIT
git archive --format=tar.gz --output="$ARCHIVE" "$REVISION"
gcloud compute scp --project="$PROJECT_ID" --zone="$ZONE" --quiet "$ARCHIVE" "$VM_NAME:/tmp/rag-release-$REVISION.tgz"

# 이 기계의 비밀값을 **저장소에서 받아** 올린다.
#
# 스위치를 둔 이유: 이 기계의 설정 파일은 오래 손으로 만들어졌고, 저장소에 아직 그 키들이
# 없을 수 있다. 꺼져 있으면 기존 파일로 그대로 배포하고 **어느 길로 갔는지 출력한다** —
# 조용히 한쪽으로 떨어지면 "설정이 어디서 오는가"를 아무도 모르는 상태가 된다.
#
# 기존 파일을 덮지 않는다. 더 뒤에 지정되는 env 파일이 우선하므로 올린 파일이 같은 키를
# 가리고 나머지는 그대로 남는다 — 되돌리기가 그 파일 하나를 지우는 일이 된다.
if [ "${RAG_ENV_FROM_INFISICAL:-false}" = true ]; then
  bash "$SCRIPT_DIR/render_rag_env.sh" "$SCRIPT_DIR/../deploy/rag-gcp/env.keys" > "$RAG_ENV_RENDERED"
  gcloud compute scp --project="$PROJECT_ID" --zone="$ZONE" --quiet "$RAG_ENV_RENDERED" "$VM_NAME:/tmp/rag-env-$REVISION"
  echo "[rag-env] 비밀값 저장소에서 받은 설정을 올립니다(.env.rag-infisical)."
else
  echo "[rag-env] RAG_ENV_FROM_INFISICAL이 켜져 있지 않아 서버의 기존 설정 파일을 그대로 씁니다."
fi
gcloud compute ssh --project="$PROJECT_ID" --zone="$ZONE" --quiet "$VM_NAME" \
  --command="$LOG_RETENTION_REMOTE_COMMAND"
gcloud compute ssh --project="$PROJECT_ID" --zone="$ZONE" --quiet "$VM_NAME" \
  --command="sudo bash -s -- '$RAG_DIR' '$REVISION' '${EXPECTED_SEARCH_VARIANT:-}'" <<'RAG_DEPLOY'
set -euo pipefail
RAG_DIR="$1"
REVISION="$2"
# 로컬에서 넘긴 기대 조합 이름. 비어 있으면 기록만 하고 판정하지 않는다.
EXPECTED_SEARCH_VARIANT="${3:-}"
exec 9>/run/taco-rag-maintenance.lock
flock -x 9
mkdir -p "$RAG_DIR/releases/$REVISION"
tar -xzf "/tmp/rag-release-$REVISION.tgz" -C "$RAG_DIR/releases/$REVISION"
rm "/tmp/rag-release-$REVISION.tgz"
cd "$RAG_DIR"
# 올라온 설정이 있으면 자리에 놓는다. 없으면 **빈 파일로 둔다** — compose가 그 파일을
# `env_file`에 적고 있어서, 없으면 아예 뜨지 않는다. 빈 파일은 아무 키도 가리지 않는다.
if [ -f "/tmp/rag-env-$REVISION" ]; then
  install -m 600 -o root -g root "/tmp/rag-env-$REVISION" "$RAG_DIR/.env.rag-infisical"
  rm -f "/tmp/rag-env-$REVISION"
elif [ ! -f "$RAG_DIR/.env.rag-infisical" ]; then
  install -m 600 -o root -g root /dev/null "$RAG_DIR/.env.rag-infisical"
fi
# `--env-file`은 compose 파일의 `${}` 치환을 채운다. **컨테이너 환경은 compose의 `env_file`이**
# 채우므로 그쪽에도 같은 파일이 적혀 있어야 한다(전에는 치환에 쓰이는 네 키만 전달됐다).
ENV_ARGS="--env-file .env.rag-gcp --env-file .env.rag-source-runtime --env-file .env.rag-infisical"
compose() {
  # shellcheck disable=SC2086 - 여러 개의 --env-file을 전달해야 한다
  docker compose $ENV_ARGS -f docker-compose.rag-gcp.yml -p taco-rag-pilot --profile sync "$@"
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
# 워커도 **되돌림 사유다.** 워커에는 health가 없어 선언이 깨지면 조용히 죽는데, 전에는 그
# 상태로 배포가 성공으로 남고 깨진 워커가 서버에 남았다(워크플로 끝의 대조에서 빨간불만 됐고,
# 그 대조는 재시도 없는 단발이라 크래시 루프 타이밍에 따라 초록이 되기도 했다). 색인이 멈추면
# 검색은 옛 벡터로 계속 답하므로 **결과만 보면 드러나지 않는다** — 되돌리는 쪽이 맞다.
#
# 죽은 것만 본다(`restart` 중인 것도 죽은 것으로 센다). 아직 뜨는 중인 것과 가르기 위해
# api health와 같은 창을 쓴다.
worker_up=false
for attempt in 1 2 3 4 5 6 7 8 9 10; do
  state=$(docker inspect -f '{{.State.Status}}' taco-rag-pilot-sync-worker-1 2>/dev/null || true)
  if [ "$state" = running ]; then worker_up=true; break; fi
  sleep 3
done
if [ "$healthy" != true ] || [ "$worker_up" != true ]; then
  printf 'rolling back: api healthy=%s sync-worker running=%s
' "$healthy" "$worker_up"
  docker tag taco-rag-pilot:previous-release taco-rag-pilot:local
  compose up -d --no-deps api sync-worker
  exit 1
fi
# **무엇이 도는가**를 기록한다. 리비전이 같아도 조합이 다를 수 있다 — 조합 이름은 이미지가
# 아니라 그 기계의 설정 파일에서 오므로, 같은 커밋이 서로 다른 조합으로 돌 수 있다.
#
# 리비전 기록보다 **먼저** 판정한다. 뒤에 두면 되돌린 뒤에도 그 파일이 새 리비전을 가리켜,
# 옛 이미지가 도는데 기록은 새것이라고 말하는 상태가 남는다(health 실패 경로는 쓰지 않는다).
fingerprint=$(docker exec taco-rag-pilot-api-1 python -c 'from src.api.deps import verify_search_assembly; print(verify_search_assembly())' 2>/dev/null || true)
printf 'DEPLOY_VARIANT %s\n' "${fingerprint:-unknown}"
if [ -n "$EXPECTED_SEARCH_VARIANT" ]; then
  if [ -z "$fingerprint" ]; then
    # **읽지 못한 것과 다른 것은 다르다.** 컨테이너 이름이 바뀌거나 그 호출이 일시적으로
    # 실패했을 때 멀쩡한 배포를 되돌리면, 되돌린 쪽도 같은 이유로 읽히지 않아 도움이 되지
    # 않는다. health는 이미 통과했으므로 경고만 남긴다.
    printf 'could not read the running variant; expected %s\n' "$EXPECTED_SEARCH_VARIANT"
  elif [ "$fingerprint" != "$EXPECTED_SEARCH_VARIANT" ] &&
    [ "${fingerprint%%:*}" != "$EXPECTED_SEARCH_VARIANT" ]; then
    # 기대값은 이름만(baseline) 또는 지문 전체(baseline:abc...)로 줄 수 있다. 전체를 주면
    # **단계까지** 대조되고, 이름만 주면 같은 이름으로 다른 단계가 도는 것은 통과한다.
    printf 'expected variant %s but %s is running\n' "$EXPECTED_SEARCH_VARIANT" "$fingerprint"
    docker tag taco-rag-pilot:previous-release taco-rag-pilot:local
    compose up -d --no-deps api sync-worker
    exit 1
  fi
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
