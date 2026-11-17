"""질문 묶음 선언과 읽는 방식.

## 왜 기계가 봐야 하는가

조합을 갈아끼워 재는 일에서 **무엇으로 쟀는가**는 결과와 같은 비중이다. 묶음이 조용히 비거나
다른 것으로 떨어지면 "두 조합이 같다"는 결론이 나오고, 그 결론은 정상으로 보인다.
"""

from __future__ import annotations

import pytest

from src.core.services.evaluation.dataset_catalog import (
    DatasetDeclarationError,
    load_catalog,
    parse_catalog,
)
from src.core.services.evaluation.datasets import (
    FILE_KINDS,
    REPOSITORY_KIND,
    DatasetError,
    known_kinds,
    load_from_file,
    parse_jsonl,
)

_MINIMAL = """
default = "golden-db"

[datasets.golden-db]
kind = "golden-db"
description = "사람이 올린 질문"
"""


def test_the_committed_declaration_parses():
    catalog = load_catalog()

    assert catalog.default in catalog.datasets
    for declaration in catalog.datasets.values():
        assert declaration.description, f"{declaration.name}에 설명이 없다"


def test_an_unknown_name_is_refused_not_defaulted():
    """기본값으로 떨어지면 "다른 데이터셋으로 쟀다고 생각했는데 같은 것을 두 번 쟀다"가 된다."""
    catalog = parse_catalog(_MINIMAL, "시험")

    with pytest.raises(DatasetDeclarationError, match="없다"):
        catalog.get("없는-묶음")


def test_an_empty_name_falls_back_to_the_declared_default():
    """비운 것은 "기본값으로"라는 뜻이다 — 틀린 이름과 다르다."""
    catalog = parse_catalog(_MINIMAL, "시험")

    assert catalog.get("").name == "golden-db"


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ('[datasets.x]\nkind = "golden-db"\ndescription = "설명"\n', "기본 묶음 이름"),
        ('default = "x"\n', "하나도 없다"),
        (
            'default = "x"\n[datasets.x]\nkind = "없는방식"\ndescription = "설명"\n',
            "모르는 읽는 방식",
        ),
        ('default = "x"\n[datasets.x]\nkind = "golden-db"\n', "설명이 없다"),
        ('default = "x"\n[datasets.x]\nkind = "jsonl"\ndescription = "설명"\n', "`path`가 없다"),
        ('default = "없음"\n[datasets.x]\nkind = "golden-db"\ndescription = "설명"\n', "기본 묶음"),
    ],
)
def test_a_broken_declaration_is_refused_when_read(text, match):
    with pytest.raises(DatasetDeclarationError, match=match):
        parse_catalog(text, "시험")


def test_every_declared_kind_is_registered():
    """선언에 적을 수 있는 방식과 실제로 읽을 수 있는 방식이 **같은 집합**이어야 한다."""
    catalog = load_catalog()

    for declaration in catalog.datasets.values():
        assert declaration.kind in known_kinds()
        if declaration.kind != REPOSITORY_KIND:
            assert declaration.kind in FILE_KINDS


def test_a_missing_expectation_is_not_an_empty_one():
    """`expected_ids`가 없는 것은 "아직 모른다"이고, 빈 목록은 "하나도 나오지 않아야 한다"다.

    둘을 합치면 빈 결과가 정답인 질문을 잴 수 없고, 라벨이 없는 질문이 0점으로 세어진다.
    """
    rows = parse_jsonl(
        [
            '{"id": "1", "question": "라벨 없음"}',
            '{"id": "2", "question": "빈 답이 정답", "expected_ids": []}',
        ]
    )

    assert rows[0].expected_ids is None and not rows[0].is_labelled
    assert rows[1].expected_ids == () and rows[1].is_labelled


def test_comments_and_blank_lines_are_skipped():
    rows = parse_jsonl(["# 주석", "", '{"id": "1", "question": "질문"}'])

    assert len(rows) == 1


@pytest.mark.parametrize(
    ("lines", "match"),
    [
        (['{"id": "1"}'], "question"),
        (['{"question": "질문"}'], "id"),
        (["{깨진 줄"], "읽을 수 없다"),
        (['["목록"]'], "객체가 아니다"),
        (['{"id": "1", "question": "a"}', '{"id": "1", "question": "b"}'], "중복"),
        ([], "하나도 없다"),
        (["# 주석만"], "하나도 없다"),
    ],
)
def test_a_broken_dataset_file_is_refused(lines, match):
    with pytest.raises(DatasetError, match=match):
        parse_jsonl(lines)


def test_a_missing_file_says_so(tmp_path):
    with pytest.raises(DatasetError, match="파일이 없다"):
        load_from_file(tmp_path / "없는파일.jsonl")


def test_the_sample_dataset_in_the_repository_is_readable():
    """선언이 가리키는 파일이 실제로 읽혀야 한다 — 가리키기만 하면 회차에서 처음 깨진다."""
    from src.shared.config import CRAWLING_ROOT

    catalog = load_catalog()
    for declaration in catalog.datasets.values():
        if declaration.kind in FILE_KINDS:
            assert load_from_file(CRAWLING_ROOT / declaration.path)
