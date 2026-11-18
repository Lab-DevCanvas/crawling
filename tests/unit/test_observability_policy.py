"""정책 문서가 **코드와 같은 말을 하는지.**

## 왜 기계가 봐야 하는가

이 정책의 숫자들은 코드에도 있다(보존 기간, 첨부 길이 상한, 다시 보내는 횟수). 두 곳이 어긋나면
**문서 쪽이 믿긴다** — 사람은 코드를 열지 않고 문서를 읽는다. 그러면 "30일 보관"을 믿고 2주 전
기록을 찾다가 없는 것을 찾는 데 시간을 쓴다.

문서가 틀렸다는 사실은 아무것도 실패시키지 않는다. 그래서 기계가 본다.
"""

from __future__ import annotations

import tomllib

import pytest

from scripts.gen_observability_policy import DECLARATION, OUTPUT, main, render
from scripts.orchestration.diagnostics import MAX_FULL_TEXT
from scripts.orchestration.notifications import RETRY_LIMIT
from scripts.orchestration.trace import TRACE_ENV
from src.infra.repositories.audit_repository import _COLLECTION, RETENTION_DAYS
from src.shared.config import Settings


@pytest.fixture
def declaration() -> dict:
    return tomllib.loads(DECLARATION.read_text(encoding="utf-8"))


def test_the_document_matches_the_declaration():
    """드리프트 검사 — 선언을 고치고 다시 생성하지 않으면 여기서 멈춘다."""
    assert OUTPUT.read_text(encoding="utf-8") == render()
    assert main(["--check"]) == 0


def test_the_declaration_points_at_the_document_it_generates(declaration):
    assert declaration["meta"]["generated_doc"] == f"docs/{OUTPUT.name}"


# ---------------------------------------------------------------------------
# 숫자가 같은가
# ---------------------------------------------------------------------------
def test_the_retention_days_match_the_store(declaration):
    assert declaration["retention"]["ledger_days"] == RETENTION_DAYS


def test_the_collection_name_matches_the_store(declaration):
    assert declaration["retention"]["ledger_collection"] == _COLLECTION


def test_the_attachment_limit_matches_the_sender(declaration):
    assert declaration["alerting"]["attachment_limit_characters"] == MAX_FULL_TEXT


def test_the_retry_limit_matches_the_sender(declaration):
    assert declaration["alerting"]["retry_limit"] == RETRY_LIMIT


def test_the_trace_variable_matches_both_sides(declaration):
    """나르는 쪽과 읽는 쪽이 **같은 이름**을 써야 한다 — 다르면 값이 조용히 빈다."""
    assert declaration["trace"]["environment_variable"] == TRACE_ENV
    assert TRACE_ENV.lower().removeprefix("taco_") in Settings.model_fields, (
        "설정에 그 값을 읽는 자리가 없다 — 컨테이너 안의 프로세스가 식별자를 물려받지 못한다"
    )


# ---------------------------------------------------------------------------
# 문서가 실제로 그 질문에 답하는가
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "promise",
    [
        "부른 경로",  # 시작점부터 터진 자리까지
        "첨부",  # 전문을 파일로
        "추적 식별자",  # 찾아갈 손잡이
        "보존",  # 어디에 얼마나
        "가리되 지우지 않는다",  # 비밀값 정책
    ],
)
def test_the_document_answers_what_it_promised(promise):
    """정책이 답하기로 한 질문들 — 한 절이 사라지면 여기서 드러난다."""
    assert promise in OUTPUT.read_text(encoding="utf-8")


def test_the_document_carries_no_operational_details():
    """공개 저장소다 — 주소·명령·호스트 이름은 비밀값 저장소와 운영 문서가 갖는다."""
    text = OUTPUT.read_text(encoding="utf-8")

    assert "discord.com" not in text
    assert "http://" not in text
    assert "gcloud " not in text
