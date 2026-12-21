"""마케팅 발행이 **지금 켜질 수 있는 상태인가** — 무엇이 들어왔고 무엇이 비었는지 말한다.

실행법:
    cd <저장소 루트>
    python scripts/report_marketing_ready.py

**값을 찍지 않는다.** 있는지 없는지만 말한다 — 이 출력은 알림이나 CI 로그로 흘러갈 수 있고,
그 자리에 토큰이 남으면 지울 수 없다.

종료 코드는 언제나 0이다. 키가 비어 있는 것은 **고장이 아니라 지금의 정상**이고(사람이 플랫폼
콘솔에서 하나씩 받아 온다).

이름이 `check_`가 아닌 이유: 이 저장소에서 `scripts/check_*.py`는 **관문**이고, 관문은 위반을
stderr에 찍고 1로 끝내야 한다(`tests/unit/test_checker_cli_contract.py`가 그 계약을 지킨다).
이 파일은 아무것도 판정하지 않으므로 그 계약을 지킬 수 없다 — 계약에 예외를 만드는 대신 관문이
아닌 것은 관문의 이름을 쓰지 않는다.
"""

import sys
from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

import tomllib  # noqa: E402

from scripts.env_file import load_env_file  # noqa: E402
from src.shared.config import get_settings  # noqa: E402
from src.shared.config.readiness import shape_problem  # noqa: E402

#: 플랫폼마다 올리는 데 **반드시 있어야 하는** 설정 이름. 짝이 하나라도 비면 그 플랫폼은
#: 올리지 않는다(구현의 `has_credentials()`와 같은 규칙 — 그 일치는 아래 시험이 지킨다).
REQUIRED: dict[str, tuple[str, ...]] = {
    "threads": ("marketing_threads_access_token", "marketing_threads_user_id"),
    "instagram": ("marketing_instagram_access_token", "marketing_instagram_account_id"),
    "linkedin": ("marketing_linkedin_access_token", "marketing_linkedin_author_urn"),
    "x": (
        "marketing_x_api_key",
        "marketing_x_api_secret",
        "marketing_x_access_token",
        "marketing_x_access_secret",
    ),
}

#: 플랫폼에 속하지 않지만 회차의 품질을 바꾸는 값.
HELPFUL: dict[str, str] = {
    "marketing_google_ai_api_key": "한 줄 요약을 모델이 쓴다. 없으면 원문 요약을 그대로 쓴다",
    "automation_webhook_url": "자동화 내역을 받을 자리. 비면 실패 알림 주소를 쓴다",
}


def main() -> int:
    load_env_file()
    settings = get_settings()
    declared = tomllib.loads((CRAWLING_ROOT / "marketing" / "platforms.toml").read_text("utf-8"))

    print("[report_marketing_ready] 플랫폼별 키 상태 (값은 찍지 않는다)")
    ready_names = []
    for name, keys in REQUIRED.items():
        missing = [key for key in keys if not str(getattr(settings, key, "") or "").strip()]
        misshapen = [
            f"{key}: {why}"
            for key in keys
            if (why := shape_problem(key, str(getattr(settings, key, "") or "").strip()))
        ]
        entry = declared["platforms"].get(name, {})
        if missing:
            blocked = entry.get("blocked_by") or ""
            tail = f" · 사람이 먼저 할 일: {blocked}" if blocked else ""
            print(f"  - {name}: 아직 아니다 — {len(missing)}개 비었다 ({', '.join(missing)}){tail}")
        elif misshapen:
            print(f"  - {name}: 아직 아니다 — 값의 모양이 틀렸다 ({'; '.join(misshapen)})")
        else:
            ready_names.append(name)
            print(f"  - {name}: 키가 다 들어왔다")

    print("[report_marketing_ready] 거드는 값")
    for key, why in HELPFUL.items():
        state = "있다" if str(getattr(settings, key, "") or "").strip() else "비었다"
        print(f"  - {key}: {state} — {why}")

    brake = settings.marketing_dry_run
    print(
        f"[report_marketing_ready] 전체 브레이크(MARKETING_DRY_RUN): {'걸려 있다' if brake else '풀렸다'}"
    )

    if not ready_names:
        print(
            "[report_marketing_ready] 지금 올라가는 곳: 없다. "
            "키를 비밀값 저장소에 넣으면 그 플랫폼부터 켜진다"
        )
    elif brake:
        print(
            f"[report_marketing_ready] 키는 준비됐다({', '.join(ready_names)}). "
            "남은 일은 MARKETING_DRY_RUN=false 하나다"
        )
    else:
        print(f"[report_marketing_ready] 지금 올라가는 곳: {', '.join(ready_names)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
