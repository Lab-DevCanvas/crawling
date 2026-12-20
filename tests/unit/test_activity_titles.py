"""저장하는 제목이 화면용 찌꺼기를 들고 들어오지 않는지 본다."""

from __future__ import annotations

import pytest

from src.core.services.collection.titles import tidy_title
from src.infra.repositories.activity_repository import ActivityRepository


@pytest.mark.parametrize(
    ("raw", "stored"),
    [
        ("&lt;제8회&gt; 대학생 공모전", "<제8회> 대학생 공모전"),
        ("  서포터즈   모집\n 3기 ", "서포터즈 모집 3기"),
        ("[D-3] 기자단 모집", "기자단 모집"),
        ("[D-day] 기자단 모집", "기자단 모집"),
        ("2027 [D-3] 표시가 가운데", "2027 [D-3] 표시가 가운데"),
    ],
)
def test_a_title_is_stored_without_screen_leftovers(raw, stored):
    assert tidy_title(raw) == stored


def test_the_write_path_tidies_the_title():
    """다듬는 자리가 쓰기 경로 하나다 — 소스마다 고치면 하나는 빠진다."""
    fields = ActivityRepository._stored_fields(
        {"source": "allcon", "source_native_id": "1", "title": "&amp; 공모전  "}
    )

    assert fields["title"] == "& 공모전"
