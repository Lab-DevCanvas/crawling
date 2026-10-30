"""
실제 서버를 띄우고 **FE SDK로** 로그인을 끝에서 끝까지 돌려 본다 — 손으로 부르는 예행연습.

사용법:
    python tests/rehearsal/rehearse_fe_login.py

## 왜 이것이 따로 있는가

자동 검사가 고정하는 것은 "서버가 이렇게 답한다"다. 여기서 보려는 것은 다른 질문이다 —
**프런트가 이 SDK만 들고 로그인을 끝낼 수 있는가.** 그 답은 서버 응답이 맞는 것과 별개로
갈린다: SDK가 쿠키로 선 세션을 못 알아보거나, 토큰을 붙이는 자리가 어긋나거나, 되살리기가
저장소만 보면 **서버는 전부 정답을 주는데 화면은 로그아웃 상태로 남는다.**

CI에 넣지 않는 이유: 이 예행연습은 빌드된 SDK와 Node를 요구하고, 묻는 것이 "기동이 되는가"다.
같은 사실 중 결정적으로 판정되는 것들은 이미 자동 검사가 들고 있다(쿠키 속성, 교차 출처 거절,
HTTPS 제약, 되살리기 동작). 여기서 깨지면 그 자동 검사가 모자랐다는 뜻이고, 그때 할 일은 이
파일을 고치는 것이 아니라 **그쪽에 사실을 하나 더 세우는 것**이다.

파일 이름이 `test_`로 시작하지 않는 것은 그래서다 — 자동 수집에 걸리지 않는다.

## 무엇을 대역으로 두는가

바깥 경계 둘만 바꾼다.

| 대역 | 왜 |
|---|---|
| 저장소 | 이 기계의 `.env`는 **운영 Atlas**를 가리킨다. 거기에 예행연습 계정을 만들 수 없다 |
| 제공자 | 구글에 실제로 다녀오려면 사람이 브라우저에서 동의를 눌러야 한다 |

나머지는 전부 실물이다 — 실제 HTTP, 실제 미들웨어(교차 출처 판정 포함), 실제 쿠키 설정, 실제
토큰 서명, 그리고 실제로 빌드된 SDK.

## 쿠키를 다른 출처로 보내는 설정은 켜지 않는다

그 설정은 `SameSite=None; Secure`로 쿠키를 심고, `Secure` 쿠키는 평문으로 전송되지 않는다. 이
예행연습은 평문으로 돌므로 켜면 로그인은 성공하고 쿠키도 심어지는데 **그 뒤 모든 요청이 401이
된다.** 그 제약은 사람이 다시 확인할 것이 아니므로 자동 검사가 들고 있다.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from scripts.console import force_utf8_output  # noqa: E402

#: 이 예행연습에서만 쓰는 값들. 서명 비밀값이 실제 값과 같으면 여기서 만든 토큰이 운영에서도
#: 통한다 — 그래서 일부러 다른 값을 쓴다.
JWT_SECRET = "rehearsal-secret-not-used-anywhere-else"
CLIENT_ID = "rehearsal-client-id.apps.googleusercontent.com"
FRONT_ORIGIN = "https://front.rehearsal.invalid"
EMAIL = "rehearsal@example.com"

#: 가짜 제공자가 증명을 읽는 방식. 실제 구현은 이 값을 제공자에게서 받는다.
CREDENTIAL = f"fake-credential-for:{EMAIL}"


def free_port() -> int:
    """지금 비어 있는 포트를 고른다. 고정 포트를 쓰면 이미 쓰는 사람과 부딪친다."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def configure_environment(port: int) -> None:
    """서버가 읽을 설정을 **import 전에** 정한다.

    순서가 중요하다: 설정은 한 번 읽어 캐시되므로, 앱을 먼저 들이면 이 값들이 반영되지 않는다.
    """
    os.environ["JWT_SECRET"] = JWT_SECRET
    os.environ["GOOGLE_OAUTH_CLIENT_ID"] = CLIENT_ID
    os.environ["GOOGLE_OAUTH_CLIENT_SECRET"] = "rehearsal-secret"
    os.environ["GOOGLE_OAUTH_REDIRECT_URI"] = f"http://127.0.0.1:{port}/auth/google/callback"
    os.environ["OAUTH_SUCCESS_REDIRECT"] = f"{FRONT_ORIGIN}/signed-in"
    # 평문이라 켜지 않는다 — 머리말 참고.
    os.environ["OAUTH_COOKIE_CROSS_SITE"] = "false"
    # 출처를 **명시**한다. `*`로 두면 자격증명이 허용되지 않고, 교차 출처 쓰기도 거절된다.
    os.environ["CORS_ALLOW_ORIGINS"] = f'["{FRONT_ORIGIN}"]'
    os.environ["OPERATOR_EMAILS"] = EMAIL


def wire_doubles(port: int):
    """저장소와 제공자만 대역으로 바꾼 앱을 돌려준다."""
    import httpx
    import mongomock

    from src.api import deps
    from src.api.main import app
    from src.core.services.account.login import LoginService
    from src.infra import db as db_module
    from src.infra.auth.jwt_codec import JwtCodec
    from src.infra.auth.oauth_code import (
        CodeExchangeConfig,
        GoogleAuthorizationCodeExchange,
    )
    from src.infra.auth.session_store_mongo import MongoSessionStore
    from src.shared.config import get_settings
    from tests.unit.conftest import FakeAccounts, FakeProvider

    database = mongomock.MongoClient()["taco_infocroll_rehearsal"]
    accounts = FakeAccounts()

    # 패치하기 **전에** 원래 함수를 붙잡는다 — 재정의의 키가 그 함수 객체다. 패치한 뒤에 읽으면
    # 람다를 키로 등록해 재정의가 걸리지 않는다.
    original_get_db = db_module.get_db
    db_module.get_db = lambda: database  # type: ignore[assignment]
    import src.api.main as main_module

    main_module.get_db = lambda: database  # type: ignore[assignment]

    def login_service() -> LoginService:
        return LoginService(
            providers=[FakeProvider()],
            accounts=accounts,
            sessions=MongoSessionStore(database, clock=deps._now),
            tokens=JwtCodec(JWT_SECRET),
            now=deps._now,
            new_id=deps._new_id,
            operator_emails=[EMAIL],
        )

    def exchange() -> GoogleAuthorizationCodeExchange:
        """전송만 바꾼다. 교환 전체를 가짜로 만들면 실제 구현의 판정이 확인 밖으로 나간다."""
        settings = get_settings()

        def handle(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"id_token": CREDENTIAL})

        return GoogleAuthorizationCodeExchange(
            CodeExchangeConfig(
                client_id=settings.google_oauth_client_id,
                client_secret=settings.google_oauth_client_secret,
                redirect_uri=settings.google_oauth_redirect_uri,
                authorize_url=settings.google_oauth_authorize_url,
                token_url=settings.google_oauth_token_url,
            ),
            transport=httpx.MockTransport(handle),
        )

    app.dependency_overrides[original_get_db] = lambda: database
    app.dependency_overrides[deps.get_login_service] = login_service
    app.dependency_overrides[deps.get_account_repository] = lambda: accounts
    app.dependency_overrides[deps.get_code_exchange] = exchange
    return app


def serve(app, port: int) -> threading.Thread:
    """서버를 별도 스레드에서 띄운다 — SDK는 다른 프로세스에서 실제 HTTP로 부른다."""
    import uvicorn

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    thread.server = server  # type: ignore[attr-defined]
    return thread


def wait_until_up(port: int, attempts: int = 60) -> bool:
    import httpx

    for _ in range(attempts):
        try:
            if httpx.get(f"http://127.0.0.1:{port}/health", timeout=1).status_code == 200:
                return True
        except Exception:  # noqa: BLE001 — 아직 안 떴다는 뜻이다
            pass
        time.sleep(0.5)
    return False


def build_sdk() -> bool:
    """SDK를 빌드한다 — 예행연습은 **빌드된 결과물**을 쓴다.

    소스를 직접 읽지 않는 이유: 프런트가 받는 것은 빌드 결과물이고, 빌드가 깨져 있으면 소스가
    맞아도 프런트는 못 쓴다.
    """
    completed = subprocess.run(
        ["npm", "run", "build"], cwd=REPO / "sdk", shell=sys.platform == "win32"
    )
    return completed.returncode == 0


def main() -> int:
    force_utf8_output()

    port = free_port()
    configure_environment(port)

    print("[1/4] SDK 빌드")
    if not build_sdk():
        print("  실패 — SDK가 빌드되지 않으면 프런트는 이것을 쓸 수 없다")
        return 1

    print("[2/4] 서버 기동 (저장소와 제공자만 대역)")
    app = wire_doubles(port)
    thread = serve(app, port)
    if not wait_until_up(port):
        print("  실패 — 서버가 응답하지 않는다")
        return 1
    print(f"  http://127.0.0.1:{port}")

    print("[3/4] FE SDK로 로그인 예행연습")
    completed = subprocess.run(
        [
            "node",
            str(Path(__file__).with_name("fe_login.mjs")),
            f"http://127.0.0.1:{port}",
            FRONT_ORIGIN,
            CREDENTIAL,
            EMAIL,
        ],
        cwd=REPO,
        shell=sys.platform == "win32",
    )

    print("[4/4] 서버 종료")
    thread.server.should_exit = True  # type: ignore[attr-defined]
    thread.join(timeout=10)

    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main())
