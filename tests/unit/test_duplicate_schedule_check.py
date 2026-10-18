"""
같은 수집이 두 자리에서 켜지는 것을 막는 검사를 고정한다.

**왜 기계가 봐야 하는가**: 전환은 "cron을 지우고 DAG를 켠다"는 **두 동작**이고, 한쪽을 잊어도
아무것도 실패하지 않는다 — 수집이 조용히 두 번 돌 뿐이다. 설계 문서가 이 검사를 약속했는데
실제로는 없었고, 그 사이 양쪽이 모두 저장소에 있었다.

저장소에 둘 다 있는 것은 정상이다(전환하는 동안 반드시 생기는 구간이다). 막는 것은 **둘 다
켜지는 것**이고, 그 판정을 `is_paused_upon_creation`으로 한다.
"""

from __future__ import annotations

from pathlib import Path

from scripts.checks.duplicate_schedule import (
    active_crontab_entries,
    check_repo,
    scheduled_dag_files,
    starts_paused,
)
from src.shared.config import CRAWLING_ROOT

_DAG = """
import pendulum
from airflow.sdk import dag

SCHEDULE_UTC = "0 3,9 * * *"


@dag(dag_id="x", schedule=SCHEDULE_UTC, start_date=pendulum.datetime(2026, 1, 1){extra})
def x() -> None: ...


x()
"""


def _repo(tmp_path: Path, *, crontab: str | None, dag_extra: str | None) -> Path:
    if crontab is not None:
        (tmp_path / "cron").mkdir()
        (tmp_path / "cron" / "crontab.example").write_text(crontab, encoding="utf-8")
    if dag_extra is not None:
        (tmp_path / "dags").mkdir()
        (tmp_path / "dags" / "collect.py").write_text(
            _DAG.format(extra=dag_extra), encoding="utf-8"
        )
    return tmp_path


# ---------------------------------------------------------------------------
# 커밋된 상태
# ---------------------------------------------------------------------------
def test_the_committed_state_is_clean():
    """지금 저장소는 cron과 DAG가 함께 있으므로, DAG가 멈춘 상태로 태어나야 통과한다."""
    assert check_repo(CRAWLING_ROOT) == []


def test_the_committed_crontab_still_has_an_active_entry():
    """이 전제가 깨지면(cron을 이미 지웠다면) 위 테스트가 **아무것도 보지 않고** 통과한다."""
    assert active_crontab_entries(CRAWLING_ROOT)


def test_the_committed_collection_dag_is_found():
    """DAG를 못 찾으면 검사가 공회전한다."""
    assert "dags/collect_sources.py" in scheduled_dag_files(CRAWLING_ROOT)


def test_the_committed_collection_dag_starts_paused():
    assert starts_paused(CRAWLING_ROOT, "dags/collect_sources.py") is True


# ---------------------------------------------------------------------------
# 판정
# ---------------------------------------------------------------------------
def test_an_unpaused_dag_beside_an_active_crontab_is_a_violation(tmp_path):
    """이것이 막으려는 상태다 — 배포되는 순간 같은 수집이 두 번 돈다."""
    repo = _repo(tmp_path, crontab="0 3,9 * * * bash cron/collect_all.sh\n", dag_extra="")

    violations = check_repo(repo)

    assert len(violations) == 1
    assert "두 번 돈다" in violations[0]


def test_a_paused_dag_beside_an_active_crontab_is_allowed(tmp_path):
    """전환하는 동안의 정상 상태다."""
    repo = _repo(
        tmp_path,
        crontab="0 3,9 * * * bash cron/collect_all.sh\n",
        dag_extra=", is_paused_upon_creation=True",
    )

    assert check_repo(repo) == []


def test_an_unpaused_dag_without_a_crontab_is_allowed(tmp_path):
    """전환이 끝난 뒤의 정상 상태다 — 그때는 DAG가 켜져야 한다."""
    repo = _repo(tmp_path, crontab="# 전부 주석\n", dag_extra="")

    assert check_repo(repo) == []


def test_a_crontab_without_any_dag_is_allowed(tmp_path):
    """전환 전의 정상 상태다."""
    repo = _repo(tmp_path, crontab="0 3,9 * * * bash cron/collect_all.sh\n", dag_extra=None)

    assert check_repo(repo) == []


def test_paused_set_to_false_is_a_violation(tmp_path):
    """값을 적어 두기만 하고 거짓이면 보호가 없는 것과 같다."""
    repo = _repo(
        tmp_path,
        crontab="0 3,9 * * * bash cron/collect_all.sh\n",
        dag_extra=", is_paused_upon_creation=False",
    )

    assert len(check_repo(repo)) == 1


def test_the_schedule_name_in_a_comment_is_not_a_schedule(tmp_path):
    """글자로 찾으면 설명을 적었다는 이유로 위반이 뜬다 — 구문으로 본다."""
    (tmp_path / "dags").mkdir()
    (tmp_path / "dags" / "notes.py").write_text(
        '"""SCHEDULE_UTC를 설명하는 문서화 문자열."""\n# SCHEDULE_UTC = "x"\n', encoding="utf-8"
    )
    (tmp_path / "cron").mkdir()
    (tmp_path / "cron" / "crontab.example").write_text("0 3 * * * x\n", encoding="utf-8")

    assert scheduled_dag_files(tmp_path) == []
    assert check_repo(tmp_path) == []


def test_a_dag_in_a_subdirectory_is_found(tmp_path):
    """오케스트레이터는 폴더를 재귀로 읽는다 — 하위 디렉터리에 숨기면 비켜 갈 수 있다."""
    repo = _repo(tmp_path, crontab="0 3 * * * x\n", dag_extra=None)
    nested = repo / "dags" / "nested"
    nested.mkdir(parents=True)
    (nested / "collect.py").write_text(_DAG.format(extra=""), encoding="utf-8")
    nested_relative = (nested / "collect.py").relative_to(repo).as_posix()

    assert scheduled_dag_files(repo) == [nested_relative]
    assert len(check_repo(repo)) == 1
