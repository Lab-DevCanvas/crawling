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


# ---------------------------------------------------------------------------
# 회차가 **어디로 나가는가** — 파일·저장소·알림
# ---------------------------------------------------------------------------
@pytest.fixture
def ready(monkeypatch):
    """질문과 조합이 준비된 회차 — 바깥으로 나가는 길만 시험이 지켜본다."""
    monkeypatch.setattr(evaluate_variants, "_questions", lambda db, dataset="": list(QUESTIONS))
    monkeypatch.setattr(
        evaluate_variants, "build_ai_search_service", lambda db, name, **kwargs: _Service(name)
    )
    monkeypatch.setattr(evaluate_variants, "get_batch_db", lambda: None)
    monkeypatch.setattr(evaluate_variants, "_store", lambda db, record, dataset: None)
    return monkeypatch


def test_the_result_can_be_written_to_a_file(ready, tmp_path):
    """자세한 것은 파일이 갖는다 — 질문별로 어느 공고를 골랐는지 전부."""
    output = tmp_path / "회차.json"

    code = evaluate_variants.main(["--variants", "baseline", "--output", str(output)])

    assert code == 0
    assert "baseline" in output.read_text(encoding="utf-8")


def test_a_failure_to_store_does_not_fail_the_round(ready, capsys):
    """회차는 이미 돌았고 호출 비용도 이미 썼다 — 담지 못해서 다시 돌리면 비용을 두 번 쓴다."""

    def boom(db, record, dataset):
        raise RuntimeError("저장소가 죽었다")

    ready.setattr(evaluate_variants, "_store", boom)

    code = evaluate_variants.main(["--variants", "baseline"])

    assert code == 0
    assert "남기지 못했다" in capsys.readouterr().err


def test_the_summary_is_sent_when_asked(ready, capsys):
    sent: list[tuple] = []
    ready.setattr(evaluate_variants, "notify", lambda *args: _Delivery(sent, args))

    code = evaluate_variants.main(["--variants", "baseline", "--summary"])

    assert code == 0
    assert sent, "요약을 보내지 않았다"
    assert "요약 알림" in capsys.readouterr().out


class _Delivery:
    value = "sent"

    def __init__(self, sent: list[tuple], args: tuple) -> None:
        sent.append(args)


def test_the_summary_says_when_there_are_no_labels(ready):
    """지표가 없는 회차를 "0점"으로 요약하면 라벨을 붙이는 동안 모든 조합이 나빠 보인다."""
    sent: list[tuple] = []
    ready.setattr(evaluate_variants, "notify", lambda *args: _Delivery(sent, args))

    evaluate_variants.main(["--variants", "baseline", "--summary"])

    body = "\n".join(sent[0][2])
    assert "지표는 재지 않았다" in body


def test_an_unknown_dataset_is_refused(ready, capsys):
    """모르는 묶음으로 조용히 기본값을 쓰면 "다른 것으로 쟀다고 생각했는데 같은 것"이 된다."""
    from src.core.services.evaluation.dataset_catalog import DatasetDeclarationError

    def refusing(db, dataset=""):
        raise DatasetDeclarationError("질문 묶음 '없음'이 선언에 없다")

    ready.setattr(evaluate_variants, "_questions", refusing)

    code = evaluate_variants.main(["--variants", "baseline", "--dataset", "없음"])

    assert code == 2
    assert "질문 묶음을 읽을 수 없다" in capsys.readouterr().err


def test_the_limit_cuts_the_question_list(ready, capsys):
    """호출이 곧 비용이라 줄여 보는 길이 있어야 한다."""
    evaluate_variants.main(["--variants", "baseline", "--limit", "1"])

    assert '"questions": 1' in capsys.readouterr().out


def test_the_round_is_stored_by_default(monkeypatch, tmp_path):
    """쌓이는 자리가 없으면 "어제 회차와 견주기"가 불가능해진다."""
    stored: list[tuple] = []
    monkeypatch.setattr(evaluate_variants, "_questions", lambda db, dataset="": list(QUESTIONS))
    monkeypatch.setattr(
        evaluate_variants, "build_ai_search_service", lambda db, name, **kwargs: _Service(name)
    )
    monkeypatch.setattr(evaluate_variants, "get_batch_db", lambda: None)
    monkeypatch.setattr(
        evaluate_variants, "_store", lambda db, record, dataset: stored.append((record, dataset))
    )

    evaluate_variants.main(["--variants", "baseline"])

    assert stored, "기본인데 남기지 않았다"


def test_storing_can_be_turned_off(ready, capsys):
    evaluate_variants.main(["--variants", "baseline", "--no-store"])

    assert "저장소에 남겼다" not in capsys.readouterr().out
