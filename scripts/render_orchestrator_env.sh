#!/usr/bin/env bash
# 오케스트레이터 환경 렌더러. 실행: bash scripts/render_orchestrator_env.sh > 보호된-env-파일
#
# 이름은 `scripts/orchestrator_env_names.py`가 `dags/_config.py`에서 뽑고, 값은 **지금 환경**에서
# 읽는다. 값이 없는 이름은 아예 쓰지 않는다 — 빈 값을 넣으면 `dags/_config.py`의 기본값을 덮어
# 끄게 되고, 그 차이는 아무 오류도 내지 않는다.
#
# 값을 어디서 받아 오는가: 비밀값 저장소가 단일 출처다. 이 스크립트를 부르기 전에 그 값들이
# 환경에 있어야 한다(`scripts/export_infisical_env.py`).
set -euo pipefail
while read -r key; do
  if [[ -z "${!key+x}" || -z "${!key}" ]]; then continue; fi
  printf '%s=%s\n' "$key" "${!key}"
# 줄 끝의 캐리지 리턴을 떼어낸다. 이름을 내보내는 쪽이 윈도우에서 돌면 줄 끝이 두 글자이고,
# 그대로 두면 변수 이름이 아닌 것이 되어 **첫 이름에서 멈춘다**(실제로 그랬다).
done < <(python "$(dirname "$0")/orchestrator_env_names.py" | tr -d '\r')
