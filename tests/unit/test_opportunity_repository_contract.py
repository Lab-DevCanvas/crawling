"""
관계형 기회 리포지터리가 **Port를 만족하는지**와, 실제 DB가 필요한 검증의 경계를 고정한다.

## 무엇을 여기서 보고 무엇을 안 보는가

여기서 보는 것: 구현체가 Port의 메서드 이름·인자·반환 타입을 갖췄는가. 이것은 `mypy`가 구조적
일치로 확인하므로 아래 한 줄이 실제 검사를 부른다 — 어긋나면 타입 검사가 실패한다.

여기서 **안 보는 것**: 실제로 저장되고 꺼내지는가. 그것은 진짜 데이터베이스가 필요하다
(이 저장소의 관계형 모델은 문서 저장소 흉내내기 도구로 대체할 수 없다 — 값 목록 제약과 JSON
칼럼이 그 쪽에 없다). 접속 문자열이 있을 때만 도는 CI 단계가 그 검증을 맡는다.

경계를 명시해 두는 이유: 적지 않으면 "리포지터리에 테스트가 있다"는 사실이 "저장이 동작한다"로
읽힌다. 실제로는 아직 한 번도 저장해 본 적이 없다.
"""

import inspect

import pytest
from sqlalchemy.orm import Session

from src.core.ports.opportunity_repository import OpportunityRepositoryPort
from src.infra.postgres import engine as pg_engine
from src.infra.postgres.opportunity_repository import PostgresOpportunityRepository


def _as_port(session: Session) -> OpportunityRepositoryPort:
    """**타입 검사가 이 줄에서 구조적 일치를 확인한다.**

    구현체가 Port의 메서드를 하나라도 빠뜨리거나 타입이 어긋나면 `mypy src/ scripts/ tests/`가
    여기서 실패한다 — 애너테이션의 표현 방식(문자열 지연 평가 여부)에 좌우되지 않는 유일한 방법이다.
    실행 시점 비교로는 같은 타입이 다른 문자열로 보여 오탐이 난다.
    """
    return PostgresOpportunityRepository(session)


def test_implementation_declares_every_port_method_with_the_same_parameters():
    """메서드 이름과 인자 이름·순서가 같은지 — 타입은 위 `_as_port()`가 타입 검사로 지킨다.

    여기서 애너테이션까지 문자열로 비교하지 않는 이유: 한쪽 모듈이 애너테이션을 지연 평가하면
    같은 타입이 다른 문자열로 보여 오탐이 난다. 그 판정은 타입 검사기의 일이다.
    """
    for name, expected in inspect.getmembers(
        OpportunityRepositoryPort, predicate=inspect.isfunction
    ):
        if name.startswith("_"):
            continue
        actual = getattr(PostgresOpportunityRepository, name, None)
        assert actual is not None, f"구현체에 {name}()이 없다"

        expected_params = list(inspect.signature(expected).parameters)
        actual_params = list(inspect.signature(actual).parameters)
        assert actual_params == expected_params, (
            f"{name}() 인자가 Port와 다르다 — Port {expected_params} / 구현 {actual_params}"
        )


def test_port_declares_only_what_the_refinement_batch_needs():
    """Port가 넓어지면 도메인이 저장 계층의 사정을 알게 된다 — 지금 필요한 둘로 고정한다."""
    declared = {
        name
        for name, _ in inspect.getmembers(OpportunityRepositoryPort, predicate=inspect.isfunction)
        if not name.startswith("_")
    }

    assert declared == {"upsert", "find_by_source"}


def test_repository_does_not_commit():
    """한 작업 단위의 경계는 호출부가 정한다.

    리포지터리가 스스로 커밋하면 여러 기회를 한 단위로 저장할 수 없고, 중간에 실패했을 때 앞의
    것만 남는다 — 되돌릴 수 없는 부분 저장이다.
    """
    source = inspect.getsource(PostgresOpportunityRepository)

    assert ".commit()" not in source


@pytest.mark.skipif(
    not pg_engine.is_configured(),
    reason="DATABASE_URL이 없다 — 실제 저장 검증은 접속 문자열이 있을 때만 돈다",
)
def test_round_trip_through_a_real_database():
    """저장하고 다시 꺼낸 값이 같은지 — 접속 문자열이 있을 때만 돈다.

    변환의 정합성은 `tests/unit/test_opportunity_mapper.py`가 DB 없이 지키고, 이 테스트가 보는
    것은 **저장 계층이 실제로 동작하는가**다(제약·유일 인덱스·JSON 칼럼이 진짜 DB에서 성립하는가).
    """
    from datetime import date

    from src.core.types.opportunity.enums import OpportunityType, PeriodType
    from src.core.types.opportunity.models import Opportunity, OpportunitySource, Period

    opportunity = Opportunity(
        opportunity_id="",  # 비우면 구현체가 발급한다
        type=OpportunityType.CONTEST,
        title="왕복 검증용 기회",
        period=Period(
            period_type=PeriodType.FIXED,
            application_start_date=date(2026, 9, 1),
            application_end_date=date(2026, 9, 30),
        ),
        sources=[OpportunitySource(source="linkareer", source_native_id="round-trip-test")],
    )

    with pg_engine.session_scope() as session:
        repository = PostgresOpportunityRepository(session)
        first_id = repository.upsert(opportunity)
        assert first_id

    with pg_engine.session_scope() as session:
        repository = PostgresOpportunityRepository(session)
        stored = repository.find_by_source("linkareer", "round-trip-test")
        assert stored is not None
        assert stored.title == "왕복 검증용 기회"
        assert stored.opportunity_id == first_id

        # 같은 출처로 다시 저장하면 새 기회를 만들지 않고 기존 것을 갱신한다.
        again = repository.upsert(stored)
        assert again == first_id
