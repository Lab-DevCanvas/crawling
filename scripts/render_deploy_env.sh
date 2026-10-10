#!/usr/bin/env bash
# 배포 환경 렌더러. 실행: bash scripts/render_deploy_env.sh .env.example > 보호된-env-파일
# 필수 키와 명시적으로 주입된 선택 키만 출력하며 부트스트랩 비밀값은 제외한다.
set -euo pipefail
while IFS=' ' read -r mode key; do
  case "$key" in INFISICAL_*) continue ;; esac
  if [[ "$mode" == optional && -z "${!key+x}" ]]; then continue; fi
  printf '%s=%s\n' "$key" "${!key-}"
done < <(sed -nE -e 's/^([A-Z][A-Z0-9_]*)=.*/required \1/p' -e 's/^# ([A-Z][A-Z0-9_]*)=.*/optional \1/p' "${1:?env template required}")
