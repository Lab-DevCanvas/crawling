"""
`scripts/verify_deployment.py`의 컬렉션 분류 계약 테스트.

역할/범위: 배포된 서버에 붙는 검증 스크립트 전체를 여기서 돌리지는 않는다(네트워크와 운영
MongoDB가 필요하다). 대신 **실제 DB 없이 검증할 수 있는 부분**인 컬렉션 분류만 고정한다.

이 분류가 왜 테스트 대상인가: 최신본(`raw_<source>`)과 버전 이력(`raw_<source>_versions`)은
불변식이 정반대다 — 최신본은 `source_native_id`가 유일해야 하고, 이력은 같은
`source_native_id`로 여러 건이 쌓이는 것이 정상이다(`RawRepository._ensure_indexes()`가
이력 컬렉션에만 유니크가 아닌 인덱스를 만든다). 이름 앞자리만 보고 한꺼번에 훑으면 정상 동작인
이력이 매일 실패로 보고되고, 그 알람이 한 달 가까이 울린 적이 있다.
"""

import importlib.util
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

CRAWLING_ROOT = Path(__file__).resolve().parents[2]


def _load():
    """`scripts/`는 패키지가 아니라 파일 경로로 직접 로드한다(scripts/checks/만 패키지다)."""
    path = CRAWLING_ROOT / "scripts" / "verify_deployment.py"
    spec = importlib.util.spec_from_file_location("verify_deployment_under_test", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_version_history_collections_are_not_checked_for_native_id_uniqueness():
    """이력 컬렉션이 최신본 쪽으로 분류되면 정상 데이터가 실패로 보고된다 — 그 회귀를 막는다."""
    raw, versions = _load().partition_raw_collections(
        ["raw_linkareer", "raw_linkareer_versions", "raw_bokjiro", "raw_bokjiro_versions"]
    )

    assert raw == ["raw_bokjiro", "raw_linkareer"]
    assert versions == ["raw_bokjiro_versions", "raw_linkareer_versions"]


def test_non_raw_collections_are_ignored():
    """`common_activities`·`crawl_jobs` 등은 이 검사의 대상이 아니다(각자 다른 키를 쓴다)."""
    raw, versions = _load().partition_raw_collections(
        ["common_activities", "crawl_jobs", "source_configs", "raw_saramin"]
    )

    assert raw == ["raw_saramin"]
    assert versions == []


def test_empty_database_yields_empty_partitions():
    raw, versions = _load().partition_raw_collections([])

    assert raw == []
    assert versions == []


# ---------------------------------------------------------------------------
# 소스별 신선도 — 전체 합계가 가리는 것을 본다
# ---------------------------------------------------------------------------
_NOW = datetime(2026, 10, 23, 12, 0, tzinfo=UTC)


def _seen(hours_ago: int) -> datetime:
    return _NOW - timedelta(hours=hours_ago)


def _round(source, hours_ago=1, status="completed", raw=5, failed=0):
    return {
        "source": source,
        "status": status,
        "finished_at": _seen(hours_ago),
        "result": {"raw_count": raw, "failed": failed, "targets": raw + failed},
    }


def _classify(rounds, latest, known):
    return _load().classify_source_freshness(rounds, latest, _NOW, known)


def test_a_completed_round_that_stored_nothing_is_healthy_but_empty():
    """잡코리아는 오늘자 달력의 `시작` 항목만 모으는데 지금은 `시작`이 없다. 성공한 빈 회차다."""
    broken, empty, never = _classify(
        [_round("jobkorea", raw=0)], {"jobkorea": _seen(200)}, ["jobkorea"]
    )

    assert broken == []
    assert empty == ["jobkorea"]
    assert never == []


def test_a_failed_round_is_broken():
    broken, _, _ = _classify([_round("beta", status="failed", raw=0)], {"beta": _seen(2)}, ["beta"])

    assert len(broken) == 1
    assert "beta" in broken[0]


def test_a_source_with_no_round_in_the_window_is_broken():
    """원장에는 있는데 창 안에 회차가 없으면 아무도 시도하지 않은 것이다."""
    broken, _, never = _classify([_round("beta", hours_ago=72)], {"beta": _seen(72)}, ["beta"])

    assert len(broken) == 1
    assert "beta" in broken[0]
    assert never == []


def test_fetched_items_with_failures_and_nothing_stored_is_broken():
    broken, empty, _ = _classify(
        [_round("beta", status="partial", raw=0, failed=4)], {"beta": _seen(1)}, ["beta"]
    )

    assert len(broken) == 1
    assert "4" in broken[0]
    assert empty == []


def test_partial_with_some_stored_items_is_healthy():
    assert _classify(
        [_round("beta", status="partial", raw=3, failed=2)], {"beta": _seen(1)}, ["beta"]
    ) == ([], [], [])


def test_a_source_never_seen_in_the_ledger_stays_a_warning():
    """한 번도 들어온 적 없는 것은 **아직 돈 적 없음**일 수 있다 — 실패로 두면 소스를 더할 때마다 운다."""
    broken, empty, never = _classify([_round("alpha")], {"alpha": _seen(1)}, ["alpha", "gamma"])

    assert (broken, empty) == ([], [])
    assert never == ["gamma"]


def test_the_latest_round_decides():
    """오래된 실패가 아니라 가장 최근 회차가 상태다."""
    rounds = [_round("beta", hours_ago=20, status="failed", raw=0), _round("beta", hours_ago=2)]

    assert _classify(rounds, {"beta": _seen(2)}, ["beta"]) == ([], [], [])


def test_an_all_record_counts_for_every_source():
    """`source="all"` 기록은 모든 소스에 걸린다(scripts/record_pipeline_run.py 머리말)."""
    rounds = [{**_round("all"), "result": {}}]

    assert _classify(rounds, {"a": _seen(1), "b": _seen(1)}, ["a", "b"]) == ([], [], [])


def test_a_round_on_the_window_edge_still_counts():
    module = _load()
    rounds = [_round("alpha", hours_ago=module.FRESHNESS_WINDOW_HOURS)]

    assert _classify(rounds, {"alpha": _seen(1)}, ["alpha"]) == ([], [], [])


def test_a_per_source_window_overrides_the_default(monkeypatch):
    """드물게 도는 소스를 같은 기준으로 묶으면 그 소스 때문에 매일 실패가 온다."""
    module = _load()
    monkeypatch.setitem(module.SOURCE_FRESHNESS_HOURS, "beta", 400)

    broken, _, _ = module.classify_source_freshness(
        [_round("beta", hours_ago=200)], {"beta": _seen(200)}, _NOW, ["beta"]
    )

    assert broken == []


def test_the_default_window_applies_to_sources_without_an_override():
    module = _load()

    assert module.source_freshness_window("아무소스") == timedelta(
        hours=module.FRESHNESS_WINDOW_HOURS
    )


def test_every_registered_source_is_checked(monkeypatch):
    """검사 대상이 등록 목록과 어긋나면, 빠진 소스는 **감시 밖에 있다.**

    점검 함수가 **실제로 무엇을 넘기는지** 포착한다. 전에는 `_classify([], {}, SOURCE_REGISTRY)`
    의 결과가 등록 목록과 같은지를 보았는데, 분류 함수는 기록이 없는 이름을 전부 "한 번도 없음"에
    넣으므로 그 단정은 **정의상 항상 성립했다.** 어긋날 수 있는 자리는 분류가 아니라 점검이
    무엇을 `known`으로 넘기는가다.
    """
    from src.collectors.registry import SOURCE_REGISTRY

    module = _load()
    handed: list[object] = []

    def capture(_rounds, _latest, _now, known):
        handed.append(known)
        return ([], [], [])

    monkeypatch.setattr(module, "classify_source_freshness", capture)
    monkeypatch.setattr(module, "fetch_recent_rounds", lambda *_args: {})
    monkeypatch.setattr(module, "latest_seen_by_source", lambda *_args: {})
    module.check_source_freshness(object())

    assert handed, "점검이 분류를 부르지 않았다 — 만들어 두고 부르지 않은 것과 같다"
    assert set(handed[0]) == set(SOURCE_REGISTRY)


def test_a_naive_timestamp_from_the_store_does_not_break_the_comparison():
    """저장소 드라이버는 기본 설정에서 **시간대가 없는** 시각을 돌려준다.

    그것을 시간대가 있는 "지금"과 비교하면 비교 자체가 터진다. 앞선 테스트들이 언제나 시간대가
    붙은 값을 직접 넘겨서 이것을 잡지 못했고, 그래서 **밖에서 도는 감시가 배포된 뒤에야 터질
    상태**였다 — 그 감시는 "아무것도 돌지 않는 것"을 알려 줄 유일한 수단이다.
    """
    module = _load()
    naive = _seen(1).replace(tzinfo=None)

    record = {**_round("alpha"), "finished_at": naive}
    result = module.classify_source_freshness(
        [record], {"alpha": module._as_utc(naive)}, _NOW, ["alpha"]
    )

    assert result == ([], [], [])


def test_attaching_the_zone_does_not_move_the_moment():
    """저장소는 UTC로 저장한다 — 시간대 정보만 빠져 있으므로 붙이는 것이 값을 바꾸면 안 된다."""
    module = _load()
    aware = _seen(5)

    assert module._as_utc(aware.replace(tzinfo=None)) == aware
    assert module._as_utc(aware) == aware


def test_a_source_with_mostly_empty_summaries_is_reported():
    """갱신은 되는데 요약이 전부 비면 사용자에게 제목만 보인다 — 복지로가 그 상태였다."""
    verify = _load()

    gaps = verify.summary_gaps({"bokjiro": (100, 100), "youthcenter": (97, 0)})

    assert gaps == ["bokjiro(100/100)"]


def test_a_few_documents_are_not_judged():
    verify = _load()

    assert verify.summary_gaps({"applyhome": (3, 3)}) == []


def test_a_dead_scheduler_is_reported_but_the_absent_triggerer_is_not():
    verify = _load()

    assert verify.scheduler_problem({"scheduler": {"status": "unhealthy"}})
    assert (
        verify.scheduler_problem(
            {"scheduler": {"status": "healthy"}, "triggerer": {"status": "unhealthy"}}
        )
        is None
    )


class _Health:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


def test_the_orchestrator_check_is_skipped_without_an_address(monkeypatch, capsys):
    verify = _load()
    monkeypatch.setattr(verify._settings, "airflow_health_url", "", raising=False)

    verify.check_orchestrator()

    assert "AIRFLOW_HEALTH_URL" in capsys.readouterr().out


def test_the_orchestrator_check_fails_on_a_dead_scheduler(monkeypatch):
    verify = _load()
    monkeypatch.setattr(verify._settings, "airflow_health_url", "http://probe", raising=False)
    monkeypatch.setattr(
        verify.httpx, "get", lambda *_a, **_k: _Health({"scheduler": {"status": "unhealthy"}})
    )

    with pytest.raises(verify.VerificationFailure):
        verify.check_orchestrator()


def test_the_orchestrator_check_passes_on_a_healthy_scheduler(monkeypatch, capsys):
    verify = _load()
    monkeypatch.setattr(verify._settings, "airflow_health_url", "http://probe", raising=False)
    monkeypatch.setattr(
        verify.httpx, "get", lambda *_a, **_k: _Health({"scheduler": {"status": "healthy"}})
    )

    verify.check_orchestrator()

    assert "[OK]" in capsys.readouterr().out


class _Collection:
    def __init__(self, rows):
        self._rows = rows

    def aggregate(self, _pipeline):
        return iter(self._rows)


def test_the_summary_check_fails_on_empty_summaries():
    verify = _load()
    db = {"common_activities": _Collection([{"_id": "bokjiro", "total": 100, "empty": 100}])}

    with pytest.raises(verify.VerificationFailure, match="bokjiro"):
        verify.check_source_summaries(db)


def test_the_summary_check_passes_when_summaries_exist(capsys):
    verify = _load()
    db = {"common_activities": _Collection([{"_id": "youthcenter", "total": 97, "empty": 0}])}

    verify.check_source_summaries(db)

    assert "[OK]" in capsys.readouterr().out


class _CountingCollection:
    def __init__(self, total, stale):
        self._counts = iter((total, stale))

    def count_documents(self, _query):
        return next(self._counts)


def test_a_stalled_rotation_is_reported():
    """앞쪽 항목만 갱신되면 소스 전체 갱신 시각은 정상으로 보인다."""
    verify = _load()
    db = {"raw_bokjiro": _CountingCollection(461, 200)}

    with pytest.raises(verify.VerificationFailure, match="bokjiro"):
        verify.check_rotation(db)


def test_a_few_delisted_items_do_not_fail_the_rotation(capsys):
    verify = _load()
    db = {"raw_bokjiro": _CountingCollection(461, 5)}

    verify.check_rotation(db)

    assert "[OK]" in capsys.readouterr().out


def test_a_field_that_went_empty_is_reported():
    """링커리어 지역이 전부 비었는데 어느 점검에도 걸리지 않았다."""
    verify = _load()

    gaps = verify.detail_field_gaps({"regions": 0.1}, 60, {"regions": 0}, "linkareer_activity")

    assert gaps == ["linkareer_activity.regions(0/60)"]


def test_a_low_but_normal_fill_rate_passes():
    verify = _load()

    assert verify.detail_field_gaps({"regions": 0.1}, 60, {"regions": 30}, "x") == []
    assert verify.detail_field_gaps({"regions": 0.1}, 3, {}, "x") == []


class _FieldCollection:
    def __init__(self, total, filled):
        self._total, self._filled = total, filled

    def count_documents(self, query):
        return self._filled if len(query) > 1 else self._total


def test_the_detail_field_check_fails_on_an_empty_field(monkeypatch):
    verify = _load()
    monkeypatch.setattr(verify, "DETAIL_FIELD_FLOORS", {"s": {"f": 0.5}})

    with pytest.raises(verify.VerificationFailure, match="s.f"):
        verify.check_detail_fields({"raw_s": _FieldCollection(20, 0)})


def test_the_detail_field_check_passes_when_filled(monkeypatch, capsys):
    verify = _load()
    monkeypatch.setattr(verify, "DETAIL_FIELD_FLOORS", {"s": {"f": 0.5}})

    verify.check_detail_fields({"raw_s": _FieldCollection(20, 20)})

    assert "[OK]" in capsys.readouterr().out
