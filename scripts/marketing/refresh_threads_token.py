"""Threads의 긴 토큰을 갱신해 비밀값 저장소에 **덮어쓴다.**

역할/범위: 조립만 한다. 버티는지 판정하는 일은
`src/core/services/marketing/token_rotation.py`, 쓰는 일은 `scripts/infisical.py`가 한다.

## 왜 이것이 필요한가

Threads의 긴 토큰은 **60일이면 끊긴다.** 끊긴 날 달라지는 것은 그날의 발행 한 건이 실패하는
것뿐이고, 그 실패는 다른 실패와 똑같이 생겼다. 사람이 60일을 기억해서 손으로 바꾸는 일로 두면
언젠가 반드시 잊는다.

## 왜 값을 찍지 않는가

이 저장소는 공개이고 실행 기록도 공개다. 길이와 남은 일수만 적는다 — 그것으로 "들어갔는가"를
판단할 수 있고, 값은 판단에 필요 없다.

## 왜 실패하면 종료 코드로 말하는가

조용히 실패하면 60일 뒤에야 드러난다. 그때는 이미 발행이 멈춘 뒤다.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.console import force_utf8_output  # noqa: E402
from scripts.infisical import (  # noqa: E402
    Credentials,
    InfisicalError,
    fetch_secrets,
    login,
    store_secret,
)
from src.core.services.marketing.token_rotation import days_of, rotation_warning  # noqa: E402
from src.shared.config import get_settings  # noqa: E402

#: 토큰이 사는 이름. 읽는 쪽(`settings.py`)과 같은 글자여야 한다.
SECRET_NAME = "MARKETING_THREADS_ACCESS_TOKEN"

#: 갱신을 요청하는 자리. 이 호출이 **곧 갱신**이고, 응답이 새 토큰과 새 수명을 함께 준다.
REFRESH_URL = "https://graph.threads.net/refresh_access_token"

TIMEOUT_SECONDS = 20


def _refreshed(token: str) -> tuple[str, int]:
    query = urllib.parse.urlencode({"grant_type": "th_refresh_token", "access_token": token})
    request = urllib.request.Request(f"{REFRESH_URL}?{query}", method="GET")
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
        body = json.loads(response.read().decode("utf-8"))
    return str(body.get("access_token", "")), int(body.get("expires_in", 0))


def main() -> int:
    force_utf8_output()
    parser = argparse.ArgumentParser(description="Threads 긴 토큰을 갱신한다")
    parser.add_argument("--environment", default="prod")
    parser.add_argument(
        "--every-days",
        type=int,
        default=7,
        help="이 작업이 얼마마다 도는가. 갱신한 토큰이 그보다 짧으면 경고한다",
    )
    args = parser.parse_args()

    settings = get_settings()
    credentials = Credentials(
        project_id=settings.infisical_project_id,
        client_id=settings.infisical_client_id,
        client_secret=settings.infisical_client_secret,
    )
    if not credentials.configured:
        # **실패다, 건너뜀이 아니다.** 이 작업은 자격증명을 쓰려고만 존재한다 — 없는데 초록으로
        # 끝나면 "갱신이 돌고 있다"가 거짓이 되고, 그 거짓은 토큰이 끊기는 날 드러난다.
        print("[threads-token] 비밀값 저장소 자격이 없다", file=sys.stderr)
        return 2

    try:
        token = login(credentials)
        current = fetch_secrets(token, credentials.project_id, args.environment).get(
            SECRET_NAME, ""
        )
    except InfisicalError as error:
        print(f"[threads-token] {error}", file=sys.stderr)
        return 2

    if not current:
        # **건너뜀이다.** 아직 키를 넣지 않은 환경에서 이 작업이 빨갛게 뜨면, 그 빨강은 곧
        # 아무도 보지 않는 빨강이 된다.
        print(f"[threads-token] {SECRET_NAME}이 아직 없다 — 갱신할 것이 없다")
        return 0

    try:
        fresh, lifetime = _refreshed(current)
    except Exception as error:  # noqa: BLE001
        print(f"[threads-token] 플랫폼이 갱신을 거절했다: {type(error).__name__}", file=sys.stderr)
        return 1

    if not fresh:
        print("[threads-token] 응답에 새 토큰이 없다", file=sys.stderr)
        return 1

    try:
        store_secret(token, credentials.project_id, args.environment, SECRET_NAME, fresh)
    except InfisicalError as error:
        print(f"[threads-token] 저장하지 못했다: {error}", file=sys.stderr)
        return 1

    print(f"[threads-token] 갱신했다 — 길이 {len(fresh)}, 남은 수명 {days_of(lifetime)}일")
    warning = rotation_warning(lifetime, every_days=args.every_days)
    if warning:
        print(f"[threads-token] 경고: {warning}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
