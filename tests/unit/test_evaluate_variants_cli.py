"""
변형 비교 진입점의 계약 — **공급자를 부르지 않고** 본다.

## 왜 필요한가

이 파일은 평가 DAG가 컨테이너 안에서 돌리는 바로 그 진입점인데 **커버리지가 0%였다.** 로직은
`scripts/orchestration/evaluation.py`에 있고 거기는 잘 덮여 있지만, 그 로직을 **부르는 껍데기**가
비어 있었다 — 질문 집합을 못 읽을 때의 종료 코드, 조합을 못 조립할 때의 종료 코드, 비교표를
어디에 쓰는지가 전부 검사 밖이었다.

공급자를 부르지 않는다: 조립과 검색을 가짜로 바꿔 끼운다. 그래야 이 확인이 비용 없이 **항상
돈다** — 돌리지 못하는 확인은 확인이 아니다.
"""

from __future__ import annotations

import json

import pytest

from scripts import evaluate_variants
from scripts.orchestration.evaluation import Question

QUESTIONS = [Question(id="q-one", text="하나"), Question(id="q-two", text="둘")]


class _Card:
    def __init__(self, detail_id: str) -> None:
        self.detail_id = detail_id


class _Result:
    def __init__(self, status: str, ids: list[str]) -> None:
        self.status = status
        self.results = [_Card(detail_id) for detail_id in ids]


class _Service:
    """조합 하나. 이름에 따라 다른 답을 돌려준다."""

    def __init__(self, name: str) -> None:
        self.name = name

    async def search(self, command):
        return _Result("ok", [f"{self.name}-1"])


@pytest.fixture(autouse=True)
def _no_provider(monkeypatch):
    """조립과 저장소를 가짜로 — 공급자도 저장소도 부르지 않는다.

    질문도 가짜로 둔다: 이제 **데이터베이스**의 정답집에서 오므로, 대역이 없으면 이 시험들이
    운영 클러스터에 붙는다.
    """
    monkeypatch.setattr(evaluate_variants, "get_batch_db", lambda: object())
    monkeypatch.setattr(evaluate_variants, "_questions", lambda db, dataset="": list(QUESTIONS))
    monkeypatch.setattr(
        evaluate_variants, "build_ai_search_service", lambda db, name, **kwargs: _Service(name)
    )


def test_a_comparison_is_written_where_asked(tmp_path, capsys):
    output = tmp_path / "comparison.json"

    code = evaluate_variants.main(["--variants", "a", "b", "--output", str(output)])

    assert code == 0
    written = json.loads(output.read_text(encoding="utf-8"))
    assert written["variants"] == ["a", "b"]
    assert written["comparisons"], "비교한 질문이 없다"
    assert set(written["comparisons"][0]["answers"]) == {"a", "b"}


def test_without_an_output_path_the_comparison_goes_to_stdout(capsys):
    code = evaluate_variants.main(["--variants", "a", "b"])

    assert code == 0
    assert json.loads(capsys.readouterr().out)["variants"] == ["a", "b"]


def test_an_empty_golden_set_is_refused(monkeypatch, capsys):
    """질문이 없는 것을 0으로 넘기면 **비교하지 않았는데 비교했다고 읽힌다.**

    빈 비교표는 "두 조합에 차이가 없다"로 읽히는데, 그것은 아무것도 묻지 않았다는 사실과 다르다.
    """
    monkeypatch.setattr(evaluate_variants, "_questions", lambda db, dataset="": [])

    code = evaluate_variants.main(["--variants", "a", "b"])

    assert code == 2
    assert "품질로 올라간 질문이 없다" in capsys.readouterr().err


def test_one_variant_is_a_normal_round(monkeypatch, capsys):
    """**한 회차 = 한 조합**이 기본 쓰임이다.

    전에는 둘 미만을 거절했다 — "비교"만 상정했기 때문이다. 그런데 조합을 갈아끼워 보는 일은
    보통 하나를 돌려 결과를 보고, 다음 회차에 다른 하나를 돌리는 모양이다. 거절하면 그 쓰임이
    막히고, 사람은 의미 없는 상대를 하나 더 적어 두 배의 호출 비용을 쓴다.
    """
    monkeypatch.setattr(evaluate_variants, "_questions", lambda db, dataset="": list(QUESTIONS))
    monkeypatch.setattr(
        evaluate_variants, "build_ai_search_service", lambda db, name, **kwargs: _Service(name)
    )
    monkeypatch.setattr(evaluate_variants, "get_batch_db", lambda: None)

    code = evaluate_variants.main(["--variants", "baseline"])

    assert code == 0
    assert '"baseline"' in capsys.readouterr().out


def test_a_variant_that_cannot_be_assembled_is_refused(monkeypatch, capsys):
    """조립 실패는 설정 문제다 — 사유를 말하고 끝내야 고치는 사람이 무엇을 고칠지 안다."""

    def failing(db, name):
        raise RuntimeError("그런 변형이 없다")

    monkeypatch.setattr(evaluate_variants, "build_ai_search_service", failing)

    code = evaluate_variants.main(["--variants", "a", "b"])

    assert code == 2
    assert "조합을 조립할 수 없다" in capsys.readouterr().err


def test_identical_answers_are_warned_but_not_failed(monkeypatch, capsys):
    """차이가 없는 것이 사실일 수도 있다 — 실패로 단정하지 않고 **의심할 이유**로 말한다.

    그래도 말해야 한다: 조합이 실제로 갈리지 않았을 때 이 모양이 나오고, 비교표는 정상으로
    보이면서 "차이 없음"이라는 틀린 결론을 자신 있게 내놓는다.
    """
    monkeypatch.setattr(
        evaluate_variants, "build_ai_search_service", lambda db, name, **kwargs: _Service("같음")
    )

    code = evaluate_variants.main(["--variants", "a", "b"])

    assert code == 0
    assert "모든 질문" in capsys.readouterr().err


def test_a_failing_search_is_recorded_not_raised(monkeypatch, capsys):
    """예외로 올리면 변형 하나의 실패가 **나머지 질문의 결과까지** 가져간다."""

    class _Broken:
        async def search(self, command):
            raise RuntimeError("공급자가 거절했다")

    monkeypatch.setattr(
        evaluate_variants,
        "build_ai_search_service",
        lambda db, name, **kwargs: _Broken() if name == "b" else _Service(name),
    )

    code = evaluate_variants.main(["--variants", "a", "b"])
    written = json.loads(capsys.readouterr().out)

    assert code == 0
    answers = written["comparisons"][0]["answers"]
    assert answers["b"] == {"error": "RuntimeError"}
    assert answers["a"]["count"] == 1
