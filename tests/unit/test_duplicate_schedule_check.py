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
    always_on_worker_lines,
    check_repo,
    collecting_dag_files,
    indexing_dag_files,
    starts_paused,
)
from src.shared.config import CRAWLING_ROOT

_DAG = """
import pendulum
from airflow.sdk import dag

from scripts.orchestration.containers import ContainerSpec, collect_source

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


def test_the_committed_collection_dag_is_found():
    """DAG를 못 찾으면 검사가 공회전한다."""
    assert "dags/collect_sources.py" in collecting_dag_files(CRAWLING_ROOT)


def test_the_digest_dag_is_not_taken_for_a_collection_dag():
    """하루 요약을 수집으로 보면, crontab을 되돌릴 때 검사기가 **그 DAG를 멈추라고** 말한다.

    그 DAG는 **오지 않는 것이 신호**다 — 멈추는 것이 정확히 막아야 하는 일이다. 예약 시각 상수로
    가리던 동안 두 DAG가 같은 상수를 들고 있어 구별되지 않았다.
    """
    assert "dags/daily_digest.py" not in collecting_dag_files(CRAWLING_ROOT)
    assert "dags/daily_digest.py" not in indexing_dag_files(CRAWLING_ROOT)


def test_exactly_one_place_wakes_collection():
    """**이 저장소의 지금 상태**를 고정한다 — 깨우는 자리는 하나여야 한다.

    전에는 "crontab에 활성 항목이 있고 DAG는 멈춘 채로 태어난다"를 고정했다. 그것은 전환 **전**의
    모양이고, 전환하면서 거짓이 됐다. 그 둘을 그대로 두면 전환이 테스트를 깨뜨리는 일이 되고,
    고치는 사람은 "무엇이 맞는 상태인가"가 아니라 "무엇을 지워야 통과하는가"를 보게 된다.

    그래서 방향을 바꿔 **둘 중 정확히 하나만 깨운다**는 불변식을 고정한다. 어느 쪽이 깨우든
    통과하고, 둘 다 깨우거나 아무도 깨우지 않으면 실패한다 — 후자는 수집이 영원히 멈춘 상태이고,
    그것은 검사기가 보지 못하는 쪽이다.
    """
    cron_wakes = bool(active_crontab_entries(CRAWLING_ROOT))
    dag_wakes = starts_paused(CRAWLING_ROOT, "dags/collect_sources.py") is False

    assert cron_wakes != dag_wakes, (
        f"수집을 깨우는 자리가 하나가 아니다 — cron={cron_wakes}, DAG={dag_wakes}. "
        f"둘 다면 같은 수집이 두 번 돌고, 아무도 아니면 수집이 멈춘다"
    )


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


def test_the_collect_name_in_a_comment_is_not_a_collection_dag(tmp_path):
    """글자로 찾으면 설명을 적었다는 이유로 위반이 뜬다 — 구문으로 본다."""
    (tmp_path / "dags").mkdir()
    (tmp_path / "dags" / "notes.py").write_text(
        '"""collect_source를 설명하는 문서화 문자열."""\n# from x import collect_source\n',
        encoding="utf-8",
    )
    (tmp_path / "cron").mkdir()
    (tmp_path / "cron" / "crontab.example").write_text("0 3 * * * x\n", encoding="utf-8")

    assert collecting_dag_files(tmp_path) == []
    assert check_repo(tmp_path) == []


def test_importing_the_module_without_the_collecting_function_is_not_collection(tmp_path):
    """같은 모듈을 불러오지만 수집을 하지 않는 DAG가 있다(하루 요약이 그것이다)."""
    (tmp_path / "dags").mkdir()
    (tmp_path / "dags" / "digest.py").write_text(
        "from scripts.orchestration.containers import ContainerSpec, run_entrypoint\n",
        encoding="utf-8",
    )
    (tmp_path / "cron").mkdir()
    (tmp_path / "cron" / "crontab.example").write_text("0 3 * * * x\n", encoding="utf-8")

    assert collecting_dag_files(tmp_path) == []
    assert check_repo(tmp_path) == []


def test_a_dag_in_a_subdirectory_is_found(tmp_path):
    """오케스트레이터는 폴더를 재귀로 읽는다 — 하위 디렉터리에 숨기면 비켜 갈 수 있다."""
    repo = _repo(tmp_path, crontab="0 3 * * * x\n", dag_extra=None)
    nested = repo / "dags" / "nested"
    nested.mkdir(parents=True)
    (nested / "collect.py").write_text(_DAG.format(extra=""), encoding="utf-8")
    nested_relative = (nested / "collect.py").relative_to(repo).as_posix()

    assert collecting_dag_files(repo) == [nested_relative]
    assert len(check_repo(repo)) == 1


# ---------------------------------------------------------------------------
# 색인 쪽 짝 — 상시 워커와 색인 DAG
# ---------------------------------------------------------------------------
_INDEX_DAG = """
import pendulum
from airflow.sdk import Asset, dag

from scripts.orchestration.indexing import drain_index


@dag(dag_id="i", schedule=[Asset(name="a")], start_date=pendulum.datetime(2026, 1, 1){extra})
def i() -> None: ...


i()
"""

_DEPLOY = """#!/usr/bin/env bash
set -euo pipefail
sudo docker compose -f c.yml -p p --profile sync up -d --no-deps api sync-worker
"""


#: 임시 저장소 안 DAG 파일의 이름. 경로를 **글자로 적지 않고** 조립한다 — 경로 검사기는
#: 적어 둔 글자를 실재해야 하는 저장소 경로로 읽는다.
_INDEX_DAG_NAME = "index.py"
_INDEX_DAG_RELATIVE = f"dags/{_INDEX_DAG_NAME}"


def _index_repo(tmp_path: Path, *, deploy: str | None, dag_extra: str | None) -> Path:
    if deploy is not None:
        (tmp_path / "scripts").mkdir(exist_ok=True)
        (tmp_path / "scripts" / "gcp_deploy_rag.sh").write_text(deploy, encoding="utf-8")
    if dag_extra is not None:
        (tmp_path / "dags").mkdir(exist_ok=True)
        (tmp_path / "dags" / _INDEX_DAG_NAME).write_text(
            _INDEX_DAG.format(extra=dag_extra), encoding="utf-8"
        )
    return tmp_path


def test_an_indexing_dag_is_found_by_what_it_imports(tmp_path):
    """파일 이름이나 상수가 아니라 **색인 실행 모듈을 불러오는지**로 본다."""
    repo = _index_repo(tmp_path, deploy=None, dag_extra="")

    assert indexing_dag_files(repo) == [_INDEX_DAG_RELATIVE]


def test_a_dag_that_does_not_index_is_not_found(tmp_path):
    (tmp_path / "dags").mkdir()
    (tmp_path / "dags" / "other.py").write_text("import pendulum\n", encoding="utf-8")

    assert indexing_dag_files(tmp_path) == []


def test_the_always_on_worker_line_is_found(tmp_path):
    repo = _index_repo(tmp_path, deploy=_DEPLOY, dag_extra=None)

    assert len(always_on_worker_lines(repo)) == 1


def test_a_commented_worker_line_does_not_count(tmp_path):
    """전환이 끝나 주석으로 남겨 둔 명령이 위반을 만들면, 설명을 적는 것이 벌이 된다."""
    repo = _index_repo(
        tmp_path,
        deploy="#  sudo docker compose -p p up -d sync-worker\n",
        dag_extra=None,
    )

    assert always_on_worker_lines(repo) == []


def test_a_line_that_only_names_the_service_does_not_count(tmp_path):
    """`stop sync-worker`는 띄우는 명령이 아니다."""
    repo = _index_repo(
        tmp_path, deploy="sudo docker compose -p p stop sync-worker\n", dag_extra=None
    )

    assert always_on_worker_lines(repo) == []


def test_an_enabled_index_dag_beside_the_always_on_worker_is_a_violation(tmp_path):
    repo = _index_repo(tmp_path, deploy=_DEPLOY, dag_extra="")

    violations = check_repo(repo)

    assert len(violations) == 1
    assert _INDEX_DAG_RELATIVE in violations[0]
    assert "어느 쪽이 처리했는지" in violations[0]


def test_a_paused_index_dag_beside_the_always_on_worker_passes(tmp_path):
    repo = _index_repo(tmp_path, deploy=_DEPLOY, dag_extra=", is_paused_upon_creation=True")

    assert check_repo(repo) == []


def test_an_index_dag_without_the_always_on_worker_has_no_constraint(tmp_path):
    """워커를 내린 뒤에는 DAG를 켜 두는 것이 정상이다 — 그때 제약이 남으면 전환이 끝나지 않는다."""
    repo = _index_repo(tmp_path, deploy=None, dag_extra="")

    assert check_repo(repo) == []


def test_the_real_repository_satisfies_both_pairs():
    """저장소의 지금 상태가 두 짝 모두에서 통과해야 한다."""
    assert check_repo(CRAWLING_ROOT) == []


def test_the_switch_is_done_on_the_real_repository():
    """전환이 끝났다 — 색인 DAG는 있고, 배포에는 워커 기동 줄이 **없다.**

    그래서 지금 이 짝은 아무것도 막지 않는다(둘 다 꺼진 쪽이 아니라, 한쪽만 켜진 정상이다).
    """
    assert indexing_dag_files(CRAWLING_ROOT), "색인 DAG를 하나도 찾지 못했다"
    assert not always_on_worker_lines(CRAWLING_ROOT), (
        "전환이 끝났는데 배포가 아직 상시 워커를 띄운다 — 둘이 같은 큐를 본다"
    )


def test_the_indexing_pair_still_has_teeth_on_the_real_repository(tmp_path):
    """**이름이 어긋나면 그 절반이 영구히 아무것도 검사하지 않는다** — 그래도 초록이다.

    전환이 끝나 실제 배포에는 그 줄이 없으므로, "줄을 찾았다"로는 더 이상 확인할 수 없다.
    위험한 것은 되돌아오는 것이다: 누가 그 줄을 다시 넣으면 DAG와 둘 다 켜진다. 그래서 **실제
    배포 스크립트에 그 줄을 되돌려 놓고** 검사기가 잡는지 본다 — 검사기가 쓰는 이름(워커 서비스
    이름, 띄우는 방식)이 그 스크립트의 실제 글자와 맞아야만 통과한다.
    """
    real = (CRAWLING_ROOT / "scripts" / "gcp_deploy_rag.sh").read_text(encoding="utf-8")
    revived = _index_repo(
        tmp_path,
        deploy=real + "compose up -d --no-deps api sync-worker\n",
        dag_extra="",
    )

    assert always_on_worker_lines(revived), (
        "워커 기동 줄을 되돌려 놓았는데 검사기가 보지 못한다 — 쓰는 이름이 어긋났다"
    )
    assert check_repo(revived), "둘 다 켜진 상태인데 위반으로 보지 않는다"
