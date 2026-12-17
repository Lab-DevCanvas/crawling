"""
MetricsRepository — `common_activities` 컬렉션 전체를 대상으로 한 서비스 지표(KPI) 집계.

역할/범위: 서비스 지표(KPI) 집계 전용 저장소. `ActivityRepository`(개별 활동 CRUD)와는 목적이
다르다 — 이 클래스는 개별 문서를 다루지 않고, 컬렉션 전체를 MongoDB aggregation 파이프라인으로
스냅샷 집계(카테고리/기간상태/출처별 건수, 정제 진행률, 병합 건수)만 계산한다. `ActivityRepository`를
상속하거나 재사용하지 않고 `db["common_activities"]`에 직접 접근하는 독립 구현이다 — 다른 에이전트가
`ActivityRepository`가 개별 문서 조회용 필터에 최적화돼 있어 집계 파이프라인을 섞으면 서로의
변경이 얽히기 때문이다.

집계 대상 필드(category/period_status/source/refinement_confidence/merged_into)는 전부
`src/core/types/persistence/common_activity.py`(CommonActivity)의 필드다. 품질 게이트 판정값
`publish_status`도 같은 dataclass에 있지만 여기서는 집계하지 않는다 — 어떤 필드를 왜 넣고 빼는지는
`docs/operations-api.md`가 소유한다.
"""

from datetime import date
from typing import Any

from pymongo.database import Database

from src.core.services.activity_period import EXPIRED


class MetricsRepository:
    """`common_activities` 컬렉션 하나를 다루는 집계 전용 리포지토리."""

    def __init__(self, db: Database):
        self._collection = db["common_activities"]

    def total_activities(self) -> int:
        return self._collection.count_documents({})

    def count_by_field(self, field: str) -> dict[str, int]:
        """`field` 값별 건수를 `{값: 건수}`로 반환한다. 값이 null/누락인 문서는 결과에서 제외한다
        (요구된 응답 예시가 "category별 건수"처럼 실제 값 기준 분포만 요구하기 때문)."""
        pipeline: list[dict[str, Any]] = [
            {"$match": {field: {"$ne": None}}},
            {"$group": {"_id": f"${field}", "count": {"$sum": 1}}},
        ]
        return {
            doc["_id"]: doc["count"]
            for doc in self._collection.aggregate(pipeline)
            if doc["_id"] is not None
        }

    def count_by_period_status(self, today: date) -> dict[str, int]:
        """읽는 날 기준의 기간 상태별 건수. 저장된 상태로 세면 마감된 공고가 진행 중으로 잡힌다."""
        ended_with: dict[str, int] = {
            doc["_id"]: doc["count"]
            for doc in self._collection.aggregate(
                [
                    {
                        "$match": {
                            "period_status": {"$nin": [None, EXPIRED]},
                            "period_end": {"$gt": "", "$lt": today.isoformat()},
                        }
                    },
                    {"$group": {"_id": "$period_status", "count": {"$sum": 1}}},
                ]
            )
        }
        counts = self.count_by_field("period_status")
        for status, ended in ended_with.items():
            counts[status] -= ended
            counts[EXPIRED] = counts.get(EXPIRED, 0) + ended
        return {status: count for status, count in counts.items() if count}

    def refinement_coverage(self) -> dict[str, int]:
        """AI 정제 진행률 — `refinement_confidence`가 채워졌는지(정제 완료 여부) 기준."""
        refined = self._collection.count_documents({"refinement_confidence": {"$ne": None}})
        total = self.total_activities()
        return {"refined": refined, "not_yet_refined": total - refined}

    def merged_duplicates_count(self) -> int:
        """교차 출처 병합으로 다른 문서에 흡수된(`merged_into`가 채워진) 문서 수."""
        return self._collection.count_documents({"merged_into": {"$ne": None}})
