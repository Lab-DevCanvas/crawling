"""문서 저장소로 만든 `SessionStorePort` 구현.

역할/범위: 세션 문서를 `auth_sessions`에 넣고, 조회하고, 지우는 일만 맡는다. 토큰이 무엇인지,
세션을 언제까지 살려 둘지(정책)는 모른다 — 만료 시각은 호출자가 정해서 넘긴다.
"현재 시각"도 직접 읽지 않고 생성 시 받은 시계를 쓴다(테스트가 시각을 고정할 수 있어야 한다).
"""

import asyncio
from collections.abc import Callable
from datetime import datetime

from pymongo.database import Database

from src.core.types.account.models import Session

COLLECTION_NAME = "auth_sessions"


def ensure_session_indexes(db: Database) -> None:
    """만료 문서를 저장소가 스스로 지우게 한다(배치를 따로 두지 않는다).

    생성자에서 하지 않는 이유: 이 어댑터는 **요청마다** 만들어진다. 생성자에서 인덱스를 만들면
    인증이 걸린 모든 요청이 `createIndexes` 왕복을 한 번씩 더 하고, 그 호출은 동기라 이벤트
    루프를 막는다 — 이 파일이 `is_active`를 굳이 워커 스레드로 보낸 이유를 그 앞단에서 무너뜨린다.
    권한이 없는 계정으로 접속한 경우에는 세션과 무관한 요청까지 함께 실패한다.

    그래서 앱 기동 때 한 번 부르는 자리로 옮겼다(`src/infra/db.py`의 `ensure_indexes`).
    """
    db[COLLECTION_NAME].create_index("expires_at", expireAfterSeconds=0, name="ttl_expires_at")


class MongoSessionStore:
    def __init__(self, db: Database, *, clock: Callable[[], datetime]):
        self._collection = db[COLLECTION_NAME]
        self._clock = clock

    # 아래 메서드는 동기 드라이버 호출을 워커 스레드로 보낸다. is_active는 모든 요청마다 돌기 때문에
    # 여기서 이벤트 루프를 막으면 검색 한 번당 한 번 막는 것과 달리 전체 처리량이 직접 깎인다.

    async def create(self, session: Session) -> None:
        await asyncio.to_thread(self._create, session)

    async def is_active(self, account_id: str, session_id: str) -> bool:
        return await asyncio.to_thread(self._is_active, account_id, session_id)

    async def revoke(self, account_id: str, session_id: str) -> None:
        await asyncio.to_thread(self._revoke, account_id, session_id)

    async def revoke_all(self, account_id: str) -> int:
        return await asyncio.to_thread(self._revoke_all, account_id)

    async def touch(self, account_id: str, session_id: str, *, expires_at: datetime) -> None:
        await asyncio.to_thread(self._touch, account_id, session_id, expires_at)

    def _create(self, session: Session) -> None:
        self._collection.insert_one(
            {
                "_id": session.session_id,
                "account_id": session.account_id,
                "issued_at": session.issued_at,
                "expires_at": session.expires_at,
                "client_label": session.client_label,
            }
        )

    def _is_active(self, account_id: str, session_id: str) -> bool:
        # 만료 감시는 약 1분 주기로 돌아 만료 직후에도 문서가 남아 있을 수 있다. 문서가 있다는
        # 사실을 유효로 믿으면 그 사이 만료된 세션이 통과하므로 현재 시각과 직접 비교한다.
        found = self._collection.find_one(
            {"_id": session_id, "account_id": account_id, "expires_at": {"$gt": self._clock()}},
            projection={"_id": 1},
        )
        return found is not None

    def _revoke(self, account_id: str, session_id: str) -> None:
        self._collection.delete_one({"_id": session_id, "account_id": account_id})

    def _revoke_all(self, account_id: str) -> int:
        return self._collection.delete_many({"account_id": account_id}).deleted_count

    def _touch(self, account_id: str, session_id: str, expires_at: datetime) -> None:
        self._collection.update_one(
            {"_id": session_id, "account_id": account_id}, {"$set": {"expires_at": expires_at}}
        )
