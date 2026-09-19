# .claude/ — Claude Code 훅 설정

> 버전: 1.0 · 최종 갱신: 2026-09-20
> 역할/범위: 이 디렉토리의 `settings.json`이 정의하는, 이 저장소에서 Claude Code로 작업할 때
> 자동으로 도는 훅 2개가 각각 언제 어떻게 발동하는지를 적는다.

## 1) 커밋 후 자동 리뷰봇 (PostToolUse, agent 훅)

`git commit`으로 시작하는 Bash 명령이 끝나면, 방금 만든 커밋의 diff를 자동으로 리뷰하는
서브에이전트가 뜬다. 코드-문서 모순/실수/깨진 링크 등을 발견하면 **즉시 고치고 테스트를
재검증한 뒤 새 커밋+push까지** 자동으로 한다(문제 없으면 조용히 종료).

**알려진 한계**: 훅의 `if` 조건(`Bash(git commit*)`)은 명령 문자열이 정확히 `git commit`으로
*시작할 때만* 매칭된다(접두사 매칭). `git add . && git commit -m "..."`처럼 다른 명령과
`&&`로 묶어서 실행하면 매칭되지 않아 훅이 발동하지 않는다 — 이 훅이 확실히 걸리게 하려면
`git commit`을 별도의 Bash 호출로 실행한다.

## 2) 배포 후 Notion 갱신 리마인더 (PostToolUse, command 훅)

`scripts/gcp_deploy.sh`가 포함된 Bash 명령이 끝나면(`&&`로 묶여 있어도 문자열에
`gcp_deploy.sh`만 포함되면 매칭됨 — `.claude/hooks/notion_reminder.py`가 부분 문자열로 직접
검사), Notion 접속정보 페이지를 갱신하라는 리마인더가 세션 컨텍스트에 주입된다. 실제 갱신은
라이브 세션에서 Notion 커넥터(`mcp__claude_ai_Notion__*`)로 수행한다 — 이 페이지가 아직
커넥터에 공유(Share)돼 있지 않다면 사용자에게 공유를 요청한 뒤 진행한다.

Notion 페이지: https://app.notion.com/p/3cb127a58b2180c0ac2cf2cbce214493

## 참고

- `jq`가 이 환경(Windows Git Bash)에 없어서, 훅 명령은 jq 대신 `python`으로 구현했다
  (`.claude/hooks/notion_reminder.py`). 프로젝트가 이미 Python 기반이라 별도 의존성 추가 없음.
- 훅을 처음 추가한 직후에는 Claude Code의 설정 워처가 `.claude/`를 아직 감시하고 있지 않을 수
  있다 — 훅이 안 도는 것 같으면 `/hooks`를 한 번 열거나 세션을 재시작한다.
