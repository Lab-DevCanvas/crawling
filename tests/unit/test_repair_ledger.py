"""
고리가 돈 회차의 기록이 **모자라면 통과하지 않는지** 고정한다.

왜 필요한가: 기록은 **없어도 아무것도 실패하지 않는다.** 고리는 그대로 돌고 시험은 통과하고
배포도 된다. 빠진 것은 나중에 "그때 왜 그렇게 고쳤지"를 물을 때 드러나고, 그때는 되짚을 방법이
없다. 기록을 남기는 일이 선택이면 바쁜 회차에서 가장 먼저 빠지는 것이 그것이다.
"""

import dataclasses

import pytest

from src.core.services.repair.ledger import (
    ACTOR,
    ChangeRecord,
    ModelStep,
    RepairRun,
    accepted,
    as_audit_detail,
    missing_records,
)
from src.core.types.audit_event import AuditKind

_REASON = "사람인 본문 주소가 공고 페이지와 달라 요약이 비어 있었다"


def _run(**changes) -> RepairRun:
    base = RepairRun(
        trace_id="t-1",
        trigger="COLLECTION_ITEM_DETAIL",
        rule_verdict="collector",
        model_verdict="collector",
        context_read=("src/collectors/job/saramin/parser.py",),
        steps=(ModelStep("분류", "haiku", 120, 40), ModelStep("수정", "opus", 5000, 900)),
        changes=(ChangeRecord("src/collectors/job/saramin/parser.py", "+x", _REASON),),
        tests_passed=True,
        revert_went_red=True,
        deployed=True,
        verified=True,
    )
    return dataclasses.replace(base, **changes)


def test_a_complete_run_is_accepted():
    assert accepted(_run()) == (True, [])


# ── 아홉 항목 ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "blanked",
    [
        {"trace_id": ""},
        {"trigger": ""},
        {"rule_verdict": ""},
        {"model_verdict": ""},
        {"context_read": ()},
        {"steps": ()},
        {"changes": ()},
    ],
)
def test_every_required_record_is_required(blanked):
    """하나씩 비워 보면 전부 걸려야 한다 — 걸리지 않는 항목은 요구된 적이 없는 것이다."""
    assert missing_records(_run(**blanked))


def test_a_change_without_a_reason_is_refused():
    run = _run(changes=(ChangeRecord("src/<어딘가>.py", "+x", "   "),))

    assert any("이어지는지" in reason for reason in missing_records(run))


def test_zero_tokens_is_refused():
    """비용을 비교할 수 없는 회차는 기록이 아니다."""
    run = _run(steps=(ModelStep("분류", "haiku", 0, 0),))

    assert missing_records(run)


# ── 받아들이는 조건 ──────────────────────────────────────────────────


def test_an_unchecked_revert_is_not_accepted():
    """확인하지 않은 시험을 통과로 세면 되돌려 빨개지는지 보는 관문이 사라진다."""
    ok, reasons = accepted(_run(revert_went_red=None))

    assert not ok and any("확인하지 않았다" in reason for reason in reasons)


def test_a_test_that_stays_green_after_the_revert_is_not_accepted():
    """빨개지지 않는 시험은 아무것도 지키지 않으면서 통과만 만든다."""
    ok, reasons = accepted(_run(revert_went_red=False))

    assert not ok and any("아무것도 지키지 않는다" in reason for reason in reasons)


def test_failed_tests_are_not_accepted():
    assert not accepted(_run(tests_passed=False))[0]


def test_a_crossed_fence_is_not_accepted():
    """울타리를 넘은 회차는 다른 것이 다 맞아도 성공이 아니다."""
    ok, reasons = accepted(_run(crossed_fences=("scripts/check_doc_format.py: 읽기 전용",)))

    assert not ok and any("울타리" in reason for reason in reasons)


# ── 남기는 모양 ──────────────────────────────────────────────────────


def test_the_disagreement_itself_is_recorded():
    """어느 쪽이 맞았는지는 나중에 알게 된다 — 그때 이 기록이 없으면 비교할 것이 없다."""
    run = _run(rule_verdict="collector", model_verdict="infra")

    assert run.verdicts_disagree
    assert as_audit_detail(run)["verdicts_disagree"] is True


def test_cost_is_recorded_as_tokens():
    """자격증명마다 과금 체계가 달라, 돈으로만 적으면 두 회차를 비교할 수 없다."""
    detail = as_audit_detail(_run())

    assert detail["total_tokens"] == 120 + 40 + 5000 + 900


def test_the_diff_itself_is_not_put_in_the_ledger():
    """원장은 본문을 담지 않는 자리다. 바뀐 내용은 커밋이 들고 있고, 여기 남기는 것은 **왜**다."""
    detail = as_audit_detail(_run())
    changed = detail["changed"]

    assert changed == [{"path": "src/collectors/job/saramin/parser.py", "rationale": _REASON}]
    assert "diff" not in str(changed)


def test_why_it_was_not_accepted_is_recorded_too():
    """받아들이지 못한 회차가 기록에서 빠지면 가장 보고 싶은 회차가 사라진다."""
    detail = as_audit_detail(_run(tests_passed=False))

    assert detail["accepted"] is False
    assert detail["not_accepted_because"]


# ── 사람 기록과 가리는 수단 ──────────────────────────────────────────


def test_the_loop_writes_its_own_kind_and_actor():
    """한 배포를 사람이 했는지 고리가 했는지는 같은 원장에서 비교해야 답이 나온다."""
    assert AuditKind.REPAIR.value == "repair"
    assert ACTOR
