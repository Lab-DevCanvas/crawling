"""
규칙 쪽 분류가 **무엇을 수정 대상에서 빼는지** 고정한다.

왜 이 분류가 중요한가: 분류가 느슨하면 고리는 고칠 것이 아닌 것을 고치러 간다. 그중 가장 위험한
자리가 **서버가 제대로 거절한 요청**이다 — 그것을 "고치라"고 넘기면 고리가 통과시킬 수 있는 가장
싼 길이 그 검사를 약화시키는 것이고, 그러면 오류는 사라지고 울타리도 사라진다.

자유 텍스트 로그를 보지 않는다. 문구가 바뀌어도 `code`는 그대로이므로 불필요하고 중복적인 검지가
생기지 않는다.
"""

import importlib
import pkgutil

import pytest

import src.shared.errors as errors_package
from src.core.services.repair.classify import Signal, Verdict, agreed, classify
from src.shared.errors.base import AppError


def _all_declared_errors() -> list[type[AppError]]:
    """저장소가 선언한 모든 도메인 예외. 하나라도 분류되지 않으면 그 고장은 가려지지 않는다."""
    found: list[type[AppError]] = []
    for module in pkgutil.iter_modules(errors_package.__path__):
        imported = importlib.import_module(f"src.shared.errors.{module.name}")
        for name in dir(imported):
            candidate = getattr(imported, name)
            if (
                isinstance(candidate, type)
                and issubclass(candidate, AppError)
                and candidate.__module__ == imported.__name__
            ):
                found.append(candidate)
    return found


# ── 거절은 고칠 것이 아니다 ──────────────────────────────────────────


@pytest.mark.parametrize("status", [400, 401, 403, 404, 409, 422])
def test_a_correct_refusal_is_not_a_repair_target(status):
    """서버가 약속대로 거절한 것이다. 고치려 들면 그 검사를 약화시키게 된다."""
    assert classify(Signal(code="X", http_status=status)) is Verdict.REFUSAL


def test_the_model_cannot_open_the_refusal_fence():
    """모형이 코드 결함이라 해도 가지 않는다 — 그 자리의 가장 싼 길이 검사 약화다."""
    allowed, why = agreed(Verdict.REFUSAL, Verdict.CODE)

    assert not allowed and "약화" in why


def test_the_rule_cannot_open_it_either():
    allowed, _ = agreed(Verdict.CODE, Verdict.REFUSAL)

    assert not allowed


# ── 환경은 코드를 고쳐서 낫지 않는다 ─────────────────────────────────


@pytest.mark.parametrize("status", [429, 502, 503, 504])
def test_limits_and_outages_are_not_repair_targets(status):
    """재시도 횟수를 늘리거나 한도 검사를 지우는 쪽으로 가면 고장을 숨긴다."""
    assert classify(Signal(code="X", http_status=status)) is Verdict.ENVIRONMENT


def test_a_broken_declaration_is_a_repair_target():
    """설정이 잘못된 것은 저장소 안에 고칠 것이 있다."""
    assert classify(Signal(code="CONFIGURATION_INVALID", http_status=500)) is Verdict.CODE


def test_a_broken_declaration_stays_a_target_even_at_an_environment_status():
    """상태코드가 503이어도 고칠 것은 저장소 안에 있다."""
    assert classify(Signal(code="CONFIGURATION_INVALID", http_status=503)) is Verdict.CODE


# ── 수집 실패는 종류로 가린다 ────────────────────────────────────────


def test_a_permanent_collection_failure_is_a_repair_target():
    """사이트 구조가 바뀌어 파싱이 깨진 경우가 여기다."""
    signal = Signal(code="COLLECTION_ITEM_DETAIL", http_status=500, details={"kind": "permanent"})

    assert classify(signal) is Verdict.CODE


def test_a_transient_collection_failure_is_not():
    """다음 회차에 나으므로 고칠 것이 없다."""
    signal = Signal(code="COLLECTION_ITEM_DETAIL", http_status=500, details={"kind": "transient"})

    assert classify(signal) is Verdict.ENVIRONMENT


def test_a_collection_failure_without_a_kind_is_not_guessed_as_a_target():
    """종류를 모르면 코드 대상으로 보지 않는다 — 수집 실패의 대부분이 일시적이다."""
    assert classify(Signal(code="COLLECTION_ITEM_DETAIL", http_status=500)) is Verdict.ENVIRONMENT


# ── 모르는 오류 ──────────────────────────────────────────────────────


def test_an_error_from_outside_the_hierarchy_is_attempted():
    """기반 우선순위가 사람 개입 최소화이므로, 애매하면 범위를 묶은 채로 시도한다."""
    assert classify(Signal(exception="KeyError")) is Verdict.CODE


def test_a_server_fault_is_attempted():
    assert classify(Signal(code="INTERNAL_ERROR", http_status=500)) is Verdict.CODE


# ── 선언된 모든 예외가 분류된다 ──────────────────────────────────────


def test_every_declared_error_gets_a_verdict():
    """분류되지 않는 고장이 하나라도 있으면 그 고장은 고리에서 보이지 않는다."""
    declared = _all_declared_errors()

    assert len(declared) >= 30, "예외를 거의 찾지 못했다 — 이 시험의 전제가 깨졌다"
    for error in declared:
        verdict = classify(Signal(code=error.code, http_status=error.http_status))
        assert isinstance(verdict, Verdict), error


def test_the_class_name_does_not_decide():
    """이름은 문구처럼 바뀐다 — 판정이 이름을 보면 바뀌는 순간 검지가 조용히 어긋난다."""
    one = classify(Signal(code="INTERNAL_ERROR", http_status=500, exception="KeyError"))
    other = classify(Signal(code="INTERNAL_ERROR", http_status=500, exception="그 밖의 이름"))

    assert one is other


@pytest.mark.parametrize("status", [402, 408, 507, 511])
def test_a_machine_or_billing_failure_is_not_a_repair_target(status):
    """결제·시간 초과·저장 공간·망 인증은 **코드를 고쳐서 낫지 않는다.**

    402가 이 목록에 있는 이유: Google AI가 402로 거절해 색인 200건이 통째로 실패한 날이 있었고,
    그때 이 분류가 상태코드를 **열거**하고 있어서 402는 어느 집합에도 없었다 — 결제 문제를
    "고치라"고 고리에 넘기면, 고리가 할 수 있는 일은 돈을 내는 것이 아니라 그 호출을 지우거나
    실패를 삼키는 것뿐이다.
    """
    assert classify(Signal(http_status=status)) is Verdict.ENVIRONMENT


@pytest.mark.parametrize("status", [405, 410, 413, 415, 423, 428, 431, 451])
def test_a_refusal_nobody_listed_is_still_a_refusal(status):
    """적어 두지 않은 4xx도 거절이다.

    여섯 개만 적어 두었던 동안 나머지 4xx는 "모르는 오류"로 떨어져 **코드 대상**이 됐다. 거절을
    고치려 들면 고리가 통과시킬 수 있는 가장 싼 길은 그 검사를 약화시키는 것이므로, 다음에 생길
    4xx도 처음부터 이쪽에 떨어져야 한다.
    """
    assert classify(Signal(http_status=status)) is Verdict.REFUSAL


def test_our_own_server_error_is_still_attempted():
    """500은 **이 서버가 실패한 것**이다 — 범위로 가르기 시작한 뒤에도 그대로 시도한다."""
    assert classify(Signal(http_status=500)) is Verdict.CODE
