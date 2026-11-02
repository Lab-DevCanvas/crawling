"""실행 중인 회차 조회 — 배포가 교체 여부를 판단하는 근거."""

import sqlite3

from scripts.orchestration.active_runs import active_runs, main


def _database(path, rows):
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE dag_run (dag_id TEXT, run_id TEXT, state TEXT)")
    connection.executemany("INSERT INTO dag_run VALUES (?, ?, ?)", rows)
    connection.commit()
    connection.close()


def test_only_unfinished_runs_are_reported(tmp_path):
    database = tmp_path / "airflow.db"
    _database(
        database,
        [
            ("a", "r1", "running"),
            ("a", "r2", "queued"),
            ("a", "r3", "success"),
            ("b", "r4", "failed"),
        ],
    )

    assert active_runs(database) == ["a/r1", "a/r2"]


def test_a_missing_database_means_no_runs(tmp_path):
    assert active_runs(tmp_path / "none.db") == []


def test_the_entrypoint_prints_one_run_per_line(tmp_path, monkeypatch, capsys):
    database = tmp_path / "airflow.db"
    _database(database, [("a", "r1", "running")])
    monkeypatch.setattr("sys.argv", ["active_runs.py", str(database)])

    assert main() == 0
    assert capsys.readouterr().out.strip() == "a/r1"
