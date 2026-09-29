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

from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from src.shared.config import get_settings

# 무료 인스턴스는 동시 접속 수가 넉넉하지 않다. 커넥션을 오래 붙잡지 않도록 작게 잡고,
# 끊긴 커넥션을 재사용해 첫 질의가 실패하는 것을 막는다(`pool_pre_ping`).
_POOL_SIZE = 5
_MAX_OVERFLOW = 2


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
    return create_engine(
        url, pool_size=_POOL_SIZE, max_overflow=_MAX_OVERFLOW, pool_pre_ping=True, future=True
    )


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
