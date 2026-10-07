"""
중복 문서 병합·원복 — `merged_into` 그래프를 다루는 컴포넌트.

역할/범위: "여러 소스의 같은 활동을 하나로 보여준다"는 병합의 결과를 문서에 쓰는 일만 한다.
어떤 두 문서가 같은 활동인지 판정하는 일(후보 계산)은 정제 배치 쪽 책임이고, 여기서는 넘겨받은
두 식별자에 대해 흡수/원복을 수행한다.

이 파일이 따로 있는 이유: `merged_into`는 단순한 필드가 아니라 문서 사이의 방향 그래프다 —
체인이 생기지 않게 root로 수렴시키고, 데이터 오류로 생길 수 있는 사이클에서 무한 루프에 빠지지
않아야 한다. 그 그래프 규칙을 한 파일에 모아 두면 조회·정제 쓰기 경로가 그 사정을 몰라도 된다.
"""

from __future__ import annotations

from datetime import UTC, datetime

from pymongo.collection import Collection


class ActivityMergeRepository:
    def __init__(self, collection: Collection, *, session=None):
        self._collection = collection
        self._session = session
        self.changed: list[str] = []

    def _resolve_merge_root(self, opportunity_id: str) -> dict | None:
        """`merged_into` 체인을 따라가 더 이상 흡수된 곳이 없는 최종(root) 문서를 반환한다.
        `seen`으로 순환 참조(데이터 오류로 생길 수 있는 사이클)도 방어한다."""
        doc = self._collection.find_one({"opportunity_id": opportunity_id}, session=self._session)
        seen: set[str] = set()
        while doc is not None and doc.get("merged_into") and doc["opportunity_id"] not in seen:
            seen.add(doc["opportunity_id"])
            doc = self._collection.find_one(
                {"opportunity_id": doc["merged_into"]}, session=self._session
            )
        return doc

    def merge_documents(
        self, primary_opportunity_id: str, duplicate_opportunity_id: str, *, confidence: float
    ) -> bool:
        """`duplicate_opportunity_id` 문서를 `primary_opportunity_id` 문서에 흡수시킨다:
        (1) duplicate에 `merged_into`/`merge_confidence`/`merged_at`을 채우고, (2) primary의
        `also_available_on`에 duplicate의 출처 참조를 추가한다(이미 있으면 중복 추가하지 않음).
        둘 다 성공해야 True — 어느 한쪽 문서를 못 찾으면 False를 반환하고 나머지 한쪽도 건드리지
        않는다.

        **연쇄 병합 방지**: 넘겨받은 두 id를 그대로 쓰지 않고 `_resolve_merge_root()`로 각각의
        최종 root를 먼저 구한다 — 한 배치 실행 안에서 여러 후보를 순차 적용하다 보면(예: (a,b)
        적용 후 b가 이미 a에 흡수된 상태에서 (b,c) 후보를 나중에 적용하는 경우), primary로 지정된
        문서가 그새 다른 문서에 흡수돼 있을 수 있다 — 그대로 진행하면 "흡수된 문서가 또 다른
        문서의 primary가 되는" 연쇄가 생겨 원복이 꼬인다. root끼리 이미 같으면(둘 다 결국 같은
        문서에 흡수돼 있으면) 더 할 일이 없으므로 그대로 성공 처리한다."""
        primary_doc = self._resolve_merge_root(primary_opportunity_id)
        duplicate_doc = self._resolve_merge_root(duplicate_opportunity_id)
        if duplicate_doc is None or primary_doc is None:
            return False
        if primary_doc["opportunity_id"] == duplicate_doc["opportunity_id"]:
            return True  # 이미 같은 root로 병합돼 있음 — idempotent 성공 처리

        primary_opportunity_id = primary_doc["opportunity_id"]
        duplicate_opportunity_id = duplicate_doc["opportunity_id"]

        now = datetime.now(UTC)
        self._collection.update_one(
            {"opportunity_id": duplicate_opportunity_id},
            {
                "$set": {
                    "merged_into": primary_opportunity_id,
                    "merge_confidence": confidence,
                    "merged_at": now,
                }
            },
            session=self._session,
        )
        cross_ref = {
            "source": duplicate_doc["source"],
            "source_native_id": duplicate_doc["source_native_id"],
            "detail_url": duplicate_doc.get("detail_url"),
        }
        already_linked = any(
            ref.get("source") == cross_ref["source"]
            and ref.get("source_native_id") == cross_ref["source_native_id"]
            for ref in (primary_doc.get("also_available_on") or [])
        )
        if not already_linked:
            self._collection.update_one(
                {"opportunity_id": primary_opportunity_id},
                {"$push": {"also_available_on": cross_ref}},
                session=self._session,
            )
        self.changed = [primary_opportunity_id, duplicate_opportunity_id]
        return True

    def unmerge_document(self, duplicate_opportunity_id: str) -> bool:
        """`merge_documents()`의 역연산(관리자용 원복). 대상 문서가 실제로 병합돼 있지 않으면
        (`merged_into`가 없으면) False를 반환한다."""
        duplicate_doc = self._collection.find_one(
            {"opportunity_id": duplicate_opportunity_id}, session=self._session
        )
        if duplicate_doc is None or not duplicate_doc.get("merged_into"):
            return False

        primary_opportunity_id = duplicate_doc["merged_into"]
        self._collection.update_one(
            {"opportunity_id": primary_opportunity_id},
            {
                "$pull": {
                    "also_available_on": {
                        "source": duplicate_doc["source"],
                        "source_native_id": duplicate_doc["source_native_id"],
                    }
                }
            },
            session=self._session,
        )
        self._collection.update_one(
            {"opportunity_id": duplicate_opportunity_id},
            {"$set": {"merged_into": None, "merge_confidence": None, "merged_at": None}},
            session=self._session,
        )
        self.changed = [primary_opportunity_id, duplicate_opportunity_id]
        return True
