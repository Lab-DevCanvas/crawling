"""정책 문서가 **코드와 같은 말을 하는지.**

## 왜 기계가 봐야 하는가

이 정책의 숫자들은 코드에도 있다(보존 기간, 첨부 길이 상한, 다시 보내는 횟수). 두 곳이 어긋나면
**문서 쪽이 믿긴다** — 사람은 코드를 열지 않고 문서를 읽는다. 그러면 "30일 보관"을 믿고 2주 전
기록을 찾다가 없는 것을 찾는 데 시간을 쓴다.

문서가 틀렸다는 사실은 아무것도 실패시키지 않는다. 그래서 기계가 본다.
"""

from __future__ import annotations

import ast
import tomllib
from pathlib import Path

import pytest

from scripts.gen_observability_policy import DECLARATION, OUTPUT, boundaries, main, render
from scripts.orchestration.diagnostics import MAX_FULL_TEXT
from scripts.orchestration.notifications import RETRY_LIMIT
from scripts.orchestration.trace import TRACE_ENV
from src.core.types.audit_event import AuditKind, AuditOutcome
from src.infra.repositories.audit_repository import _COLLECTION, RETENTION_DAYS
from src.shared.config import Settings

CRAWLING_ROOT = Path(__file__).resolve().parents[2]

#: 감사 종류를 **쓰는** 코드를 찾는 범위. 시험은 쓰임의 근거가 못 되므로 범위에 넣지 않는다.
WRITER_ROOTS = ("src", "scripts")

#: 원장에 **쓰지 않는** 자리. 열거형을 정의하는 자리, 세는 자리, 그리고 저장된 문서를 값으로
#: 바꾸는 자리다 — 읽는 쪽이 고르는 기본값은 쓰임이 아니므로 여기서 빼야 한다. 빼지 않으면
#: "읽기 실패의 표시"가 쓰임으로 보여, 쓰는 자리가 없다는 사실을 아무것도 확인하지 못한다.
LEDGER_READER = "src/infra/repositories/audit_repository.py"
WRITER_EXCLUDED = (
    "src/core/types/audit_event.py",
    "scripts/daily_digest.py",
    LEDGER_READER,
)


def _kinds_used_in(source: str) -> set[str]:
    """그 파일의 **코드가** 쓰는 감사 종류 이름들.

    정규식으로 찾던 것을 구문 나무로 바꿨다. 글자로 찾으면 독스트링 산문에 적힌
    `AuditKind.REPAIR` 한 줄이 쓰임으로 세어진다 — 2026-12-12에 실제로 그랬다. 쓰는 자리가
    없는 종류가 선언에 들어가고, 아래 시험은 그것을 통과시켰다."""
    used: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "AuditKind"
        ):
            used.add(node.attr)
    return used


def _writer_sources() -> dict[str, set[Path]]:
    """감사 종류 이름 → 그 종류를 쓰는 파일들.

    글자가 아니라 `AuditKind.<이름>` 꼴로 찾는다 — 저장된 값(`"round"`)으로 찾으면 주석이나
    선언 인용까지 쓰임으로 보고, 그러면 쓰는 자리가 없는 종류가 통과한다.
    """
    found: dict[str, set[Path]] = {}
    for root in WRITER_ROOTS:
        for path in sorted((CRAWLING_ROOT / root).rglob("*.py")):
            relative = path.relative_to(CRAWLING_ROOT).as_posix()
            if relative in WRITER_EXCLUDED:
                continue
            for name in _kinds_used_in(path.read_text(encoding="utf-8")):
                found.setdefault(name, set()).add(path)
    return found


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
def test_the_declared_boundaries_are_the_kinds_the_code_writes(declaration):
    """선언의 경계 목록과 **쓰기가 있는 종류**가 같아야 한다.

    둘이 어긋나는 두 방향 모두 거짓을 만든다. 쓰지 않는 경계를 선언하면 하루 요약에 영원히
    나타나지 않는 줄을 약속하고(실제로 `remote`·`deploy`가 그랬다 — 원장 3,450건이 전부
    `request`였다), 선언하지 않은 종류를 쓰면 요약에 설명 없는 줄이 나타난다.
    """
    declared = {str(one["kind"]) for one in boundaries(declaration)}
    unreadable = str(declaration["scope"]["unreadable_kind"])
    written = {AuditKind[name].value for name in _writer_sources()}

    assert declared == written, (
        f"선언의 경계와 쓰기가 있는 종류가 다르다 — 선언={sorted(declared)}, 쓰임={sorted(written)}"
    )
    assert declared | {unreadable} == {kind.value for kind in AuditKind}, (
        "열거형에 선언도 쓰임도 없는 종류가 있다"
    )


def test_the_unreadable_kind_is_only_what_the_reader_falls_back_to(declaration):
    """읽기 실패의 표시는 **읽는 쪽만** 고른다.

    쓰는 자리가 생기면 그 줄이 뜻을 잃는다 — 요약에 보여도 "알아보지 못한 기록이 있다"인지
    "그 경계가 돌았다"인지 가릴 수 없다. 반대로 읽는 쪽이 그것을 고르지 않으면, 읽지 못한
    기록이 흔한 종류에 섞여 **사실이 사라진다**(실제로 `request`로 읽고 있었다).
    """
    name = AuditKind(str(declaration["scope"]["unreadable_kind"])).name
    reader = (CRAWLING_ROOT / LEDGER_READER).read_text(encoding="utf-8")

    assert name not in _writer_sources(), "원장에 그 종류를 쓰는 자리가 있다"
    assert f"AuditKind.{name}" in reader, "읽는 쪽이 그 종류를 기본값으로 고르지 않는다"


@pytest.mark.parametrize("boundary_index", (0, 1))
def test_each_boundary_records_the_start_it_declared(declaration, boundary_index):
    """ "시작도 남긴다"가 그 경계에서 실제로 참인가.

    하루 요약의 "끝나지 않음"은 시작을 남기는 경계에서만 뜻을 갖는다. 남기지 않는 경계에 그
    수를 약속하면 그 줄이 영구히 0이고, 0은 "끝없는 일이 없다"로 읽힌다 — 실제로 요청 종류의
    그 수가 늘 0이었는데 선언은 "시작도 남긴다"고 단언하고 있었다.
    """
    one = boundaries(declaration)[boundary_index]
    writers = _writer_sources()[AuditKind(str(one["kind"])).name]
    writes_start = any(
        f"AuditOutcome.{AuditOutcome.STARTED.name}" in path.read_text(encoding="utf-8")
        for path in writers
    )

    assert writes_start is bool(one["records_start"]), (
        f"`{one['kind']}`의 선언과 코드가 다르다 — 선언={one['records_start']}, "
        f"코드={writes_start} ({sorted(path.name for path in writers)})"
    )


def test_the_retention_days_match_the_store(declaration):
    assert declaration["retention"]["ledger_days"] == RETENTION_DAYS


def test_the_machine_retention_matches_the_script_that_owns_it(declaration):
    """기계 쪽 보관 값은 그 스크립트가 소유한다 — 숫자만 적어 두고 검사가 없는 것이 가장 나쁘다.

    전에는 선언이 "14일"이라는 **세 번째 숫자**를 들고 있었다. 실제 값은 한 달 보관과 500MB
    상한이고, 어느 시험도 둘을 대조하지 않았다 — 그래서 문서 쪽이 믿기고 사람이 지난달 기록을
    찾으러 갔다.
    """
    section = declaration["retention"]
    script = (CRAWLING_ROOT / str(section["machine_owner"])).read_text(encoding="utf-8")

    for key in ("machine_retention", "machine_size_cap"):
        assert str(section[key]) in script, (
            f"선언의 `{key}`({section[key]})가 그 스크립트에 없다 — 둘 중 하나가 늙었다"
        )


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


def test_the_incident_retention_in_the_declaration_is_what_the_code_does():
    """숫자를 두 곳에 적으면 한쪽만 고쳐도 아무것도 깨지지 않는다 — 그때 문서가 거짓이 된다."""
    from scripts.orchestration import incidents

    section = tomllib.loads(DECLARATION.read_text(encoding="utf-8"))["retention"]

    assert section["incident_days"] == incidents.RETENTION_DAYS
    assert section["incident_file"] == incidents.DEFAULT_LEDGER.name
    assert section["incident_owner"] == "scripts/orchestration/incidents.py"
