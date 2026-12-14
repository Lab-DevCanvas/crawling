"""저장소 연결이 끊긴 것을 **알아보는 자리**.

## 왜 이것이 따로 있는가

2026-12-10 오후, 알림에 `OperationalError ← ProtocolViolation / 메시지: database removed`가
왔다. DB는 살아 있었다. 그 말은 우리 DB가 한 것이 아니라 사이에 있는 **연결 풀러**가 한
것이다 — pgbouncer는 설정을 다시 읽거나 자동 생성된 데이터베이스가 만료될 때 클라이언트를
끊으면서 `FATAL`과 SQLSTATE `08P01`을 보낸다. psycopg는 그 코드를 `ProtocolViolation`으로
올리고, SQLAlchemy가 `OperationalError`로 감싼다.

읽는 사람에게 이것은 "DB가 사라졌다"로 읽히지만 실제로는 **커넥션 하나가 죽은 것**이고, 손쓸
일이 없는 경우가 대부분이다. 그래서 두 가지가 필요하다: 그런 고장을 알아보는 것(이 파일)과,
알아본 뒤에 다르게 다루는 것(`src/api/errors/handlers.py` — 503과 낮은 등급).

## 왜 SQLAlchemy를 import하지 않는가

이 판단이 필요한 곳은 `src/api/errors/`이고, 그 폴더는 `src.infra`를 import할 수 없다(계층
규칙, `scripts/checks/layer_imports.py`). 그래서 **예외가 스스로 들고 있는 값만** 본다 —
드라이버와 ORM이 무엇인지 몰라도 되고, 둘을 바꿔도 이 파일은 그대로다.
"""

from __future__ import annotations

from src.shared.errors.base import ServiceUnavailableError

#: 커넥션이 더 쓸 수 없게 된 상태를 뜻하는 SQLSTATE들.
#:
#: 앞 두 글자가 `08`인 것은 표준이 정한 "연결 예외" 전체다 — 그 커넥션은 이미 쓸 수 없고,
#: 무엇이 끊었는지(서버·풀러·중간 장비)는 코드가 가르지 않는다. 뒤의 셋은 서버가 내려가는
#: 중이거나 아직 받을 수 없다는 뜻이다.
CONNECTION_LOST_SQLSTATES: frozenset[str] = frozenset(
    {
        "08000",  # connection_exception
        "08001",  # sqlclient_unable_to_establish_sqlconnection
        "08003",  # connection_does_not_exist
        "08004",  # sqlserver_rejected_establishment_of_sqlconnection
        "08006",  # connection_failure
        "08P01",  # protocol_violation — 풀러의 `database removed`가 이것이다
        "57P01",  # admin_shutdown
        "57P02",  # crash_shutdown
        "57P03",  # cannot_connect_now
    }
)

#: 커넥션이 끊겼지만 **그 작업이 반영됐는지 알 수 없는** 상태.
#:
#: 커밋을 보낸 뒤 응답을 받기 전에 끊기면 서버가 반영했는지 아닌지 아무도 모른다. 위 집합과
#: 따로 두는 이유: 나머지는 "다시 해도 된다"지만 이것은 **다시 하면 두 번 될 수 있다.**
#: 지금 이 저장소는 요청을 자동으로 다시 돌리지 않으므로 둘의 처리는 같지만, 재시도를 넣는
#: 사람이 이 구분을 모르면 중복이 생긴다.
IN_DOUBT_SQLSTATE = "08007"  # transaction_resolution_unknown


def sqlstate_of(error: object) -> str:
    """예외가 들고 있는 SQLSTATE — 없으면 빈 글자.

    psycopg는 `sqlstate`에, 다른 드라이버는 `pgcode`에 둔다. 둘 다 없으면 이 예외는 서버가
    보낸 것이 아니다.
    """
    for name in ("sqlstate", "pgcode"):
        found = getattr(error, name, None)
        if isinstance(found, str) and found:
            return found
    return ""


def _chain(error: BaseException) -> list[BaseException]:
    """`raise ... from ...`과 처리 중 발생한 예외까지 — 가까운 것부터.

    `__context__`도 따라가는 이유: `from`을 적지 않고 다시 올린 예외가 흔하고, 그때 원인은
    거기에만 있다.
    """
    chain: list[BaseException] = []
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        chain.append(current)
        current = current.__cause__ or current.__context__
    return chain


def connection_was_lost(error: BaseException) -> bool:
    """이 고장이 **커넥션이 죽은 것**인가.

    사슬 전체를 본다 — 겉의 예외는 보통 ORM의 감싸기이고, SQLSTATE는 드라이버가 올린 안쪽
    예외만 들고 있다.

    `connection_invalidated`도 함께 보는 이유: 풀이 커넥션을 죽은 것으로 표시했다면, 그것이
    바로 이 질문의 답이다. SQLAlchemy가 그 값을 붙이는데, 여기서는 이름만 보고 읽는다.
    """
    for one in _chain(error):
        if getattr(one, "connection_invalidated", False) is True:
            return True
        state = sqlstate_of(one)
        if state in CONNECTION_LOST_SQLSTATES or state == IN_DOUBT_SQLSTATE:
            return True
    return False


class StorageUnavailableError(ServiceUnavailableError):
    """저장소에 닿지 못했다 — 잠시 뒤 다시 하면 될 일(503).

    500과 가르는 이유: 500은 "우리 코드가 틀렸다"는 뜻이고, 부르는 쪽은 다시 시도해도
    소용없다고 읽는다. 커넥션이 죽은 것은 그 반대다 — **다시 하면 된다.** 그 사실을
    `Retry-After`로 적어 보낸다.
    """

    http_status = 503
    code = "STORAGE_UNAVAILABLE"


#: `Retry-After`에 적는 초.
#:
#: 풀의 커넥션 하나가 죽은 경우, 다음 요청은 `pool_pre_ping`이 죽은 것을 버리고 새로 맺는다 —
#: 사람이 체감할 틈이 아니다. 풀러나 서버가 내려가는 중이라면 몇 초로는 모자라지만, 그때는
#: 부르는 쪽이 이 값을 보고 한 번 더 시도하다 그치는 쪽이 낫다(무한히 매달리지 않는다).
RETRY_AFTER_SECONDS = 5
