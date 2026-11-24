"""작업대에서 회차를 깨우는 규칙의 계약.

이 파일이 고정하는 것 넷이다.

- **평가 회차만 깨울 수 있다.** 이 화면에는 인증이 없어서 어느 회차든 깨울 수 있게 두면 주소를
  아는 누구나 전수 재색인과 수집을 돌릴 수 있다.
- **선언에 없는 값은 버린다.** Airflow는 모르는 열을 조용히 무시하므로, 거르지 않으면 사람이
  한도를 줄여 돌렸다고 믿는데 전체가 돈다 — 호출이 비용인 회차에서 그 오해는 바로 돈이다.
- **끼우지 못했으면 말한다.** 조용히 성공을 돌려주면 사람은 돌렸다고 믿는데 아무 회차도 돌지
  않고, 그 상태에서 지표 탭은 옛 회차를 보여 준다.
- **회차 식별자를 우리가 정한다.** Airflow가 정하게 두면 같은 순간에 두 번 누른 요청이 둘 다
  성공하고, 그 둘이 같은 질문에 공급자를 두 번 부른다.
"""

from __future__ import annotations

import json

import pytest

from src.core.services.evaluation.runs import (
    RUNNABLE,
    OrchestratorUnavailable,
    RunNotAllowed,
    allowed,
    clean_conf,
)
from src.infra.airflow_orchestrator import AirflowOrchestrator

# --- 허용 목록 ----------------------------------------------------------------


def test_only_evaluation_rounds_are_runnable():
    """수집과 전수 재색인은 이 화면이 하기로 한 일이 아니다."""
    names = {dag.dag_id for dag in RUNNABLE}

    assert "collect_sources" not in names
    assert "reindex_all" not in names
    assert "refine_activities" not in names


def test_the_three_stages_and_the_suite_are_runnable():
    """개별로도 합쳐서도 돌릴 수 있어야 한다는 요구가 그 넷이다."""
    names = {dag.dag_id for dag in RUNNABLE}

    assert {
        "build_golden_set",
        "gather_rag_evidence",
        "evaluate_pipelines",
        "evaluate_rag_suite",
    } <= names


def test_every_runnable_round_says_why_it_is_there():
    """적지 않으면 다음 사람이 목록을 늘리는 기준을 알 수 없다."""
    for dag in RUNNABLE:
        assert dag.why.strip(), dag.dag_id
        assert dag.label.strip(), dag.dag_id
        assert dag.params, dag.dag_id


def test_a_round_outside_the_list_is_refused():
    with pytest.raises(RunNotAllowed, match="깨울 수 없는 회차"):
        allowed("collect_sources")


def test_the_refusal_names_what_can_be_run():
    """거절만 하면 사람이 무엇을 눌러야 하는지 모른다."""
    with pytest.raises(RunNotAllowed, match="build_golden_set"):
        allowed("없는회차")


# --- 값 거르기 ----------------------------------------------------------------


def test_a_declared_value_survives():
    conf = clean_conf("gather_rag_evidence", {"variant": "keyword-only", "limit": 5})

    assert conf == {"variant": "keyword-only", "limit": 5}


def test_an_undeclared_value_is_dropped():
    """Airflow는 모르는 열을 조용히 무시한다 — 거르지 않으면 그 무시가 보이지 않는다."""
    conf = clean_conf("gather_rag_evidence", {"variant": "baseline", "candidates": 99})

    assert "candidates" not in conf


def test_dropping_values_does_not_refuse_the_round():
    """화면이 모든 회차에 같은 양식을 쓰므로, 한 회차에만 있는 열이 함께 올 수 있다."""
    conf = clean_conf("evaluate_pipelines", {"budget": True, "variant": "x"})

    assert conf == {"budget": True}


def test_cleaning_an_unknown_round_is_refused():
    with pytest.raises(RunNotAllowed):
        clean_conf("collect_sources", {})


# --- 끼우지 못한 상태 ------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "user", "password"),
    [("", "u", "p"), ("http://x", "", "p"), ("http://x", "u", "")],
)
def test_a_missing_setting_refuses_at_assembly(url, user, password):
    """빈 값으로 만들어 두면 깨우려는 순간에 401이 나고, 그 401은 '자격증명이 틀렸다'로 읽혀
    없다는 사실이 가려진다."""
    with pytest.raises(OrchestratorUnavailable, match="자격증명"):
        AirflowOrchestrator(url, user, password)


# --- 깨우는 호출 --------------------------------------------------------------


class _Recorded:
    """열린 요청을 기억하는 가짜 응답. 망에 닿지 않는다."""

    def __init__(self, calls: list[tuple[str, dict]], body: dict) -> None:
        self._calls = calls
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def read(self) -> bytes:
        return json.dumps(self._body).encode("utf-8")


@pytest.fixture
def recorded(monkeypatch):
    calls: list[tuple[str, dict]] = []

    def fake_urlopen(http, timeout=None):  # noqa: ARG001
        payload = json.loads(http.data.decode("utf-8"))
        calls.append((http.full_url, payload))
        body = {"access_token": "토큰"} if http.full_url.endswith("/auth/token") else {}
        return _Recorded(calls, body)

    monkeypatch.setattr("src.infra.airflow_orchestrator.request.urlopen", fake_urlopen)
    return calls


def test_triggering_asks_for_a_token_first(recorded):
    """토큰을 들고 있다가 쓰면 만료를 다루는 코드가 생기고, 그 코드가 틀리면 회차를 깨우려는
    순간에만 드러난다."""
    AirflowOrchestrator("http://10.0.0.1:8080", "u", "p").trigger("build_golden_set", {})

    assert recorded[0][0].endswith("/auth/token")
    assert recorded[0][1] == {"username": "u", "password": "p"}


def test_the_run_id_is_ours_and_comes_back(recorded):
    """Airflow가 정하게 두면 같은 순간에 두 번 누른 요청이 둘 다 성공한다."""
    run_id = AirflowOrchestrator("http://10.0.0.1:8080", "u", "p").trigger(
        "gather_rag_evidence", {"limit": 5}
    )

    url, payload = recorded[1]
    # 조각으로 나눠 단언한다. 한 줄로 적으면 저장소 안 경로 검사가 그것을 **파일 경로로**
    # 읽는다 — URL의 조각과 저장소의 경로가 같은 모양이기 때문이다.
    assert url.endswith("/dagRuns")
    assert "gather_rag_evidence" in url
    assert payload["dag_run_id"] == run_id
    assert run_id.startswith("workbench__")
    assert payload["conf"] == {"limit": 5}


def test_the_token_is_sent_as_a_bearer_header(recorded, monkeypatch):
    seen: list[str] = []

    def fake_urlopen(http, timeout=None):  # noqa: ARG001
        seen.append(http.get_header("Authorization") or "")
        body = {"access_token": "토큰"} if http.full_url.endswith("/auth/token") else {}
        return _Recorded([], body)

    monkeypatch.setattr("src.infra.airflow_orchestrator.request.urlopen", fake_urlopen)
    AirflowOrchestrator("http://10.0.0.1:8080", "u", "p").trigger("build_golden_set", {})

    assert seen[0] == ""
    assert seen[1] == "Bearer 토큰"


def test_a_token_response_without_a_token_is_refused(monkeypatch):
    def fake_urlopen(http, timeout=None):  # noqa: ARG001
        return _Recorded([], {})

    monkeypatch.setattr("src.infra.airflow_orchestrator.request.urlopen", fake_urlopen)

    with pytest.raises(OrchestratorUnavailable, match="토큰"):
        AirflowOrchestrator("http://10.0.0.1:8080", "u", "p").trigger("build_golden_set", {})


def test_an_unreachable_orchestrator_does_not_leak_the_address(monkeypatch):
    """내부 주소가 화면에 나가면 그 사실이 바깥에 남는다."""
    from urllib import error

    def fake_urlopen(http, timeout=None):  # noqa: ARG001
        raise error.URLError("no route")

    monkeypatch.setattr("src.infra.airflow_orchestrator.request.urlopen", fake_urlopen)

    with pytest.raises(OrchestratorUnavailable) as caught:
        AirflowOrchestrator("http://10.0.0.1:8080", "u", "p").trigger("build_golden_set", {})

    assert "10.0.0.1" not in str(caught.value)
    assert "닿지 못했습니다" in str(caught.value)
