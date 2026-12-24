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
RAG_ENV_RENDERED="" remote_script=""
ARCHIVE="$(mktemp /tmp/rag-release.XXXXXX)"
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
notify_deploy_failure() {
  code=$?
  rm -f "$ARCHIVE" "$RAG_ENV_RENDERED" "$remote_script"
  if [ "$code" -ne 0 ]; then
    python "$SCRIPT_DIR/notify_failure.py" --title 'RAG 배포 실패'       --line "커밋: $REVISION" --line "종료 코드: $code"       --line '자세한 사유는 배포 로그를 볼 것(이 알림은 사유를 추측하지 않는다).' || true
  fi
  exit "$code"
}
trap notify_deploy_failure EXIT

RAG_ENV_RENDERED="$(mktemp /tmp/rag-env.XXXXXX)"
chmod 600 "$RAG_ENV_RENDERED"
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
# 기대 조합을 **저장소가 정한다.** 비워 두면 판정이 없어 "무엇이 도는가"를 아무도 확인하지
# 않으므로, 값이 주어지지 않으면 선언의 기본값을 기대값으로 쓴다 — 기대가 코드에 있으므로
# 누가 그 기계의 설정 파일을 손으로 바꿔 두면 다음 배포가 그것을 되돌린다.
#
# **이것은 임시다.** 목표는 재기동 없이 조합을 바꾸는 것(동적 무중단 교체)이고, 그때는 "지금
# 무엇이 돌아야 하는가"가 저장소의 한 줄이 아니라 운영 중에 바뀌는 상태가 된다 — 그 단계에서
# 이 기본값은 사라지고 기대값은 그 상태를 가진 쪽에서 온다. 그 전까지는, 조합을 바꿔 실험하는
# 동안에는 EXPECTED_SEARCH_VARIANT를 그 조합 이름으로 함께 넘겨야 배포가 막히지 않는다.
if [ -z "${EXPECTED_SEARCH_VARIANT:-}" ]; then
  EXPECTED_SEARCH_VARIANT="$(sed -nE 's/^default[[:space:]]*=[[:space:]]*"([^"]+)".*/\1/p' \
    "$SCRIPT_DIR/../pipelines/variants.toml" | head -n 1)"
  if [ -z "$EXPECTED_SEARCH_VARIANT" ]; then
    echo "[variant] 선언에서 기본 조합 이름을 읽지 못했습니다(pipelines/variants.toml)." >&2
    exit 1
  fi
  echo "[variant] 기대 조합을 선언의 기본값으로 둡니다: $EXPECTED_SEARCH_VARIANT"
else
  echo "[variant] 기대 조합을 설정에서 받았습니다: $EXPECTED_SEARCH_VARIANT"
fi
gcloud compute ssh --project="$PROJECT_ID" --zone="$ZONE" --quiet "$VM_NAME" \
  --command="$LOG_RETENTION_REMOTE_COMMAND"

# 아래 본문을 **파일로 올려서 실행한다.** `bash -s`의 입력으로 흘려 넣지 않는 이유:
# 윈도우의 ssh 구현(plink)이 그 입력 자리에 호스트 열쇠 질문의 답(`y`)을 먼저 써 넣어
# 본문을 밀어내고, 원격 셸은 `y: command not found`로 끝난다. 그러면 **배포가 아무것도
# 하지 않았는데** 로그에는 그 한 줄만 남아 사람이 어디를 볼지 알 수 없다 — 실제로 그랬다.
# 파일로 올리면 어느 기계에서 배포하든 본문이 그대로 간다.
remote_script="$(mktemp /tmp/rag-deploy.XXXXXX.sh)"
cat >"$remote_script" <<'RAG_DEPLOY'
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
# 기계 감시가 오류 사건에 적을 판. 설정을 새로 올리지 않은 배포에서도 바꾼다 — 남은 옛 값이
# 이미지에 든 값을 가리면 새 오류가 옛 배포의 것으로 적힌다.
sed -i '/^BUILD_REVISION=/d' "$RAG_DIR/.env.rag-infisical"
printf '\nBUILD_REVISION=%s\n' "$REVISION" >> "$RAG_DIR/.env.rag-infisical"
# `--env-file`은 compose 파일의 `${}` 치환을 채운다. **컨테이너 환경은 compose의 `env_file`이**
# 채우므로 그쪽에도 같은 파일이 적혀 있어야 한다(전에는 치환에 쓰이는 네 키만 전달됐다).
ENV_ARGS="--env-file .env.rag-gcp --env-file .env.rag-source-runtime --env-file .env.rag-infisical"

# 평가 회차가 **이 기계에서** 읽을 환경파일을 기계 수준 경로에 둔다.
#
# 왜 필요한가: 오케스트레이터가 이 기계에 들어와 평가 컨테이너를 띄우는데, 그쪽은 **다른
# 신원**으로 들어오므로 이 폴더의 파일(600 root)을 읽을 수 없다. 수집 쪽이 같은 이유로 이미
# `/etc/taco/collector.env`를 쓰고 있다 — 같은 방식을 그대로 따른다.
#
# **묶음 파일에서 뽑는다.** 세 env 파일을 합치는 것만으로는 부족하다 — 검색을 켜는 스위치와
# 벡터 저장소 주소(`AI_SEARCH_ENABLED`·`AI_VECTOR_ENABLED`·`AI_POSTGRES_DSN` 등)는 env 파일이
# 아니라 묶음 파일의 `environment:` 블록에 있다. 빠뜨리면 컨테이너는 정상적으로 뜨고 검색만
# 전부 `AISearchUnavailableError`로 끝난다 — 그 말은 검색이 꺼졌다고 읽히지 **값이 없다고
# 말하지 않는다.**
#
# `config`로 뽑는 이유: 묶음 파일이 **단일 출처로 남는다.** 손으로 옮겨 적으면 둘이 되고, 그
# 둘은 다음에 한쪽만 고쳐질 때 조용히 갈라진다. 배포마다 다시 뽑으므로 갈라질 틈이 없다 —
# 수집 쪽의 `/etc/taco/collector.env`도 같은 성질의 파생물이다.
#
# docker 그룹에만 연다: **컨테이너를 띄울 수 있는 신원과 같은 범위**다. 더 넓히면 그 기계에
# 들어온 누구나 비밀값을 읽는다.
install -d -m 755 /etc/taco
# **뽑기가 실패해도 배포를 멈추지 않는다.** 이 파일은 평가 회차만 쓰고, 평가는 사람이 누를 때만
# 돈다 — 그것 때문에 수집·색인이 올라가지 못하면 잃는 것이 훨씬 크다. 대신 빠진 사실을
# 소리내어 알린다: 조용히 반쪽 환경으로 도는 쪽이 더 나쁘다.
rag_evaluation_env() {
  compose config --format json > /tmp/rag-compose.json 2>/dev/null || return 1
  python3 - <<'EVAL_ENV'
import json

with open("/tmp/rag-compose.json", encoding="utf-8") as handle:
    resolved = json.load(handle)
# 평가는 검색을 돌리므로 **API 서비스와 같은 환경**이어야 한다. 그 서비스의 환경이 곧 "검색이
# 실제로 어떤 값으로 도는가"이고, 다른 서비스의 것을 쓰면 재는 대상이 달라진다.
environment = resolved["services"]["api"]["environment"]
for name in sorted(environment):
    value = environment[name]
    if value is None:
        continue
    # 줄바꿈이 섞인 값은 `--env-file`이 읽지 못한다 — 한 줄에 하나가 그 형식의 규칙이다.
    print(f"{name}={str(value).replace(chr(10), ' ')}")
EVAL_ENV
}
if rag_evaluation_env > /tmp/evaluation.env 2>/dev/null && [ -s /tmp/evaluation.env ]; then
  echo "[rag-env] 평가용 환경을 묶음 설정에서 뽑았습니다($(wc -l < /tmp/evaluation.env)개)."
  install -m 640 -o root -g docker /tmp/evaluation.env /etc/taco/evaluation.env
else
  echo "[rag-env] 묶음 설정을 읽지 못했습니다 — 평가 회차의 환경파일을 갱신하지 않습니다." >&2
  echo "          평가를 누르기 전에 그 기계에서 compose config가 되는지 확인할 것." >&2
fi
rm -f /tmp/evaluation.env /tmp/rag-compose.json

# 평가가 **회차를 넘어 남겨야 하는 자리**. 단계마다 컨테이너가 달라서, 증거를 쓴 쪽과 재는
# 쪽이 같은 파일을 봐야 한다 — 붙이지 않으면 `--rm`과 함께 사라진다.
install -d -m 777 /opt/taco/evaluation
compose() {
  # shellcheck disable=SC2086 - 여러 개의 --env-file을 전달해야 한다
  docker compose $ENV_ARGS -f docker-compose.rag-gcp.yml -p taco-rag-pilot --profile sync "$@"
}
docker build --build-arg BUILD_REVISION="$REVISION" -t "taco-rag-pilot:$REVISION" "releases/$REVISION"
docker tag taco-rag-pilot:local taco-rag-pilot:previous-release
docker tag "taco-rag-pilot:$REVISION" taco-rag-pilot:local
cp "releases/$REVISION/docker-compose.rag-gcp.yml" docker-compose.rag-gcp.yml
# **상시 워커를 띄우지 않고 내린다.** 색인을 깨우는 자리가 수집 회차에 매달린 DAG
# (`dags/index_changes.py`)로 옮겨졌다. 둘이 같은 큐를 보면 저장소 잠금이 뒤쪽을 거절해
# DAG 회차가 매번 "종료 코드 1"로 끝나고, 그 사유는 원인을 가리키지 않는다.
#
# `stop`이 아니라 `rm -sf`인 이유: 멈춘 컨테이너가 남아 있으면 다음 사람이 `start` 한 번으로
# 그 상태를 되살릴 수 있고, 그러면 아무 커밋 없이 배타가 깨진다.
compose rm -sf sync-worker >/dev/null 2>&1 || true
# DB 메모리·시작 설정도 선언과 맞춘다. 기존 named volume은 보존한다.
if ! compose up -d --no-deps --wait --wait-timeout 60 postgres </dev/null; then
  docker tag taco-rag-pilot:previous-release taco-rag-pilot:local
  exit 1
fi
# 새 API를 띄우기 전에 멱등 스키마 적용과 세대 확인을 끝낸다.
# 원격 셸도 stdin으로 스크립트를 읽으므로 일회성 컨테이너에 같은 입력을 넘기지 않는다.
if ! compose run --rm --no-deps -T api python scripts/build_vector_index.py --prepare-only </dev/null; then
  docker tag taco-rag-pilot:previous-release taco-rag-pilot:local
  exit 1
fi
compose up -d --no-deps api
healthy=false
for attempt in 1 2 3 4 5 6 7 8 9 10; do
  if curl -fsS http://localhost:8001/health >/dev/null; then healthy=true; break; fi
  sleep 3
done
# **워커가 살아 있으면 되돌림 사유다.** 이 기계에 워커가 남아 있으면 색인 DAG와 같은 큐를
# 보고, 저장소 잠금이 뒤쪽을 거절해 DAG 회차가 매번 실패한다 — 고칠 곳은 코드가 아니라 기계
# 상태인데 화면은 코드가 틀렸다고 말한다. 위에서 내렸으므로 여기서 남아 있는 것은 "내리기가
# 실패했다"는 뜻이다.
worker_state=$(docker inspect -f '{{.State.Status}}' taco-rag-pilot-sync-worker-1 2>/dev/null || true)
if [ "$healthy" != true ] || [ -n "$worker_state" ]; then
  printf 'rolling back: api healthy=%s stale sync-worker=%s
' "$healthy" "${worker_state:-none}"
  docker tag taco-rag-pilot:previous-release taco-rag-pilot:local
  compose up -d --no-deps api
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
    compose up -d --no-deps api
    exit 1
  fi
fi
printf '%s\n' "$REVISION" > deployed-revision
docker inspect taco-rag-pilot-api-1 \
  --format '{{.Name}} {{index .Config.Labels "org.opencontainers.image.revision"}} {{.State.Status}}'
install -d -m 755 /opt/taco-rag-maintenance
install -m 644 "releases/$REVISION/scripts/cleanup_rag_images.py" /opt/taco-rag-maintenance/
# 기계 안에서 상태를 보는 감시도 같은 자리에 둔다. 밖에서 health를 찍는 것은 **이미 죽은
# 것**만 알려 준다 — 죽어가는 과정(크래시 루프, 차 가는 디스크)은 기계 안에서만 보인다.
install -m 644 "releases/$REVISION/scripts/watch_rag_machine.py" /opt/taco-rag-maintenance/
# 보내는 한 벌을 **저장소와 같은 경로 모양으로** 옮긴다. 전에는 파일 둘을 감시 스크립트 옆에
# 평평하게 놓고 감시 스크립트가 두 이름을 모두 시도했다. 그 방식은 보내는 한 벌이 모듈 하나로
# 끝나는 동안만 버틴다 — 역추적을 만드는 모듈과 식별자 모듈이 늘자, 그것들이 서로를
# `scripts.orchestration.*` 경로로 부르기 때문에 평평한 설치본에서 **불러오기가 깨진다.**
# 그 깨짐은 타이머가 처음 도는 순간에만 드러나고, 그때 사라지는 것은 이 기계의 알림 전부다.
#
# 올리는 이름을 하나씩 적지 않고 **묶음 전체를** 올린다. 적어 두면 보내는 모듈이 새 모듈을 부르기
# 시작한 날 그 파일만 빠지고, 감시가 불러오기에서 죽어 이 기계의 알림이 통째로 사라진다.
MAINTENANCE=/opt/taco-rag-maintenance
SENDER="releases/$REVISION/scripts/orchestration"
DEST="$MAINTENANCE/scripts/orchestration"
install -d -m 755 "$DEST"
install -m 644 "$SENDER"/*.py "$DEST/"
install -m 644 "releases/$REVISION/scripts/console.py" "$MAINTENANCE/scripts/console.py"
install -m 644 "releases/$REVISION/deploy/rag-maintenance/"*.service \
  "releases/$REVISION/deploy/rag-maintenance/"*.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now taco-rag-cleanup.timer
systemctl enable --now taco-rag-watch.timer
flock -u 9
systemctl start taco-rag-cleanup.service
# 감시가 실제로 도는지 여기서 확인한다. 타이머에 맡기면 깨진 감시가 조용히 실패를 되풀이한다.
systemctl start taco-rag-watch.service
RAG_DEPLOY
gcloud compute scp --project="$PROJECT_ID" --zone="$ZONE" --quiet "$remote_script" \
  "$VM_NAME:/tmp/rag-deploy-$REVISION.sh"
# 지우기의 성공이 배포의 성공을 덮지 않게 종료 코드를 따로 들고 나온다.
gcloud compute ssh --project="$PROJECT_ID" --zone="$ZONE" --quiet "$VM_NAME" \
  --command="sudo bash /tmp/rag-deploy-$REVISION.sh '$RAG_DIR' '$REVISION' '${EXPECTED_SEARCH_VARIANT:-}'; status=\$?; rm -f /tmp/rag-deploy-$REVISION.sh; exit \$status"

echo "[디스크] 배포가 끝난 기계의 여유를 본다"
require_disk_headroom "$VM_NAME" "$ZONE"
