"""`scripts/checks/retry_policy.py`가 실제로 무는지 본다.

왜 가짜 저장소를 세워 보는가: 실제 `dags/`로만 시험하면 "지금 위반이 없다"만 확인된다. 그
검사가 **위반을 만들었을 때 잡는지**는 알 수 없고, 규칙이 조용히 아무것도 안 하는 상태로
남는다. 실제로 이 검사를 처음 켰을 때 간격 없는 재시도 하나와 상한 없는 작업 넷이 있었다 —
사람이 읽어서 찾은 것이 아니라 검사가 찾았다.
"""

from __future__ import annotations

from pathlib import Path

from scripts.checks import retry_policy

HEADER = retry_policy.TABLE_HEADER


def _repo(tmp_path: Path, dag_source: str, document: str | None = None) -> Path:
    (tmp_path / "dags").mkdir()
    (tmp_path / "dags" / "sample.py").write_text(dag_source, encoding="utf-8")
    doc = tmp_path / retry_policy.POLICY_DOCUMENT
    doc.parent.mkdir(parents=True, exist_ok=True)
    doc.write_text(document if document is not None else "표가 없는 문서\n", encoding="utf-8")
    return tmp_path


ONE_TASK = """
import pendulum
from airflow.sdk import dag, task


@dag(schedule=None)
def sample():
    @task(retries=1, retry_delay=pendulum.duration(minutes=5), execution_timeout=CONFIG.timeout)
    def send():
        run_entrypoint("x")

    send()


sample()
"""


def test_it_reads_the_values_off_the_decorator(tmp_path):
    rows = retry_policy.rows_from_code(_repo(tmp_path, ONE_TASK))

    assert rows == [("sample", "send", "1", "5분", "CONFIG.timeout")]


def test_a_task_with_no_decorator_arguments_reads_as_no_retry(tmp_path):
    source = ONE_TASK.replace(
        "@task(retries=1, retry_delay=pendulum.duration(minutes=5), "
        "execution_timeout=CONFIG.timeout)",
        "@task",
    )

    assert retry_policy.rows_from_code(_repo(tmp_path, source)) == [
        ("sample", "send", "0", "없음", "없음")
    ]


def test_the_dags_shared_arguments_count_too(tmp_path):
    """작업에 안 적혀 있어도 `default_args`에 있으면 그 값이 실제로 쓰인다."""
    source = ONE_TASK.replace(
        "@dag(schedule=None)",
        "@dag(schedule=None, default_args={'retries': 2, 'retry_delay': pendulum.duration(minutes=7)})",
    ).replace(
        "@task(retries=1, retry_delay=pendulum.duration(minutes=5), "
        "execution_timeout=CONFIG.timeout)",
        "@task(execution_timeout=CONFIG.timeout)",
    )

    rows = retry_policy.rows_from_code(_repo(tmp_path, source))

    assert rows == [("sample", "send", "2", "7분", "CONFIG.timeout")]


def test_a_delay_it_cannot_read_is_written_out_as_is(tmp_path):
    """읽을 수 없는 꼴을 '없음'으로 적으면 **간격이 있는데 없다고** 말하게 된다."""
    source = ONE_TASK.replace("pendulum.duration(minutes=5)", "SOME_DELAY")

    assert retry_policy.rows_from_code(_repo(tmp_path, source))[0][3] == "SOME_DELAY"


def test_a_retry_without_an_interval_is_refused(tmp_path):
    source = ONE_TASK.replace("retry_delay=pendulum.duration(minutes=5), ", "")

    violations = retry_policy.missing_delay(_repo(tmp_path, source))

    assert len(violations) == 1
    assert "sample.send" in violations[0]


def test_no_retry_needs_no_interval(tmp_path):
    source = ONE_TASK.replace("retries=1, retry_delay=pendulum.duration(minutes=5), ", "")

    assert retry_policy.missing_delay(_repo(tmp_path, source)) == []


def test_a_container_task_without_a_ceiling_is_refused(tmp_path):
    source = ONE_TASK.replace(", execution_timeout=CONFIG.timeout", "")

    violations = retry_policy.missing_task_ceiling(_repo(tmp_path, source))

    assert len(violations) == 1
    assert "sample.send" in violations[0]


def test_a_task_that_launches_nothing_needs_no_ceiling(tmp_path):
    """상한을 전부에 요구하면, 짧은 작업까지 숫자를 적게 만들어 표가 소음이 된다."""
    source = ONE_TASK.replace(", execution_timeout=CONFIG.timeout", "").replace(
        'run_entrypoint("x")', "pass"
    )

    assert retry_policy.missing_task_ceiling(_repo(tmp_path, source)) == []


def test_a_missing_table_is_a_violation(tmp_path):
    violations = retry_policy.table_drift(_repo(tmp_path, ONE_TASK))

    assert len(violations) == 1
    assert "표가 없다" in violations[0]


def test_the_rendered_table_matches_the_code(tmp_path):
    """표를 손으로 적다 틀리지 않게 코드에서 뽑는다 — 그 출력이 통과해야 뽑는 의미가 있다."""
    repo = _repo(tmp_path, ONE_TASK)
    document = f"머리말\n\n{retry_policy.rendered_table(repo)}\n\n뒷말\n"
    (repo / retry_policy.POLICY_DOCUMENT).write_text(document, encoding="utf-8")

    assert retry_policy.table_drift(repo) == []
    assert retry_policy.check_repo(repo) == []


def test_a_table_that_disagrees_names_both_sides(tmp_path):
    """어긋났다는 말만으로는 어느 쪽을 고쳐야 할지 모른다."""
    repo = _repo(tmp_path, ONE_TASK)
    drifted = retry_policy.rendered_table(repo).replace("| 1 | 5분 |", "| 3 | 5분 |")
    (repo / retry_policy.POLICY_DOCUMENT).write_text(drifted, encoding="utf-8")

    violations = retry_policy.table_drift(repo)

    assert len(violations) == 1
    assert "코드에만" in violations[0]
    assert "문서에만" in violations[0]


def test_the_real_repository_passes():
    """지금 이 저장소가 자기 정책 표와 같은지 — 가짜 저장소 시험이 대신하지 못하는 것."""
    assert retry_policy.check_repo(Path(__file__).resolve().parents[2]) == []
