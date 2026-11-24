"""`scripts/build_golden_set.py`의 계약 시험.

이 파일이 고정하는 것 넷이다.

- **사람이 손댄 것을 덮지 않는다.** 질문과 라벨 모두. 덮으면 사람이 한 일이 사라지고 같은
  행을 또 고치게 된다 — 전수 확인이 불가능한 규모를 다루려고 이 파이프라인을 둔 것이므로,
  사람의 손이 닿은 자리를 보존하는 것이 그 목적의 일부다.
- **후보를 현재 색인에서 뽑지 않는다.** 원본 원장을 훑는다 — 색인에서 뽑으면 못 찾는 것이
  구조적으로 보이지 않는다.
- **기대값이 없는 사실을 분모에 올리지 않는다.** 올리면 정답률이 라벨의 빈칸을 따라 떨어진다.
- **목적 불일치 공고의 근거를 필수 근거로 올리지 않는다.** 올리면 제외되어야 하는 공고를
  검색이 찾아야 포함률이 올라가는 모양이 된다.

공급자는 가짜를 끼운다 — 호출하지 않는다.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import mongomock
import pytest

from src.core.types.evaluation_label import ItemLabelRecord
from src.core.types.golden import Question
from src.core.types.golden_extraction import (
    ExtractedFact,
    ExtractedQuestionLabel,
)

CRAWLING_ROOT = Path(__file__).resolve().parents[2]


def _load():
    path = CRAWLING_ROOT / "scripts" / "build_golden_set.py"
    spec = importlib.util.spec_from_file_location("build_golden_under_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def module(monkeypatch):
    built = _load()
    monkeypatch.setattr(built, "load_env_file", lambda: None)
    return built


@pytest.fixture
def db():
    return mongomock.MongoClient()["golden_build_test"]


def _question(question_id: str = "common:fit-me:alpha", **overrides: object) -> Question:
    base: dict[str, object] = {
        "question_id": question_id,
        "text": "나에게 맞는 정보 찾아줘",
        "intent": "프로필이 닿는지 본다",
        "author": "생성 파이프라인",
        "status": "approved",
        "origin": "machine",
    }
    base.update(overrides)
    return Question(**base)  # type: ignore[arg-type]


# --- 사람이 손댄 것을 보존한다 --------------------------------------------------


def test_a_question_a_person_verified_is_not_overwritten(module, db):
    from src.infra.repositories.golden_authoring_repository import QuestionRepository

    store = QuestionRepository(db)
    store.add(_question(text="사람이 고친 문구", verified_by="현일"))
    report = module.Report()

    module._store_questions(store, (_question(),), report)

    assert report.questions_kept == 1
    assert report.questions_written == 0
    assert store.get("common:fit-me:alpha").text == "사람이 고친 문구"


def test_a_question_a_person_authored_is_not_overwritten(module, db):
    from src.infra.repositories.golden_authoring_repository import QuestionRepository

    store = QuestionRepository(db)
    store.add(_question(text="사람이 쓴 질문", origin="human", author="현일"))
    report = module.Report()

    module._store_questions(store, (_question(),), report)

    assert report.questions_kept == 1
    assert store.get("common:fit-me:alpha").text == "사람이 쓴 질문"


def test_an_unchanged_machine_question_is_not_rewritten(module, db):
    """덮으면 `updated_at`만 흔들려 최근 활동 목록이 쓸모를 잃는다."""
    from src.infra.repositories.golden_authoring_repository import QuestionRepository

    store = QuestionRepository(db)
    store.add(_question())
    report = module.Report()

    module._store_questions(store, (_question(),), report)

    assert report.questions_written == 0
    assert report.questions_kept == 1


def test_a_changed_machine_question_is_rewritten(module, db):
    from src.infra.repositories.golden_authoring_repository import QuestionRepository

    store = QuestionRepository(db)
    store.add(_question(text="옛 문구"))
    report = module.Report()

    module._store_questions(store, (_question(text="새 문구"),), report)

    assert report.questions_written == 1
    assert store.get("common:fit-me:alpha").text == "새 문구"


def test_a_label_a_person_verified_is_not_overwritten(db):
    """담는 쪽이 건너뛰고 거짓을 돌려준다 — 그 수를 회차가 센다."""
    from src.infra.repositories.item_label_repository import ItemLabelRepository

    store = ItemLabelRepository(db)
    store.upsert(
        ItemLabelRecord(
            question_id="q1",
            item_id="bokjiro:B1",
            purpose_match="mismatch",
            verified_by="현일",
            origin="human",
        )
    )

    wrote = store.upsert(
        ItemLabelRecord(question_id="q1", item_id="bokjiro:B1", purpose_match="match")
    )

    assert wrote is False
    assert store.list_for_question("q1")[0].purpose_match == "mismatch"


def test_a_machine_label_is_replaced_by_the_next_round(db):
    from src.infra.repositories.item_label_repository import ItemLabelRepository

    store = ItemLabelRepository(db)
    store.upsert(ItemLabelRecord(question_id="q1", item_id="bokjiro:B1", purpose_match="unknown"))

    wrote = store.upsert(
        ItemLabelRecord(question_id="q1", item_id="bokjiro:B1", purpose_match="match")
    )

    assert wrote is True
    assert store.list_for_question("q1")[0].purpose_match == "match"


def test_the_first_seen_time_is_not_overwritten(db):
    """덮으면 모든 라벨이 '방금 만들어진 것'이 되어 언제부터 있던 라벨인지 알 수 없다."""
    from src.infra.repositories.item_label_repository import ItemLabelRepository

    store = ItemLabelRepository(db)
    store.upsert(ItemLabelRecord(question_id="q1", item_id="bokjiro:B1"))
    first = store.list_for_question("q1")[0].created_at

    store.upsert(ItemLabelRecord(question_id="q1", item_id="bokjiro:B1", purpose_match="match"))

    assert store.list_for_question("q1")[0].created_at == first


# --- 후보는 원본 원장에서 --------------------------------------------------------


def test_candidates_come_from_the_raw_ledger_sweep(module, db):
    """색인에서 뽑으면 풀에 시스템이 이미 찾아내는 것만 들어간다."""
    from src.infra.repositories.raw_sweep_repository import RawSweepRepository

    # 훑기는 **최상위 필드**를 본다(`TEXT_FIELDS`). `data` 아래에 두면 맞지 않는다 —
    # 그 사실을 이 시험이 함께 고정한다.
    db["raw_bokjiro"].insert_one(
        {
            "source_native_id": "B1",
            "title": "청년 월세 지원",
            "summary": "서울 청년 주거비를 지원합니다",
        }
    )

    pool = module._candidate_pool(
        RawSweepRepository(db), _question(text="청년 월세 지원 알려줘"), 10
    )

    assert [found.item_id for found in pool] == ["bokjiro:B1"]


def test_a_question_without_usable_terms_gets_no_candidates(module, db):
    """전체를 훑으면 그 질문의 후보가 원장의 앞쪽 몇 건이 되고, 그것은 무관한 풀이다."""
    from src.infra.repositories.raw_sweep_repository import RawSweepRepository

    db["raw_bokjiro"].insert_one({"source_native_id": "B1", "title": "청년 월세"})

    pool = module._candidate_pool(RawSweepRepository(db), _question(text="그"), 10)

    assert pool == []


# --- 분모를 지키는 규칙 ----------------------------------------------------------


def test_a_fact_without_an_expected_value_is_dropped(module):
    """올리면 분모만 늘고 분자에는 영원히 들어가지 못해 정답률이 라벨을 따라 떨어진다."""
    extracted = ExtractedQuestionLabel(
        facts=(
            ExtractedFact(fact_id="amount", description="월 지원액", expected="20만원"),
            ExtractedFact(fact_id="vague", description="해석이 필요한 조건", expected=None),
        )
    )

    facts = module._required_facts(extracted)

    assert [fact.fact_id for fact in facts] == ["amount"]


def test_duplicate_fact_ids_are_folded(module):
    extracted = ExtractedQuestionLabel(
        facts=(
            ExtractedFact(fact_id="amount", description="월 지원액", expected="20만원"),
            ExtractedFact(fact_id="amount", description="또", expected="30만원"),
        )
    )

    assert len(module._required_facts(extracted)) == 1


def test_only_purpose_matching_items_contribute_required_evidence(module):
    """제외되어야 하는 공고를 검색이 찾아야 포함률이 올라가는 모양을 만들지 않는다."""
    labels = [
        ItemLabelRecord(
            question_id="q1", item_id="bokjiro:B1", purpose_match="match", quotes=("맞는 근거",)
        ),
        ItemLabelRecord(
            question_id="q1",
            item_id="bokjiro:B2",
            purpose_match="mismatch",
            quotes=("무관한 근거",),
        ),
    ]

    evidence = module._required_evidence(labels)

    assert [item.item_id for item in evidence] == ["bokjiro:B1"]
    assert evidence[0].quote == "맞는 근거"


def test_evidence_ids_are_deterministic(module):
    """무작위로 만들면 회차마다 분모의 이름이 바뀌어 어제의 라벨과 짝지을 수 없다."""
    labels = [
        ItemLabelRecord(
            question_id="q1", item_id="bokjiro:B1", purpose_match="match", quotes=("가", "나")
        )
    ]

    first = [item.evidence_id for item in module._required_evidence(labels)]
    second = [item.evidence_id for item in module._required_evidence(labels)]

    assert first == second == ["bokjiro:B1:0", "bokjiro:B1:1"]


def test_required_evidence_is_capped(module):
    """넘기면 분모가 커져 포함률이 구조적으로 낮아지고, 그 낮음이 검색 탓으로 읽힌다."""
    labels = [
        ItemLabelRecord(
            question_id="q1",
            item_id="bokjiro:B1",
            purpose_match="match",
            quotes=tuple(f"근거 {i}" for i in range(50)),
        )
    ]

    assert len(module._required_evidence(labels)) == module.MAX_EVIDENCE


# --- 모델에게 넘기는 것 ----------------------------------------------------------


def test_the_profile_summary_is_one_line_not_the_structure(module):
    """구조를 넘기면 모델이 자격까지 판정하려 들고, 그 판정은 코드가 할 일이다."""
    from src.core.services.evaluation.profiles import get_profiles

    profile = get_profiles()["seoul-unemployed-26"]

    summary = module.profile_summary(profile)

    assert summary == profile.label
    assert "AGE_" not in summary


def test_a_missing_profile_is_said_plainly(module):
    assert module.profile_summary(None) == "프로필 없음"
