#!/usr/bin/env python3
"""PostToolUse(Bash) 훅 — scripts/gcp_deploy.sh 실행 직후 Notion 접속정보 페이지 갱신을 리마인드한다.

.claude/settings.json의 PostToolUse(Bash) 훅에서 호출된다. stdin으로 훅 입력 JSON을 받아
tool_input.command에 "gcp_deploy.sh"가 포함돼 있을 때만 hookSpecificOutput.additionalContext로
리마인더를 세션 컨텍스트에 주입한다. 그 외에는 아무 출력도 하지 않는다(no-op).
"""
import json
import sys

NOTION_PAGE_URL = "https://app.notion.com/p/3cb127a58b2180c0ac2cf2cbce214493"


def main() -> None:
    # Windows 콘솔이 GBK 등 non-UTF-8 코드페이지일 수 있어 한글 출력 시 UnicodeEncodeError가 난다 —
    # 훅은 항상 UTF-8로 stdout을 쓰도록 명시적으로 재설정한다.
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    try:
        data = json.load(sys.stdin)
    except Exception:
        return

    command = (data.get("tool_input") or {}).get("command", "") or ""
    if "gcp_deploy.sh" not in command:
        return

    message = (
        "[리마인더] scripts/gcp_deploy.sh 실행이 감지됐다. 배포 결과(외부 IP, API URL 등)가 "
        f"바뀌었으면 Notion 접속정보 페이지({NOTION_PAGE_URL})를 Notion 커넥터로 갱신해라. "
        "페이지가 아직 커넥터에 공유되어 있지 않다면 사용자에게 공유를 요청해라."
    )
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PostToolUse",
            "additionalContext": message,
        }
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
