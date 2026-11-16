#!/usr/bin/env bash
# RAG 기계의 env 파일 렌더러. 실행: bash scripts/render_rag_env.sh deploy/rag-gcp/env.keys > 보호된-env-파일
#
# 선언한 키만 환경에서 뽑아 출력한다. 메인 기계의 렌더러(`render_deploy_env.sh`)와 다른 점은
# **필수 키가 비어 있으면 실패한다**는 것이다. 그 기계는 값이 없어도 기존 설정으로 도는 쪽이
# 맞지만, 여기서 만든 파일은 서버의 기존 설정보다 **우선하는** 파일이라 빈 값이 섞이면 멀쩡한
# 설정을 빈 값으로 덮는다 — 그 실패는 배포가 끝난 뒤 검색이 죽는 모습으로만 드러난다.
set -euo pipefail
TEMPLATE="${1:?key declaration required}"
missing=()
while IFS=' ' read -r mode key; do
  case "$key" in INFISICAL_*) continue ;; esac
  if [[ "$mode" == optional ]]; then
    if [[ -n "${!key:-}" ]]; then printf '%s=%s\n' "$key" "${!key}"; fi
    continue
  fi
  if [[ -z "${!key:-}" ]]; then missing+=("$key"); continue; fi
  printf '%s=%s\n' "$key" "${!key}"
done < <(sed -nE -e 's/^([A-Z][A-Z0-9_]*)=.*/required \1/p' -e 's/^# ([A-Z][A-Z0-9_]*)=.*/optional \1/p' "$TEMPLATE")
if [[ ${#missing[@]} -gt 0 ]]; then
  printf 'RAG 기계에 필요한 비밀값이 없습니다: %s\n' "${missing[*]}" >&2
  printf '비밀값 저장소에 그 키를 넣은 뒤 다시 배포하십시오(%s가 선언을 갖습니다).\n' "$TEMPLATE" >&2
  exit 1
fi
