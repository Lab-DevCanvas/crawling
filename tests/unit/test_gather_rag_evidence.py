"""`scripts/gather_rag_evidence.py`의 계약 시험.

이 파일이 고정하는 것 넷이다.

- **비어 있던 자리가 실제로 채워진다.** 정답집 질문을 검색에 돌려 판정 진입점이 읽을 수 있는
  증거 파일이 나온다. 모양 불일치가 이 작업이 막으려는 실패다.
- **식별자를 정답집의 이름으로 옮긴다.** 옮기지 않으면 재현율이 구조적으로 0이 된다.
- **프로필을 실제로 넘긴다.** 넘기지 않으면 그 회차는 "사용자마다 답이 같다"를 측정한 것이 된다.
- **질문 하나의 실패가 회차를 가져가지 않는다.** 사유로 남고 나머지 숫자는 나온다.

저장소는 mongomock만 쓰고 검색 서비스는 가짜를 끼운다 — 공급자를 부르지 않는다.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import mongomock
import pytest
from bson import ObjectId

from src.core.services.evaluation import rag_evidence
from src.core.types.ai_search import SearchCard, SearchFilters, SearchResult
from src.core.types.golden import GoldenQuestion

CRAWLING_ROOT = Path(__file__).resolve().parents[2]
AS_OF = "2026-11-25T09:00:00+09:00"
#: 원장 문서의 식별자. 24자 16진수여야 ObjectId로 읽힌다.
LEDGER_ID = "6553f0c0c0c0c0c0c0c0c0c0"


def _load():
    path = CRAWLING_ROOT / "scripts" / "gather_rag_evidence.py"
    spec = importlib.util.spec_from_file_location("gather_rag_under_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class FakeService:
    """물은 것을 기억하고 정해진 답을 돌려주는 검색. 공급자를 부르지 않는다."""

    def __init__(self, result: SearchResult | Exception):
        self.result = result
        self.asked: list[tuple[str, object]] = []

    async def search(self, command, **_kwargs):
        self.asked.append((command.message, command.profile))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def _result(*detail_ids: str, request_id: str = "r1") -> SearchResult:
    return SearchResult(
        request_id=request_id,
        as_of=AS_OF,
        status="ok",
        answer="월 20만원을 지원합니다.",
        interpreted_filters=SearchFilters(),
        results=[
            SearchCard(
                detail_id=detail_id,
                title="서울 청년 월세 지원",
                organization="서울시",
                benefits=["월 20만원"],
                period_start="2026-11-01",
                period_end="2026-12-31",
                source_url="https://example.test/a",
                recommendation_reason="조건에 맞습니다",
                eligibility_status="unknown",
            )
            for detail_id in detail_ids
        ],
    )


def _golden(**overrides: object) -> GoldenQuestion:
    base: dict[str, object] = {
        "id": "q1",
        "text": "지금 신청할 수 있는 청년 주거 지원 찾아줘",
        "expects_empty": False,
        "gating": True,
        "relevant": frozenset(),
        "irrelevant": frozenset(),
        "unjudged": frozenset(),
    }
    base.update(overrides)
    return GoldenQuestion(**base)  # type: ignore[arg-type]


@pytest.fixture
def db():
    database = mongomock.MongoClient()["gather_rag_test"]
    database["common_activities"].insert_one(
        {
            # 실제 `detail_id`는 원장 문서의 ObjectId다 — 문자열을 넣으면 조회가 None이 되어
            # 이 시험이 번역을 재지 못한다.
            "_id": ObjectId(LEDGER_ID),
            "source": "bokjiro",
            "opportunity_id": "bokjiro:WLF0001",
            "source_native_id": "WLF0001",
            "period_end": "2026-12-31",
            "benefits": ["월 20만원"],
            "detail_url": "https://example.test/a",
        }
    )
    return database


@pytest.fixture
def harness(monkeypatch, db):
    module = _load()
    monkeypatch.setattr(module, "load_env_file", lambda: None)
    monkeypatch.setattr(module, "get_batch_db", lambda: db)
    # 원본 본문 조회는 이 시험의 대상이 아니다 — 비워 두면 포함률이 0이 되는 것을 따로 본다.
    monkeypatch.setattr(module, "extract_raw_text", lambda _source, _doc: "지원 대상: 만 19~34세")
    return module


def _run(module, monkeypatch, *, golden, service, variant="baseline"):
    monkeypatch.setattr(module.GoldenSetRepository, "rag_questions", lambda _self: tuple(golden))
    monkeypatch.setattr(
        module,
        "build_ai_search_service",
        lambda *args, **kwargs: service,  # noqa: ARG005
    )
    monkeypatch.setattr(
        module.MongoRawDocumentReader, "find_raw_document", lambda _s, _src, _nid: {"data": {}}
    )
    return module.gather(variant=variant, limit=0, gating_only=False)


def test_the_evidence_it_writes_is_readable_by_the_judging_entry_point(harness, monkeypatch):
    """모양 불일치가 이 작업이 막으려는 실패다 — 어긋나면 표본 0으로 조용히 나타난다."""
    golden = [_golden()]
    document = _run(harness, monkeypatch, golden=golden, service=FakeService(_result(LEDGER_ID)))

    outcomes = rag_evidence.outcomes_from_document(document, golden)

    assert [outcome.question_id for outcome in outcomes] == ["q1"]
    assert "gathered_at" in document, "판정이 신선도를 보는 열"
    assert document["variant"] == "baseline"


def test_returned_ids_land_in_the_golden_namespace(harness, monkeypatch):
    """옮기지 않으면 비교하는 두 집합이 영원히 교차하지 않는다."""
    document = _run(
        harness, monkeypatch, golden=[_golden()], service=FakeService(_result(LEDGER_ID))
    )

    assert document["questions"][0]["returned"] == ["bokjiro:WLF0001"]


def test_a_posting_missing_from_the_ledger_is_reported_rather_than_hidden(harness, monkeypatch):
    """그 낮은 재현율이 품질 탓인지 조회 실패 탓인지 사유 없이는 가릴 수 없다."""
    document = _run(harness, monkeypatch, golden=[_golden()], service=FakeService(_result("ghost")))

    assert document["questions"][0]["returned"] == ["ghost"], "버리지 않는다"
    assert any("찾지 못한" in problem["reason"] for problem in document["problems"])


def test_the_declared_profile_reaches_the_search(harness, monkeypatch):
    """넘기지 않으면 그 회차는 '사용자마다 답이 같다'를 측정한 것이 된다."""
    service = FakeService(_result(LEDGER_ID))

    _run(
        harness,
        monkeypatch,
        golden=[_golden(profile_id="seoul-unemployed-26")],
        service=service,
    )

    _message, profile = service.asked[0]
    assert profile is not None
    assert profile.age == 26
    assert profile.region == "11"


def test_a_question_without_a_profile_is_asked_without_one(harness, monkeypatch):
    """프로필 없이도 검색할 수 있어야 한다 — 그것도 재야 하는 경우다."""
    service = FakeService(_result(LEDGER_ID))

    _run(harness, monkeypatch, golden=[_golden()], service=service)

    assert service.asked[0][1] is None


def test_an_undeclared_profile_name_is_refused_for_that_question(harness, monkeypatch):
    """조용히 프로필 없이 돌리면 그 질문이 무엇을 재는지 알 수 없다."""
    service = FakeService(_result(LEDGER_ID))

    document = _run(
        harness, monkeypatch, golden=[_golden(profile_id="없는-프로필")], service=service
    )

    assert document["questions"] == []
    assert any("선언에 없는 프로필" in p["reason"] for p in document["problems"])
    assert service.asked == [], "묻지 않는다"


def test_one_failing_question_does_not_take_the_round(harness, monkeypatch):
    """질문 하나가 깨진 것이 회차를 가져가면 나머지 질문의 숫자도 사라진다."""
    golden = [_golden(), _golden(id="q2")]
    service = FakeService(RuntimeError("공급자 실패"))

    document = _run(harness, monkeypatch, golden=golden, service=service)

    assert document["questions"] == []
    assert [p["question_id"] for p in document["problems"]] == ["q1", "q2"]
    assert all(p["reason"] == "RuntimeError" for p in document["problems"]), "예외 종류만 담는다"


def test_an_empty_golden_set_refuses_to_produce_evidence(harness, monkeypatch):
    """빈 증거로 낸 통과는 '나빠지지 않았다'가 아니라 '보지 않았다'다."""
    with pytest.raises(SystemExit, match="질문이 없다"):
        _run(harness, monkeypatch, golden=[], service=FakeService(_result()))


def test_the_round_records_the_time_it_took(harness, monkeypatch):
    """첫 답변과 완료가 같은 값인 것은 꾸민 것이 아니라 이 서비스의 사실이다."""
    document = _run(
        harness, monkeypatch, golden=[_golden()], service=FakeService(_result(LEDGER_ID))
    )

    timing = document["questions"][0]["timing"]
    assert timing["first_answer_ms"] == timing["complete_ms"]
    assert timing["complete_ms"] >= 0
