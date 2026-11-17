"""회차를 **쌓아 견주는** 자리 — 저장소와 화면.

조합을 갈아끼워 최적을 찾는 일은 여러 회차를 쌓아 비교하는 일이다. 쌓이는 자리가 없으면 사람이
파일을 모아 두는 것에 의존하게 되고, 그러면 "어제 회차와 견주기"가 불가능해진다.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from src.api.presenters.variant_round_presenter import to_variant_round_list
from src.core.types.variant_round import VariantRound
from src.infra.repositories.variant_round_repository import VariantRoundRepository

KST = ZoneInfo("Asia/Seoul")


def _round(identifier: str, *, minutes: int = 0, scores: dict | None = None) -> VariantRound:
    return VariantRound(
        id=identifier,
        created_at=datetime(2026, 11, 18, 9, 0, tzinfo=KST) + timedelta(minutes=minutes),
        dataset="golden-db",
        variants=("baseline",),
        questions=3,
        scores=scores or {},
        problem="",
        comparisons=({"question_id": "q1", "answers": {"baseline": {"count": 1}}},),
    )


def test_a_round_comes_back_as_it_went_in(fake_db):
    repository = VariantRoundRepository(fake_db)

    repository.save(_round("r1"))
    (stored,) = repository.recent(10)

    assert stored.id == "r1"
    assert stored.variants == ("baseline",)
    assert stored.questions == 3
    assert stored.comparisons


def test_the_newest_round_comes_first(fake_db):
    """견주는 사람은 **방금 돌린 것**부터 본다."""
    repository = VariantRoundRepository(fake_db)

    repository.save(_round("old", minutes=0))
    repository.save(_round("new", minutes=30))

    assert [one.id for one in repository.recent(10)] == ["new", "old"]


def test_saving_the_same_round_twice_does_not_duplicate_it(fake_db):
    """회차를 다시 담는 것이 **두 줄**이 되면 목록이 거짓을 말한다."""
    repository = VariantRoundRepository(fake_db)

    repository.save(_round("r1"))
    repository.save(_round("r1", minutes=5))

    assert len(repository.recent(10)) == 1


@pytest.mark.parametrize("limit", [1, 2])
def test_the_limit_is_honoured(limit, fake_db):
    repository = VariantRoundRepository(fake_db)
    for index in range(3):
        repository.save(_round(f"r{index}", minutes=index))

    assert len(repository.recent(limit)) == limit


def test_an_unscored_round_is_marked_as_unscored_not_zero():
    """0은 "쟀는데 못 맞혔다"이고, 빈 것은 "잴 기준이 없었다"다.

    섞으면 라벨 없는 묶음으로 돌린 회차가 최악으로 보이고, 라벨을 붙이는 동안 모든 조합이
    나빠 보인다.
    """
    response = to_variant_round_list([_round("r1")])

    assert response.rounds[0].scored is False
    assert response.rounds[0].scores == {}


def test_a_scored_round_carries_its_numbers():
    scores = {
        "baseline": {
            "labelled_questions": 2,
            "expected_total": 3,
            "found": 2,
            "empty_expected": 1,
            "correctly_empty": 1,
        }
    }

    response = to_variant_round_list([_round("r1", scores=scores)])

    assert response.rounds[0].scored is True
    assert response.rounds[0].scores["baseline"].found == 2


def test_the_listing_does_not_carry_the_per_question_answers():
    """회차 스무 개를 그리는 데 수 MB가 오가지 않게 한다 — 자세한 것은 파일이 갖는다."""
    response = to_variant_round_list([_round("r1")])

    assert not hasattr(response.rounds[0], "comparisons")


def test_the_screen_has_a_tab_for_the_rounds():
    """경로만 있고 화면이 없으면 아무도 그 기록을 보지 않는다."""
    from src.api.presenters.workbench_page import render_page

    page = render_page(prefix="/workbench")

    assert 'data-tab="rounds"' in page
    assert "/api/variant-rounds" in page
    # 돌리는 단추를 두지 않는다 — 인증 없는 앱에 "누르면 돈이 나가는" 자리를 만들지 않는다.
    assert "여기서 돌리지는 않는다" in page
