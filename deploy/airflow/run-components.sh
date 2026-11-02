#!/usr/bin/env bash
# 오케스트레이터 컨테이너의 진입점 — 실제로 필요한 구성요소만 띄운다.
#
# ## 왜 `airflow standalone`이 아닌가
#
# standalone은 개발용 올인원이다. 아무 일도 하지 않을 때 컨테이너 상한 1500MiB 중 1218MiB를
# 차지했고, 그 위에 작업 프로세스와 클라우드 명령줄이 얹히면 상한을 넘겼다(OOM 6회). 줄인 것과
# 이유는 다음과 같다.
#
# - 감시 래퍼(standalone 자신): 자식 프로세스를 지켜보기만 한다. 아래 `wait -n`이 대신한다.
# - triggerer: 유예 작업(deferrable)과 AssetWatcher를 돌리는 구성요소다. 이 저장소의 DAG는 둘 다
#   쓰지 않는다. 자산 갱신으로 깨어나는 DAG는 스케줄러가 처리하므로 triggerer가 필요 없다.
# - 로그 서버(serve-logs): 다른 기계의 작업 로그를 나르는 구성요소다. 여기서는 화면과 작업이 같은
#   파일 시스템을 쓰므로 화면이 로그 파일을 직접 읽는다.
# - 작업자 32개: 기본값이 수집 동시 실행 수(`COLLECTOR_MAX_CONCURRENT_SOURCES`, 기본 1)와 무관하게
#   미리 그만큼 띄운다. 2개면 수집과 색인 회차가 겹쳐도 충분하다.
#
# ## 왜 하나가 죽으면 전부 끝내는가
#
# 스케줄러만 죽은 컨테이너는 "돌고 있는" 상태로 남아 화면은 열리는데 회차가 돌지 않는다. 전부
# 끝내면 컨테이너의 재시작 정책이 처음부터 다시 띄우므로, 반쪽 상태로 조용히 남지 않는다.
set -euo pipefail

export AIRFLOW__CORE__PARALLELISM=2
export AIRFLOW__DAG_PROCESSOR__PARSING_PROCESSES=1
# DAG 파일이 배포 때만 바뀐다. 기본값(30초)이면 바뀌지 않은 파일을 계속 다시 읽어 메모리와 로그를 쓴다.
export AIRFLOW__DAG_PROCESSOR__MIN_FILE_PROCESS_INTERVAL=300

airflow db migrate

# 작업 로그 파일과 메타데이터의 보관 기간. 저장소 전체의 보관 정책은 docs/error-handling-and-logging.md가
# 소유한다. 실패해도 구성요소를 끝내지 않는다 — 정리는 회차를 멈출 이유가 아니다.
LOG_RETENTION_DAYS=30
retain_logs() {
  while true; do
    # 기동 직후를 피한다. 정리 명령도 메모리를 쓰는데, 기동 때 사용량이 가장 높다.
    sleep 3600
    find "${AIRFLOW_HOME:-/opt/airflow}/logs" -type f -mtime "+$LOG_RETENTION_DAYS" -delete 2>/dev/null || true
    find "${AIRFLOW_HOME:-/opt/airflow}/logs" -mindepth 1 -type d -empty -delete 2>/dev/null || true
    airflow db clean --yes --skip-archive \
      --clean-before-timestamp "$(date -u -d "-$LOG_RETENTION_DAYS days" '+%Y-%m-%dT%H:%M:%S+00:00')" \
      >/dev/null 2>&1 || echo "[run-components] 메타데이터 정리 실패 — 다음 날 다시 시도한다" >&2
    sleep 82800
  done
}

airflow scheduler --skip-serve-logs &
airflow dag-processor &
airflow api-server &
component_jobs=$(jobs -p)
retain_logs &

# 컨테이너를 멈추라는 신호를 자식에게 전달한다. 전달하지 않으면 작업이 정리되지 못하고 강제로 죽는다.
trap 'kill $(jobs -p) 2>/dev/null || true' TERM INT

status=0
# 정리 루프가 아니라 구성요소만 기다린다.
wait -n $component_jobs || status=$?
echo "[run-components] 구성요소 하나가 종료 코드 $status 로 끝났다 — 전부 끝내고 재시작에 맡긴다" >&2
kill $(jobs -p) 2>/dev/null || true
wait || true
exit "${status:-1}"
