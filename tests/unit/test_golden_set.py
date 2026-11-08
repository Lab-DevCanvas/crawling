"""정답집 해석 지점의 계약 — 잘못된 정답집은 읽는 시점에 거절된다."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.shared.config.golden_set import (
    GoldenSetError,
    load_rag_golden_set,
    load_refinement_golden_set,
)

_WELL_FORMED = """
[[questions]]
id = "q1"
text = "첫 질문"

[[questions.items]]
id = "a"
label = "O"

[[questions.items]]
id = "b"
label = "X"

[[questions.items]]
id = "c"
label = "unjudged"

[[questions]]
id = "q2"
text = "빈 답이 정답인 질문"
expects_empty = true
"""


def _write(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "golden.toml"
    path.write_text(body, encoding="utf-8")
    return path


def test_세_판정이_나뉘어_담긴다(tmp_path: Path) -> None:
    questions = load_rag_golden_set(_write(tmp_path, _WELL_FORMED))

    q1 = questions[0]
    assert q1.relevant == frozenset({"a"})
    assert q1.irrelevant == frozenset({"b"})
    assert q1.unjudged == frozenset({"c"})


def test_expects_empty가_그대로_읽힌다(tmp_path: Path) -> None:
    q1, q2 = load_rag_golden_set(_write(tmp_path, _WELL_FORMED))

    assert q1.expects_empty is False
    assert q2.expects_empty is True
    assert q2.relevant == frozenset()


def test_질문_id_중복은_거절된다(tmp_path: Path) -> None:
    body = '[[questions]]\nid = "q"\ntext = "x"\n[[questions]]\nid = "q"\ntext = "y"\n'

    with pytest.raises(GoldenSetError, match="중복"):
        load_rag_golden_set(_write(tmp_path, body))


def test_모르는_판정은_거절된다(tmp_path: Path) -> None:
    body = '[[questions]]\nid = "q"\ntext = "x"\n[[questions.items]]\nid = "a"\nlabel = "maybe"\n'

    with pytest.raises(GoldenSetError, match="판정"):
        load_rag_golden_set(_write(tmp_path, body))


def test_한_질문_안의_항목_id_중복은_거절된다(tmp_path: Path) -> None:
    body = (
        '[[questions]]\nid = "q"\ntext = "x"\n'
        '[[questions.items]]\nid = "a"\nlabel = "O"\n'
        '[[questions.items]]\nid = "a"\nlabel = "X"\n'
    )

    with pytest.raises(GoldenSetError, match="항목 id가 중복"):
        load_rag_golden_set(_write(tmp_path, body))


def test_필수_키가_없으면_거절된다(tmp_path: Path) -> None:
    with pytest.raises(GoldenSetError, match="text"):
        load_rag_golden_set(_write(tmp_path, '[[questions]]\nid = "q"\n'))


def test_파일이_없으면_빈_튜플이다(tmp_path: Path) -> None:
    assert load_rag_golden_set(tmp_path / "없음.toml") == ()
    assert load_refinement_golden_set(tmp_path / "없음.toml") == ()


def test_정제_기록이_필드_표와_함께_읽힌다(tmp_path: Path) -> None:
    body = (
        '[[records]]\nrecord_id = "r1"\nsource = "s"\n'
        '[records.fields]\ntitle = "제목"\ndeadline = ""\n'
    )

    (record,) = load_refinement_golden_set(_write(tmp_path, body))

    assert record.record_id == "r1"
    assert record.source == "s"
    assert record.fields["title"] == "제목"
    # 빈 문자열이 falsy라고 버려지면 "비어 있어야 한다"를 적을 수 없다.
    assert record.fields["deadline"] == ""
    assert "deadline" in record.fields


def test_정제_기록_id_중복은_거절된다(tmp_path: Path) -> None:
    body = (
        '[[records]]\nrecord_id = "r"\nsource = "s"\n[records.fields]\n'
        '[[records]]\nrecord_id = "r"\nsource = "s"\n[records.fields]\n'
    )

    with pytest.raises(GoldenSetError, match="중복"):
        load_refinement_golden_set(_write(tmp_path, body))


def test_저장소의_실제_정답집이_읽힌다() -> None:
    questions = load_rag_golden_set()

    assert {q.id for q in questions} >= {"no-match", "it-newcomer"}
    assert next(q for q in questions if q.id == "no-match").expects_empty is True
    assert load_refinement_golden_set() == ()
