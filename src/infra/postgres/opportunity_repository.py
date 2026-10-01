"""
`OpportunityRepositoryPort`의 관계형 저장소 구현체.

역할/범위: 도메인이 넘긴 기회를 테이블에 쓰고 꺼낸다. 값을 행으로 옮기는 일은
`opportunity_mapper.py`가 하고, 이 파일은 **무엇을 어떤 순서로 쓰는가**만 갖는다 —
찾기·갱신·자식 행 교체의 순서가 여기 있다.

## 재수집 때 같은 기회를 찾는 방법

기회 식별자는 서비스가 발급한 값이라 원본에서 유도되지 않는다. 그래서 출처 쌍(소스, 원본 ID)에
걸린 유일 제약을 열쇠로 쓴다 — 그 쌍으로 기존 출처 행을 찾으면 그것이 가리키는 기회를 갱신하고,
없으면 새로 만든다. 한 기회에 출처가 여럿이면 **어느 하나라도** 맞으면 같은 기회로 본다.

## 자식 행을 지우고 다시 넣는 이유

정제 결과는 "이 기회의 현재 모습"이라 부분 갱신이 아니다. 분야가 셋에서 둘로 줄었을 때 무엇을
지울지 계산하는 것보다 전부 지우고 새로 넣는 것이 단순하고 틀릴 여지가 적다. 기회 하나에 달리는
자식 행이 수십 개 수준이라 비용도 문제가 되지 않는다.

`delete-orphan`을 켜 둔 관계라 목록을 비우면 옛 행이 실제로 지워진다. 다만 **비우는 것과 새로
넣는 것을 한 번에 하면 안 된다** — 삭제보다 삽입이 먼저 나가 유일 제약을 위반한다. 그래서
`upsert()`는 비우고 반영한 뒤에 넣는다(아래 주석 참고).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from src.core.types.opportunity.models import Opportunity
from src.infra.postgres.opportunity_mapper import (
    CHILD_COLLECTIONS,
    CHILD_SINGLETONS,
    apply_to_row,
    to_domain,
)
from src.infra.postgres.opportunity_tables import (
    OpportunityEligibilityRow,
    OpportunityRow,
    OpportunitySourceRow,
)


def _loaded(statement):
    """기회 하나를 꺼낼 때 자식 행을 함께 읽는다.

    지연 로딩에 맡기면 세션이 닫힌 뒤 도메인 변환에서 터진다 — 변환은 자식 목록을 전부 순회한다.
    """
    return statement.options(
        selectinload(OpportunityRow.sources),
        selectinload(OpportunityRow.organizations),
        selectinload(OpportunityRow.categories),
        selectinload(OpportunityRow.target_groups),
        selectinload(OpportunityRow.regions),
        selectinload(OpportunityRow.documents),
        selectinload(OpportunityRow.evidence),
        selectinload(OpportunityRow.eligibility).selectinload(
            OpportunityEligibilityRow.education_levels
        ),
        selectinload(OpportunityRow.eligibility).selectinload(
            OpportunityEligibilityRow.employment_statuses
        ),
        selectinload(OpportunityRow.benefits),
        selectinload(OpportunityRow.job_details),
    )


class PostgresOpportunityRepository:
    """세션 하나를 받아 그 안에서만 동작한다.

    커밋은 하지 않는다 — 한 작업 단위의 경계는 호출부(`session_scope()`)가 정한다. 리포지터리가
    스스로 커밋하면 여러 기회를 한 단위로 저장할 수 없고, 중간에 실패했을 때 앞의 것만 남는다.
    """

    def __init__(self, session: Session) -> None:
        self._session = session

    def upsert(self, opportunity: Opportunity) -> str:
        existing = self._find_row_by_any_source(opportunity)
        now = datetime.now(UTC)

        if existing is None:
            row = OpportunityRow()
            apply_to_row(opportunity, row)
            row.id = opportunity.opportunity_id or str(uuid.uuid4())
            row.created_at = opportunity.created_at or now
            row.updated_at = opportunity.updated_at or row.created_at
            self._session.add(row)
            self._session.flush()
            return row.id

        # 자식 행을 **먼저 비우고 반영한 뒤** 새로 넣는다. 한 번에 갈아끼우면 삭제보다 삽입이 먼저
        # 나가 유일 제약을 위반한다((소스, 원본 ID) 쌍이 그렇게 걸렸다) — 실제 데이터베이스에서만
        # 드러나는 순서 문제다.
        for name in CHILD_COLLECTIONS:
            setattr(existing, name, [])
        for name in CHILD_SINGLETONS:
            setattr(existing, name, None)
        self._session.flush()

        # 기존 행에 **직접** 값을 적용한다. 두 번째 ORM 객체를 만들어 값을 옮기면, 자식 행의 부모
        # 참조를 통해 그 객체까지 세션에 끌려 들어가 같은 기본키로 다시 INSERT된다 — 실제
        # 데이터베이스에서 기본키 중복으로 드러난 결함이다.
        #
        # 식별자와 최초 생성 시각은 건드리지 않는다(`apply_to_row()`가 그 둘을 옮기지 않는다):
        # 재수집이 그 둘을 바꾸면 그 기회를 가리키던 참조가 끊기고 "언제 처음 봤는가"가 매번
        # 지금으로 덮어써진다.
        apply_to_row(opportunity, existing)
        existing.updated_at = opportunity.updated_at or now
        self._session.flush()
        return existing.id

    def find_by_source(self, source: str, source_native_id: str) -> Opportunity | None:
        row = self._session.scalars(
            _loaded(
                select(OpportunityRow)
                .join(OpportunityRow.sources)
                .where(
                    OpportunitySourceRow.source == source,
                    OpportunitySourceRow.source_native_id == source_native_id,
                )
            )
        ).first()
        return to_domain(row) if row is not None else None

    def _find_row_by_any_source(self, opportunity: Opportunity) -> OpportunityRow | None:
        """출처 중 **하나라도** 이미 저장돼 있으면 그 기회를 돌려준다.

        여러 사이트에서 같은 공고를 모은 기회는 출처가 여럿이고, 그중 하나만 먼저 저장돼 있을 수
        있다(중복 판정이 나중에 붙는 경우). 첫 번째 출처만 보면 그때 새 기회를 또 만들어 같은
        공고가 둘로 갈린다.
        """
        for source in opportunity.sources:
            row = self._session.scalars(
                _loaded(
                    select(OpportunityRow)
                    .join(OpportunityRow.sources)
                    .where(
                        OpportunitySourceRow.source == source.source,
                        OpportunitySourceRow.source_native_id == source.source_native_id,
                    )
                )
            ).first()
            if row is not None:
                return row
        return None
