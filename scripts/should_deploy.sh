#!/usr/bin/env bash
# 실행: bash scripts/should_deploy.sh <CI 커밋> <실행 중인 컨테이너 커밋>...
# 실제 실행 리비전과 Git 변경 경로로 배포 여부를 판단한다. 네트워크·환경변수 조회는 호출자가 담당한다.
set -euo pipefail
if [ "$#" -lt 2 ] || [[ ! "$1" =~ ^[0-9a-f]{40}$ ]]; then
  echo 'CI 커밋과 실행 리비전이 필요합니다.' >&2
  exit 1
fi
target="$1"
shift
git cat-file -e "$target^{commit}"
needed=false
stale=false
for deployed in "$@"; do
  if [[ ! "$deployed" =~ ^[0-9a-f]{40}$ ]] || ! git cat-file -e "$deployed^{commit}" 2>/dev/null; then
    needed=true
    continue
  fi
  if [ "$target" = "$deployed" ]; then continue; fi
  if git merge-base --is-ancestor "$target" "$deployed"; then
    stale=true
    continue
  fi
  if ! git merge-base --is-ancestor "$deployed" "$target"; then
    echo '실행 리비전과 CI 커밋의 이력이 갈라졌습니다. 자동 배포를 중단합니다.' >&2
    exit 1
  fi
  files=$(git diff --name-only "$deployed" "$target")
  # `pipelines/`가 목록에 있는 이유: 그 안의 변형 선언이 **이미지에 들어가고 API가 기동 시
  # 읽는다.** 빠뜨리면
  # 선언만 바꾼 커밋이 배포되지 않고, 서버는 옛 조합으로 계속 돈다 — 저장소가 말하는 것과
  # 실제로 도는 것이 갈리는 바로 그 상태다.
  #
  # `deploy/rag-maintenance/`가 목록에 있는 이유: 그 설정이 색인 기계의 유지보수 동작을 정한다.
  #
  # `marketing/`이 목록에 있는 이유는 `pipelines/`와 같다 — 글 틀과 플랫폼 선언이 **이미지에
  # 들어가고 회차가 그것을 읽는다.** 빠뜨렸던 동안 "문구만 바꾸면 다음 회차부터 반영된다"는
  # 약속이 성립하지 않았다: 틀을 고친 커밋이 배포를 일으키지 않아 서버는 옛 문구로 계속 돌았다.
  #
  # `deploy/repair/`가 목록에 있는 이유: 고리 이미지와 작업 복사본을 배포가 준비한다.
  if grep -Eq '^(src/|scripts/|cron/|pipelines/|marketing/|deploy/rag-maintenance/|deploy/repair/|requirements(-dev)?\.txt$|Dockerfile$|\.env\.example$|docker-compose\.rag-gcp\.yml$|\.github/workflows/deploy-gcp\.yml$)' <<< "$files"; then
    needed=true
  fi
done
if [ "$stale" = true ]; then
  echo '더 최신 커밋이 실행 중이므로 과거 CI의 자동 배포를 건너뜁니다.' >&2
  echo 'deploy=false'
else
  echo "deploy=$needed"
fi
