"""
관계형 저장소 연결 — 엔진과 세션을 만드는 단일 지점.

역할/범위: 접속 문자열을 어디서 읽는지와 "값이 없을 때 어떻게 되는지"를 여기서만 정한다.
다른 모듈은 접속 문자열을 직접 읽지 않는다.

## 값이 없을 때의 규칙

`DATABASE_URL`이 비어 있으면 **이 경로 전체가 꺼진 것**으로 본다. 앱은 기존 경로로 그대로 뜨고,
관계형 저장소가 필요한 테스트와 CI 단계는 실패가 아니라 건너뛴다(`is_configured()`).

다만 "꺼져 있다"와 "설정이 없는데도 쓰려 한다"는 다르다. 후자는 조용히 넘어가면 안 된다 —
아무것도 저장되지 않았는데 성공한 것처럼 보이기 때문이다. 그래서 `get_engine()`은 값이 없으면
무엇을 어떻게 채워야 하는지까지 적어서 **즉시 실패**한다.
"""

import time
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from typing import Any, Final

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from src.shared.config import get_settings
from src.shared.observability import trail

# 무료 인스턴스는 동시 접속 수가 넉넉하지 않다. 커넥션을 오래 붙잡지 않도록 작게 잡고,
# 끊긴 커넥션을 재사용해 첫 질의가 실패하는 것을 막는다(`pool_pre_ping`).
_POOL_SIZE = 5
_MAX_OVERFLOW = 2

#: 커넥션을 몇 초 뒤에 **버리고 새로 맺는가**.
#:
#: 이 값이 없으면(SQLAlchemy 기본값 -1) 커넥션을 영원히 붙잡는다. 그런데 사이에 있는 연결
#: 풀러는 제 기준으로 **먼저 끊는다** — pgbouncer의 `server_idle_timeout`은 기본 600초,
#: `server_lifetime`은 3600초이고, 설정을 다시 읽거나 자동 생성된 데이터베이스가 만료되면
#: 그 자리에서 클라이언트를 끊는다. 그때 풀러가 보내는 말이 `FATAL 08P01: database removed`다.
#:
#: 끊긴 커넥션은 우리 풀에 **살아 있는 것처럼 남아 있고**, 그것을 집은 사용자 요청이 500을
#: 받는다. 실제로 2026-12-10 오후에 그렇게 났고, 알림은 DB가 사라진 것처럼 읽혔다.
#:
#: 그래서 풀러의 가장 짧은 기준보다 넉넉히 아래로 둔다. 이 값을 올릴 때는 풀러의
#: `server_idle_timeout`을 먼저 확인할 것 — 그보다 크면 이 설정은 아무 일도 하지 않는다.
_POOL_RECYCLE_SECONDS = 240

#: 걸음에 적는 질의문의 길이.
STATEMENT_LIMIT: Final = 200


def is_configured() -> bool:
    """관계형 저장소를 쓸 수 있는 상태인가 — 테스트와 CI가 건너뛸지 판단하는 기준."""
    return bool(get_settings().database_url.strip())


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    """엔진 하나를 만들어 재사용한다. 설정이 없으면 즉시 실패한다(모듈 docstring 참고)."""
    url = get_settings().database_url.strip()
    if not url:
        raise RuntimeError(
            "DATABASE_URL이 비어 있어 관계형 저장소에 접속할 수 없다 — "
            "저장소 루트 .env(배포 서버에서는 컨테이너 환경변수)에 접속 문자열을 넣을 것. "
            "형식과 예시는 .env.example 참고. "
            "이 경로를 쓰지 않을 생각이라면 호출 전에 is_configured()로 먼저 확인할 것."
        )
    # psycopg 3을 쓴다. `postgres://`로 시작하는 문자열도 흔히 쓰이므로 둘 다 받아준다 —
    # 드라이버를 명시하지 않으면 SQLAlchemy가 psycopg2를 찾다가 실패한다.
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            url = "postgresql+psycopg://" + url[len(prefix) :]
            break
    # `pool_pre_ping`과 `pool_recycle`은 **둘 다** 필요하다. 미리 찔러보기는 꺼낼 때 한 번
    # 보는 것이어서 이미 끊긴 커넥션을 조용히 바꿔 주지만, 꺼낸 **뒤에** 끊기면 막지 못한다.
    # 재활용은 애초에 풀러가 끊을 만큼 오래 붙잡지 않게 해 그 창을 좁힌다.
    engine = create_engine(
        url,
        pool_size=_POOL_SIZE,
        max_overflow=_MAX_OVERFLOW,
        pool_pre_ping=True,
        pool_recycle=_POOL_RECYCLE_SECONDS,
        future=True,
    )
    _leave_trail(engine)
    return engine


def _leave_trail(engine: Engine) -> None:
    """질의문의 앞부분을 요청이 지나온 길에 남긴다. 값은 자리표시자로 따로 넘어가므로 질의문에 없다.
    실패한 질의도 남긴다 — 찾는 것이 바로 그것이다."""

    def leave(context: Any, statement: str, level: str) -> None:
        if begun := getattr(context, "_trail_started", None):
            elapsed = (time.perf_counter() - begun[1]) * 1000
            name = " ".join(statement.split())[:STATEMENT_LIMIT]
            trail.add(trail.Step("db", name, begun[0], elapsed, level, {"store": "postgresql"}))

    @event.listens_for(engine, "before_cursor_execute")
    def started(_conn, _cursor, _statement, _parameters, context, _many):  # noqa: ANN001, ANN202
        if context is not None:
            context._trail_started = (time.time(), time.perf_counter())

    @event.listens_for(engine, "after_cursor_execute")
    def finished(_conn, _cursor, statement, _parameters, context, _many):  # noqa: ANN001, ANN202
        leave(context, statement, "info")

    @event.listens_for(engine, "handle_error")
    def failed(caught):  # noqa: ANN001, ANN202
        leave(caught.execution_context, caught.statement or "", "error")


@lru_cache(maxsize=1)
def _get_session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


@contextmanager
def session_scope() -> Iterator[Session]:
    """한 작업 단위를 감싼다 — 끝나면 커밋하고, 예외가 나면 되돌린다.

    호출부가 커밋을 잊어 아무것도 저장되지 않는 일을 막기 위해 여기서 한 번에 책임진다.
    """
    session = _get_session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def reset_engine_cache() -> None:
    """설정을 바꾼 뒤 엔진을 다시 만들게 한다 — 테스트가 쓰는 통로다."""
    get_engine.cache_clear()
    _get_session_factory.cache_clear()
