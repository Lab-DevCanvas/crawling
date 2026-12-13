"""색인 회차의 판정과 실패 사유의 계약.

이 파일이 고정하는 것 다섯이다.

- **한 건의 일시 실패로는 빨간불이 켜지지 않는다.** 평소 실패는 수백 건 중 한두 건인데 그때마다
  빨갛게 되면 그 빨간불은 새로 생긴 문제를 더 이상 알려주지 못한다.
- **아무것도 색인하지 못한 회차는 빨간불이다.** 그것은 평소의 한두 건과 섞일 수 없다.
- **사유는 요약에 실려 회차가 끝난 뒤에도 남는다.** 사유는 작업 상태 표에만 있었고 재시도가
  성공하면 지워졌다 — 그래서 빨간불을 보고 할 수 있는 행동이 없었다.
- **최악 크기가 확정돼 있다.** 이 요약은 오케스트레이터의 작업 사이를 건너가 메타데이터
  저장소에 들어간다.
- **두 환경이 같은 글자를 쓴다.** 배선은 `src/`를 불러올 수 없어 키를 글자로 적는다 — 한쪽만
  고치면 사유가 조용히 안 보인다.
"""

from __future__ import annotations

from scripts.orchestration.indexing import (
    ABANDONED_KEY,
    ABANDONED_TRUNCATED_KEY,
    FAILURE_KEY,
    TRUNCATED_KEY,
    abandonment_reason,
    index_advisories,
    index_failure_note,
    index_failure_reason,
)
from src.core.services.search_failures import (
    ABANDONED_KEY as SRC_ABANDONED_KEY,
)
from src.core.services.search_failures import (
    ABANDONED_TRUNCATED_KEY as SRC_ABANDONED_TRUNCATED_KEY,
)
from src.core.services.search_failures import (
    FAILURE_KEY as SRC_FAILURE_KEY,
)
from src.core.services.search_failures import (
    MAX_KIND_CHARS,
    MAX_KINDS,
    MAX_SAMPLE_CHARS,
    MAX_SAMPLES,
    MAX_STAGE_CHARS,
    FailureLedger,
)
from src.core.services.search_failures import (
    TRUNCATED_KEY as SRC_TRUNCATED_KEY,
)


def _ledger(*failures: tuple[str, str, str]) -> dict[str, object]:
    ledger = FailureLedger()
    for kind, stage, item_id in failures:
        ledger.record(kind=kind, stage=stage, item_id=item_id)
    return dict(ledger.payload())


# --- 두 환경이 같은 글자를 쓴다 --------------------------------------------------


def test_both_sides_name_the_same_keys():
    """배선은 `src/`를 불러올 수 없어 키를 글자로 적는다 — 한쪽만 고치면 사유가 안 보인다."""
    assert FAILURE_KEY == SRC_FAILURE_KEY
    assert TRUNCATED_KEY == SRC_TRUNCATED_KEY
    assert ABANDONED_KEY == SRC_ABANDONED_KEY
    assert ABANDONED_TRUNCATED_KEY == SRC_ABANDONED_TRUNCATED_KEY


# --- 판정 ----------------------------------------------------------------------


def test_one_transient_failure_is_not_a_red_light():
    """늘 울리는 관문은 한 달 안에 꺼진다 — 포기 알림이 그 자리를 대신 지킨다."""
    record = {"exit_code": 0, "received": 267, "done": 266, "failed": 1}

    assert index_failure_reason(record) == ""


def test_a_transient_failure_is_still_written_down():
    """사유 없이 개수만 말하면 회차가 끝난 뒤 그것을 읽을 자리가 없다."""
    record = {"exit_code": 0, "done": 266, "failed": 1} | _ledger(
        ("AIProviderError:429", "embed", "bokjiro:B1")
    )

    note = index_failure_note(record)
    assert "1건이 실패했고" in note
    assert "AIProviderError:429" in note
    assert "bokjiro:B1" in note


def test_a_round_that_indexed_nothing_is_a_red_light():
    """공급자가 죽은 회차는 평소의 한두 건과 섞일 수 없다."""
    record = {"exit_code": 0, "done": 0, "failed": 40} | _ledger(
        ("AIProviderError:503", "embed", "bokjiro:B1")
    )

    reason = index_failure_reason(record)
    assert "한 건도 들어가지 못했다" in reason
    assert "AIProviderError:503" in reason


def test_a_round_that_indexed_nothing_is_not_also_a_note():
    """같은 사건이 빨간불과 경고로 두 번 보이면 사람이 둘로 읽는다."""
    record = {"exit_code": 0, "done": 0, "failed": 40}

    assert index_failure_note(record) == ""


def test_a_broken_run_still_wins():
    """실행 자체가 깨진 것은 집계가 무슨 말을 하든 빨간불이다."""
    record = {"exit_code": 1, "done": 10, "failed": 0}

    assert "종료 코드 1" in index_failure_reason(record)


def test_a_clean_round_says_nothing():
    record = {"exit_code": 0, "done": 267, "failed": 0, "deferred": 0}

    assert index_failure_reason(record) == ""
    assert index_failure_note(record) == ""
    assert index_advisories(record) == ()


def test_abandonment_stays_a_warning_not_a_red_light():
    """사람이 손대야 하는 유일한 상태이고, 그것이 일시 실패를 내릴 수 있는 근거다."""
    record = {"exit_code": 0, "done": 5, "failed": 1, "abandoned": 1}

    assert abandonment_reason(record) != ""
    assert index_failure_reason(record) == ""


def test_the_advisories_put_the_queue_before_the_failures():
    """'이번에 못 한 일'과 '이번에 틀어진 일'이 순서로 구분된다."""
    record = {"exit_code": 0, "done": 5, "failed": 1, "deferred": 12}

    lines = index_advisories(record)
    assert len(lines) == 2
    assert "12" in lines[0]
    assert "1건이 실패했고" in lines[1]


# --- 요약에 담는 모양 ------------------------------------------------------------


def test_failures_of_one_kind_are_grouped():
    """건마다 남기면 공급자 장애 회차의 요약이 통째로 비대해진다."""
    payload = _ledger(
        ("AIProviderError:429", "embed", "a:1"),
        ("AIProviderError:429", "embed", "a:2"),
        ("ValueError", "finish", "a:3"),
    )

    kinds = payload[FAILURE_KEY]
    assert [one["count"] for one in kinds] == [2, 1]
    assert kinds[0]["samples"] == ["a:1", "a:2"]


def test_only_a_few_samples_are_kept():
    payload = _ledger(*[("AIProviderError:429", "embed", f"a:{n}") for n in range(10)])

    assert len(payload[FAILURE_KEY][0]["samples"]) == MAX_SAMPLES
    assert payload[FAILURE_KEY][0]["count"] == 10


def test_the_weakest_signal_is_what_gets_cut():
    """잘리는 쪽이 센 신호면 요약이 진단을 잃는다."""
    failures = [(f"Kind{n}", "embed", f"a:{n}") for n in range(MAX_KINDS + 2)]
    payload = _ledger(*failures, ("Kind0", "embed", "a:x"))

    kinds = payload[FAILURE_KEY]
    assert len(kinds) == MAX_KINDS
    assert kinds[0]["kind"] == "Kind0"
    assert payload[TRUNCATED_KEY] == 2


def test_the_cut_is_admitted():
    """적지 않으면 읽는 사람이 이게 전부라고 믿는다."""
    payload = _ledger(*[(f"Kind{n}", "embed", f"a:{n}") for n in range(MAX_KINDS + 1)])

    assert payload[TRUNCATED_KEY] == 1
    assert "1종류가 더 있다" in index_failure_note({"failed": 6, "done": 1} | payload)


def test_counting_does_not_stop_at_the_cap():
    """세는 것이 상한의 함수가 되면 '몇 건 실패했나'가 상한에 따라 달라진다."""
    ledger = FailureLedger()
    for n in range(MAX_KINDS + 5):
        ledger.record(kind=f"Kind{n}", stage="embed", item_id=f"a:{n}")

    payload = ledger.payload()
    assert payload[TRUNCATED_KEY] == 5


def test_a_long_value_is_clipped_not_dropped():
    """한 칸을 버리면 그 종류가 통째로 안 보인다 — 자르기는 뜻을 잃지 않는다."""
    payload = _ledger(("K" * 200, "S" * 200, "a" * 200))

    one = payload[FAILURE_KEY][0]
    assert len(one["kind"]) == MAX_KIND_CHARS
    assert len(one["stage"]) == MAX_STAGE_CHARS
    assert len(one["samples"][0]) == MAX_SAMPLE_CHARS


def test_the_worst_case_size_stays_under_two_kilobytes():
    """이 요약은 작업 사이를 건너가 메타데이터 저장소에 들어간다."""
    import json

    ledger = FailureLedger()
    for kind in range(MAX_KINDS + 3):
        for sample in range(MAX_SAMPLES + 2):
            ledger.record(
                kind=f"{'K' * MAX_KIND_CHARS}{kind}",
                stage="S" * MAX_STAGE_CHARS,
                item_id=f"{'a' * MAX_SAMPLE_CHARS}{sample}",
            )

    assert len(json.dumps(ledger.payload(), ensure_ascii=False)) < 2048


def test_an_empty_round_still_carries_the_keys():
    """키 유무를 가려야 하면 한 번 빠뜨린 자리에서 사유가 조용히 안 보인다."""
    payload = _ledger()

    assert payload[FAILURE_KEY] == []
    assert payload[TRUNCATED_KEY] == 0


# --- 배선까지 닿는가 ------------------------------------------------------------
#
# 이 묶음이 있는 이유: `abandoned`는 요약에 제대로 실리고 있었는데 **배선이 읽기 전에
# 버려졌다**(그 키가 통과 목록에 없었다). 그래서 포기 알림이 한 번도 울리지 않았다. 세는
# 쪽만 시험하면 그 구멍이 다시 열린다.


def test_the_parser_keeps_the_abandoned_count():
    """세는 쪽이 올려도 배선이 버리면 포기 알림은 울리지 않는다."""
    import json

    from scripts.orchestration.indexing import CommandResult, parse_summary

    payload = {
        "received": 5,
        "done": 4,
        "failed": 1,
        "embedded": 4,
        "reused": 0,
        "deferred": 0,
        "abandoned": 1,
        FAILURE_KEY: [],
        TRUNCATED_KEY: 0,
        ABANDONED_KEY: [],
        ABANDONED_TRUNCATED_KEY: 0,
    }
    parsed = parse_summary(CommandResult(exit_code=0, stdout=json.dumps(payload) + "\n"))

    assert parsed["abandoned"] == 1
    assert abandonment_reason(parsed) != ""


def test_the_parser_keeps_the_reason_table():
    import json

    from scripts.orchestration.indexing import CommandResult, parse_summary

    payload = {
        "received": 1,
        "done": 0,
        "failed": 1,
        "embedded": 0,
        "reused": 0,
        "deferred": 0,
        "abandoned": 0,
    } | _ledger(("AIProviderError:429", "embed", "bokjiro:B1"))
    parsed = parse_summary(CommandResult(exit_code=0, stdout=json.dumps(payload) + "\n"))

    assert "AIProviderError:429" in index_failure_reason(parsed)


def test_a_summary_without_the_reason_table_is_refused():
    """조용히 빈 표로 읽으면 '사유가 없었다'와 '사유를 못 받았다'가 같은 모양이 된다."""
    import json

    from scripts.orchestration.indexing import CommandResult, MalformedSummary, parse_summary

    payload = {
        "received": 1,
        "done": 1,
        "failed": 0,
        "embedded": 1,
        "reused": 0,
        "deferred": 0,
        "abandoned": 0,
    }
    try:
        parse_summary(CommandResult(exit_code=0, stdout=json.dumps(payload) + "\n"))
    except MalformedSummary as error:
        assert "실패 사유 표" in str(error)
    else:  # pragma: no cover - 거절하지 않으면 그 자체가 결함이다
        raise AssertionError("사유 표가 없는 요약을 거절해야 한다")


def test_tables_from_several_passes_stay_within_the_cap():
    """한 회차가 큐를 다 비우지 못해 여러 번 돌리므로, 이어 붙이면 최악 크기가 깨진다."""
    from scripts.orchestration.indexing import _add

    total: dict[str, object] = {
        "received": 0,
        "done": 0,
        "failed": 0,
        "embedded": 0,
        "reused": 0,
        "deferred": 0,
        "abandoned": 0,
        FAILURE_KEY: [],
        TRUNCATED_KEY: 0,
        ABANDONED_KEY: [],
        ABANDONED_TRUNCATED_KEY: 0,
    }
    for start in range(3):
        one = dict.fromkeys(
            ("received", "done", "failed", "embedded", "reused", "deferred", "abandoned"), 0
        )
        _add(
            total,
            {**one, **_ledger(*[(f"Kind{n}", "embed", f"a:{n}") for n in range(start, start + 4)])},
        )

    kinds = total[FAILURE_KEY]
    assert isinstance(kinds, list)
    assert len(kinds) <= MAX_KINDS
    # 같은 종류가 여러 회차에 나왔으면 건수가 합쳐진다 — 따로 세면 "한 번뿐"으로 보인다.
    assert max(int(one["count"]) for one in kinds) == 3


# --- 포기 알림이 어느 단계에서 왜 포기했는지 말한다 ----------------------------------


def _marked(*failures: tuple[str, str, str, str, bool]) -> dict[str, object]:
    """사유 원장을 채운다 — (종류, 단계, 식별자, 메시지, 포기했는가)."""
    ledger = FailureLedger()
    for kind, stage, item_id, message, abandoned in failures:
        ledger.record(kind=kind, stage=stage, item_id=item_id, message=message, abandoned=abandoned)
    return dict(ledger.payload())


class TestWhatThePublishedAbandonmentSays:
    """이 묶음이 지키는 요구: 알림이 "실패함"에서 끝나지 않고 **어느 단계에서 왜**를 말한다."""

    def _record(self) -> dict[str, object]:
        return {
            "received": 9,
            "done": 6,
            "failed": 3,
            "embedded": 6,
            "reused": 0,
            "deferred": 2,
            "abandoned": 1,
            "exhausted": False,
            "passes": 1,
            **_marked(
                ("AIProviderError:503", "embedding", "linkareer:1", "quota exceeded", True),
                ("TimeoutError", "source_read", "allcon:7", "read timed out", False),
            ),
        }

    def test_the_reason_names_the_stage_and_the_message(self):
        reason = abandonment_reason(self._record())

        assert "1건을 포기했다" in reason
        # 요구의 알맹이 — 단계와 메시지가 함께 와야 어디를 볼지 정할 수 있다.
        assert "embedding 단계" in reason
        assert "quota exceeded" in reason

    def test_the_reason_leaves_out_failures_that_were_not_abandoned(self):
        """포기분만 본론에 둔다 — 정황을 섞으면 "이 건이 왜 포기됐나"가 흐려진다."""
        reason = abandonment_reason(self._record())

        assert "TimeoutError" not in reason

    def test_nothing_is_dropped_when_the_box_cannot_hold_it(self):
        """상자에서 밀린 겹은 **전문 첨부**에 그대로 있다 — 버리면 사후 조회도 못 한다."""
        from scripts.orchestration.indexing import abandonment_report

        report = abandonment_report(self._record(), context=("추적: t-1",))

        assert report is not None
        # 본론은 상자에.
        assert any("embedding 단계" in line for line in report.summary)
        # 정황과 경고는 첨부에.
        assert "TimeoutError" in report.full
        assert "read timed out" in report.full
        assert "미뤄졌다" in report.full
        assert "추적: t-1" in report.full

    def test_there_is_no_report_when_nothing_was_abandoned(self):
        """포기가 없으면 보고도 없다 — 빈 보고를 보내면 평소마다 알림이 울린다."""
        from scripts.orchestration.indexing import abandonment_report

        assert abandonment_report({**self._record(), "abandoned": 0}) is None


def test_a_summary_without_the_abandoned_table_still_parses():
    """포기 표는 뒤에 생겼고, 요약을 내놓는 쪽은 **다른 기계의 컨테이너**다.

    두 기계는 따로 배포되므로 오케스트레이터가 먼저 올라가는 창이 늘 있다. 그 창에서 거절하면
    **모든 색인 회차가 죽는다** — 사유를 더 싣겠다고 한 변경이 회차를 전부 멈추는 것은
    그 변경이 막으려던 것보다 나쁘다. 포기 건수는 수치로 오므로 알림은 그대로 울린다.
    """
    import json

    from scripts.orchestration.indexing import CommandResult, parse_summary

    old = {
        "received": 5,
        "done": 4,
        "failed": 1,
        "embedded": 4,
        "reused": 0,
        "deferred": 0,
        "abandoned": 1,
        "failure_kinds": [],
        "failure_kinds_truncated": 0,
    }

    record = parse_summary(CommandResult(exit_code=0, stdout=json.dumps(old)))

    assert record["abandoned"] == 1
    assert record[ABANDONED_KEY] == []
    # 그래도 포기 알림은 울린다 — 건수가 조건이고, 사유만 비어 있다.
    assert abandonment_reason(record)
