"""
FastAPI 의존성 주입(Dependency Injection) 조립 지점.

역할/범위: 라우터가 `Depends(get_activity_service)`처럼 이 파일의 함수만 참조하도록 해서, DB 연결 방식이나
레포지토리 구현이 바뀌어도 라우터 코드는 건드리지 않는다. 계층 조립 순서: db(core/db.py) → repository →
service → router. 새 도메인(예: job, policy)이 생기면 이 파일에 동일한 패턴으로 provider 함수를 추가한다.
"""

from fastapi import Depends
from pymongo.database import Database

from src.api.core.db import get_db
from src.api.repositories.activity_repository import ActivityRepository
from src.api.services.activity_service import ActivityService


def get_activity_repository(db: Database = Depends(get_db)) -> ActivityRepository:
    return ActivityRepository(db)


def get_activity_service(
    repository: ActivityRepository = Depends(get_activity_repository),
) -> ActivityService:
    return ActivityService(repository)
