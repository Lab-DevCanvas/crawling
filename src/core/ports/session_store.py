"""로그인 세션을 두는 Port.

역할/범위: 도메인은 "세션을 만들고, 살아 있는지 보고, 끊는다"만 알고 어느 저장소인지 모른다.
지금 구현은 문서 저장소의 만료 인덱스를 쓰지만, 전용 저장소로 바꾸려면 구현만 갈아끼운다.

## 왜 저장소에 두는가

세션을 두지 않으면 토큰이 만료될 때까지 아무것도 끊을 수 없다. 로그아웃도 다른 기기 차단도
"다음 만료까지 기다리세요"가 된다. 매 요청 조회 비용을 지불하는 대신 즉시 효력을 얻는다.

## 만료를 저장소가 치우게 한다

`expires_at`을 넘겨 저장소가 알아서 지우게 한다 — 우리가 치우는 배치를 두면 그 배치가 멈춘 것을
아무도 모르는 동안 만료된 세션이 계속 통과한다.
"""

from datetime import datetime
from typing import Protocol

from src.core.types.account.models import Session


class SessionStorePort(Protocol):
    """세션의 수명을 관리한다."""

    async def create(self, session: Session) -> None: ...

    async def is_active(self, account_id: str, session_id: str) -> bool:
        """지금 유효한 세션인지.

        계정 식별자를 함께 받는 이유: 세션 식별자만으로 찾으면 다른 계정의 세션 식별자를 넣어도
        조회가 성립한다. 둘이 맞아야 통과하게 해 그 경로를 막는다.
        """
        ...

    async def revoke(self, account_id: str, session_id: str) -> None:
        """하나를 끊는다(로그아웃). 없는 세션을 끊어도 오류가 아니다 — 결과가 같다."""
        ...

    async def revoke_all(self, account_id: str) -> int:
        """그 계정의 모든 세션을 끊고 끊은 수를 돌려준다.

        다른 기기 차단과, 탈취가 의심될 때 쓴다. 끊은 수를 돌려주는 이유: 운영자가 "실제로 몇 개가
        끊겼는지" 알 수 있어야 한다.
        """
        ...

    async def touch(self, account_id: str, session_id: str, *, expires_at: datetime) -> None:
        """세션 수명을 늘린다(갱신 시).

        갱신할 때마다 세션을 새로 만들지 않는 이유: 그러면 "이 기기의 로그인"이 갱신마다 다른
        것이 되어 사용자가 보는 기기 목록이 계속 바뀐다.
        """
        ...
