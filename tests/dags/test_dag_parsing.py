"""
DAG가 실제로 올라가는지 확인한다 — 파싱 실패는 **배포 뒤에야** 드러나는 종류다.

## 왜 이 파일만 따로 건너뛰는가

오케스트레이터는 이 저장소와 환경을 공유할 수 없다(`requirements-airflow.txt` 참고). 그래서
평소 테스트 환경에는 오케스트레이터가 없고, 여기 있는 확인은 **그것이 설치된 환경에서만** 돈다.

단언을 느슨하게 하지 않고 **돌릴 수 없는 환경에서만** 건너뛴다. 전용 환경을 만들어 돌리는 것이
CI의 별도 작업이고, 그 작업이 이 관문을 지킨다 — 건너뛰기만 남으면 "파싱 테스트가 있다"는 말이
사실이 아니게 된다.
"""

from __future__ import annotations

from pathlib import Path

import pytest

airflow_sdk = pytest.importorskip(
    "airflow.sdk",
    reason="오케스트레이터가 이 환경에 없다 — requirements-airflow.txt로 만든 환경에서 돈다",
)

DAGS_DIR = Path(__file__).resolve().parents[2] / "dags"


@pytest.fixture(scope="module")
def dagbag():
    """DAG 디렉터리를 오케스트레이터가 읽는 방식 그대로 읽는다."""
    # 경로와 인자를 실제 설치본에 맞춰 확인했다. 예전 자리(`airflow.models.dagbag`)는 경고와
    # 함께 아직 동작하지만 사라질 예정이고, `include_examples`는 이미 받지 않는다 — 추측으로
    # 쓴 인자가 그 자리에서 터졌다.
    from airflow.dag_processing.dagbag import DagBag

    return DagBag(dag_folder=str(DAGS_DIR))


def test_every_dag_file_parses(dagbag):
    """불러오기 오류가 하나라도 있으면 그 DAG는 화면에 올라오지 않는다."""
    assert dagbag.import_errors == {}, f"불러오지 못한 DAG가 있다: {dagbag.import_errors}"


def test_the_collection_dag_is_registered(dagbag):
    assert "collect_sources" in dagbag.dags


def test_the_collection_dag_runs_on_utc(dagbag):
    """기계의 시간대가 UTC이고 지금 cron 시각도 UTC 기준이다. 여기서 다른 시간대를 쓰면 수집
    시각이 아홉 시간 옮겨지면서 **아무것도 실패하지 않는다** — 가장 늦게 발견되는 종류다."""
    dag = dagbag.dags["collect_sources"]

    assert str(dag.timezone) == "UTC"


def test_the_collection_dag_keeps_the_existing_schedule(dagbag):
    """바꾸면 이 작업의 결과와 수집량 변화가 섞여 무엇이 원인인지 가릴 수 없다."""
    from dags.collect_sources import SCHEDULE_UTC

    assert str(dagbag.dags["collect_sources"].schedule) == SCHEDULE_UTC


def test_only_one_collection_run_is_active_at_a_time(dagbag):
    """두 회차가 겹치면 같은 소스를 동시에 수집해 대상 사이트에 요청이 두 배로 가고, 메모리
    배분도 깨진다 — 같은 기계에 사용자 API가 함께 있다."""
    assert dagbag.dags["collect_sources"].max_active_runs == 1


def test_the_collection_dag_does_not_backfill(dagbag):
    """지난 구간을 메우려 들면 처음 켜는 순간 수집이 몰아서 돈다."""
    assert dagbag.dags["collect_sources"].catchup is False


def test_the_summary_task_runs_even_when_a_source_fails(dagbag):
    """기본 규칙이면 앞 작업 하나가 실패하는 순간 요약이 건너뛰어지고, **실패한 수집이 이력에
    아예 나타나지 않는다.**"""
    from airflow.sdk import TriggerRule

    task = dagbag.dags["collect_sources"].get_task("record")

    # 열거형과 직접 비교한다 — 글자로 비교하면 `str()`이 내는 모양에 묶여, 그 모양이 바뀌면
    # 동작이 멀쩡한데도 빨간불이 된다(실제로 그렇게 한 번 틀렸다).
    assert task.trigger_rule == TriggerRule.ALL_DONE


def test_a_source_collection_is_not_retried(dagbag):
    """메모리 상한에 걸려 죽은 수집은 다시 돌려도 같은 자리에서 죽고, 그 사이 다른 소스의 몫까지
    쓴다. 다시 돌릴 판단은 사람이 화면에서 한다."""
    assert dagbag.dags["collect_sources"].get_task("collect").retries == 0


# ---------------------------------------------------------------------------
# 색인 DAG — 수집 회차에 매달려 돈다
# ---------------------------------------------------------------------------
def test_the_index_dag_is_registered(dagbag):
    assert "index_changes" in dagbag.dags


def test_the_index_dag_is_woken_by_the_collection_asset(dagbag):
    """자산 이름이 두 쪽에서 어긋나면 **색인이 영원히 깨어나지 않는다.** 그 상태는 아무것도
    실패시키지 않고 "한 번도 돌지 않음"으로 조용히 남으므로, 올라간 뒤의 모양으로 확인한다."""
    from dags._assets import COLLECTION_ROUND

    # 자산 예약의 `schedule`은 **자산의 목록**이다 — 실제 설치본에서 확인했다. 추측으로
    # 다른 모양을 가정했다가 그 자리에서 틀렸다.
    schedule = dagbag.dags["index_changes"].schedule

    assert COLLECTION_ROUND.name in {asset.name for asset in schedule}


def test_the_collection_dag_declares_that_asset_as_an_outlet(dagbag):
    """같은 확인을 **생산하는 쪽에서도** 한다 — 한쪽만 맞아도 연결은 끊긴다."""
    from dags._assets import COLLECTION_ROUND

    task = dagbag.dags["collect_sources"].get_task("record")
    names = {asset.name for asset in task.outlets}

    assert COLLECTION_ROUND.name in names


def test_cache_runs_after_failed_verification_without_masking_failure(dagbag):
    dag = dagbag.dags["index_changes"]
    assert dag.get_task("verify").upstream_task_ids == {"index"}
    cache = dag.get_task("refresh_cache")
    assert cache.upstream_task_ids == {"verify"}
    assert cache.trigger_rule == "all_done"
    complete = dag.get_task("complete")
    assert complete.upstream_task_ids == {"verify", "refresh_cache"}
    assert complete.trigger_rule == "all_success"
    assert not complete.downstream_task_ids
    assert cache.retries == 1


def test_the_index_task_is_not_retried_by_the_orchestrator(dagbag):
    """재시도와 포기 판단은 작업 상태를 들고 있는 저장소가 소유한다. 여기서 또 세면 같은 실패가
    두 번 세어져 설계보다 빨리 포기 상태에 닿는다."""
    assert dagbag.dags["index_changes"].get_task("index").retries == 0


def test_only_one_index_run_is_active_at_a_time(dagbag):
    """두 회차가 같은 큐를 보면 뒤쪽은 저장소 잠금에 거절당해 실패로 끝난다."""
    assert dagbag.dags["index_changes"].max_active_runs == 1


def test_the_index_task_has_a_timeout(dagbag):
    """응답 없는 회차가 "도는 중"으로 남으면 회차 중복 금지 때문에 이후 모든 색인이 멈춘다."""
    assert dagbag.dags["index_changes"].get_task("index").execution_timeout is not None


# ---------------------------------------------------------------------------
# 정제 DAG — 꺼진 채로 올라간다
# ---------------------------------------------------------------------------
def test_the_refinement_dag_is_registered(dagbag):
    """만들어 두는 이유는 "정제를 돌릴 수단이 없다"가 화면에 보이게 하는 것이다 — 올라오지
    않으면 그 목적이 사라진다."""
    assert "refine_activities" in dagbag.dags


def test_the_refinement_dag_has_no_schedule(dagbag):
    """호출이 비용이고 되돌릴 수 없다. 예정 실행을 두면 사람의 결정 없이 비용이 발생한다."""
    assert dagbag.dags["refine_activities"].schedule is None


def test_the_refinement_dag_checks_readiness_before_running(dagbag):
    """공급자 키가 없으면 **먼저 멈춘다.** 호출까지 가서 인증 오류로 죽는 것보다, 무엇이
    없는지 말하고 끝나는 쪽이 고치는 사람에게 쓸모 있다."""
    dag = dagbag.dags["refine_activities"]

    assert set(dag.task_dict) == {"check_ready", "refine"}
    assert dag.get_task("refine").upstream_task_ids == {"check_ready"}


def test_the_refinement_tasks_are_not_retried(dagbag):
    """호출은 이미 쓴 비용이라 다시 돌리면 그만큼 또 든다."""
    for task_id in ("check_ready", "refine"):
        assert dagbag.dags["refine_activities"].get_task(task_id).retries == 0


# ---------------------------------------------------------------------------
# 전수 색인 DAG — 순서를 틀릴 수 없게
# ---------------------------------------------------------------------------
def test_the_reindex_dag_is_registered(dagbag):
    assert "reindex_all" in dagbag.dags


def test_the_reindex_dag_has_no_schedule(dagbag):
    """모든 공고를 다시 임베딩하는 비용이고 되돌릴 수 없다 — 사람이 결정해야 한다."""
    assert dagbag.dags["reindex_all"].schedule is None


def test_the_round_resolves_the_choice_before_it_reindexes(dagbag):
    """작업은 둘이다 — **값을 정한 뒤** 색인한다.

    상시 워커를 멈추고 켜던 작업은 없다(색인을 깨우는 자리가 수집 회차 DAG로 옮겨져 그 워커가
    더 이상 없다). 대신 이 회차가 쓸 조합·세대를 정하는 작업이 앞에 있다 — 회차 설정이 비면 그
    기계가 지금 쓰는 값을 읽어 채우고, 채우지 못하면 거절한다. 빈 값을 그대로 덮어쓰기로 보내면
    그 기계의 설정이 가려져 **코드 기본값의 세대**를 만든 회차가 초록으로 끝난다. 뒤에 두면 이미
    돌기 시작한 전수 색인을 되돌릴 수 없다.
    """
    dag = dagbag.dags["reindex_all"]

    assert set(dag.task_ids) == {"choices", "reindex"}
    assert dag.get_task("reindex").upstream_task_ids == {"choices"}


def test_the_full_reindex_does_not_hold_a_worker_slot(dagbag):
    """여섯 시간짜리 작업을 **직접 돌리지 않는다.**

    직접 돌리면 그 작업이 워커 자리를 끝까지 붙들고, 오케스트레이터가 중간에 죽으면 원격 작업이
    아무도 보지 않는 채로 계속 돈다. 전용 연산자는 분리해 띄우고 감시를 넘긴다.

    판정 작업이 없는 이유도 그것이다 — 연산자는 실패를 그 자리에서 드러내므로 감쌀 일이 없다.
    """
    task = dagbag.dags["reindex_all"].get_task("reindex")

    assert type(task).__name__ == "SSHRemoteJobOperator"
    assert task.downstream_task_ids == set()


def test_the_reindex_round_takes_the_variant_and_generation(dagbag):
    """자르는 방식이 다른 조합을 시험하려면 그 조합으로 만든 **새 세대**가 있어야 한다."""
    params = dagbag.dags["reindex_all"].params

    assert "variant" in params
    assert "generation" in params


# ---------------------------------------------------------------------------
# 평가 DAG — 이 작업의 목적이 여기서 실현된다
# ---------------------------------------------------------------------------
def test_the_evaluation_dag_is_registered(dagbag):
    assert "evaluate_variants" in dagbag.dags


def test_the_evaluation_dag_has_no_schedule(dagbag):
    """질문마다 공급자 호출이 비용이다 — 예정 실행을 두면 **아무도 읽지 않는 비교표를
    만들면서 돈이 든다.**"""
    assert dagbag.dags["evaluate_variants"].schedule is None


def test_the_evaluation_tasks_are_not_retried(dagbag):
    for task_id in ("compare", "verify"):
        assert dagbag.dags["evaluate_variants"].get_task(task_id).retries == 0


# ---------------------------------------------------------------------------
# 파이프라인 평가 DAG — 매핑된 작업, 사람이 누를 때만
# ---------------------------------------------------------------------------
def test_the_pipeline_evaluation_dag_is_registered(dagbag):
    assert "evaluate_pipelines" in dagbag.dags


def test_the_pipeline_evaluation_dag_has_no_schedule(dagbag):
    """예산 경로는 공급자 호출이 비용이다 — 예정 실행은 아무도 읽지 않는 평가에 돈을 쓴다."""
    assert dagbag.dags["evaluate_pipelines"].schedule is None


def test_the_pipeline_evaluation_summary_runs_even_when_a_pipeline_fails(dagbag):
    """기본 규칙이면 한 파이프라인의 실패로 요약이 건너뛰어져 나머지 결과가 가려진다."""
    from airflow.sdk import TriggerRule

    task = dagbag.dags["evaluate_pipelines"].get_task("summarize")

    assert task.trigger_rule == TriggerRule.ALL_DONE


def test_the_pipeline_evaluation_tasks_are_not_retried(dagbag):
    for task_id in ("pipelines", "evaluate", "summarize"):
        assert dagbag.dags["evaluate_pipelines"].get_task(task_id).retries == 0


# ---------------------------------------------------------------------------
# 파이프라인 3단 — 골든셋 생성 / 검색 테스트 / 묶음
#
# 셋이 **각자의 DAG**이기도 하고 묶음으로도 돈다. 그 구조가 이 작업의 요구였다: 개별로도,
# 합쳐서도 돌릴 수 있어야 한다.
# ---------------------------------------------------------------------------
def test_the_golden_set_dag_is_registered(dagbag):
    assert "build_golden_set" in dagbag.dags


def test_the_rag_evidence_dag_is_registered(dagbag):
    assert "gather_rag_evidence" in dagbag.dags


def test_the_rag_suite_dag_is_registered(dagbag):
    assert "evaluate_rag_suite" in dagbag.dags


def test_the_three_stage_dags_have_no_schedule(dagbag):
    """세 단계 모두 공급자 호출이 비용이다 — 예정 실행은 사람의 결정 없이 한도를 소진한다."""
    for dag_id in ("build_golden_set", "gather_rag_evidence", "evaluate_rag_suite"):
        assert dagbag.dags[dag_id].schedule is None, dag_id


def test_the_golden_set_dag_defaults_to_questions_only(dagbag):
    """처음 누르는 사람이 의도 없이 무료 한도를 소진하지 않게 한다 — 라벨까지 만들려면 끈다."""
    params = dagbag.dags["build_golden_set"].params

    assert params["questions_only"] is True


def test_the_rag_evidence_dag_defaults_to_gating_questions(dagbag):
    """지표판 전용 질문은 조합 선택에 쓰이지 않으므로 매 회차에 낼 비용이 아니다."""
    params = dagbag.dags["gather_rag_evidence"].params

    assert params["gating_only"] is True


def test_the_rag_suite_runs_the_stages_in_order(dagbag):
    """생성이 끝나기 전의 정답집으로 검색이 돌면 그 회차의 숫자는 지금을 보지 않은 것이다."""
    suite = dagbag.dags["evaluate_rag_suite"]

    assert suite.get_task("evidence").upstream_task_ids == {"golden"}
    assert suite.get_task("judge").upstream_task_ids == {"evidence"}


def test_the_rag_suite_summary_runs_even_when_a_stage_fails(dagbag):
    """기본 규칙이면 요약도 건너뛰어져, 조용한 채널이 '아무 일도 없었다'와 섞인다."""
    from airflow.sdk import TriggerRule

    assert dagbag.dags["evaluate_rag_suite"].get_task("summarize").trigger_rule == (
        TriggerRule.ALL_DONE
    )


def test_the_three_stage_tasks_are_not_retried(dagbag):
    """호출은 이미 쓴 비용이라 다시 돌리면 그만큼 또 든다."""
    for dag_id, task_ids in (
        ("build_golden_set", ("build", "verify")),
        ("gather_rag_evidence", ("gather", "verify")),
        ("evaluate_rag_suite", ("golden", "evidence", "judge", "summarize")),
    ):
        for task_id in task_ids:
            assert dagbag.dags[dag_id].get_task(task_id).retries == 0, f"{dag_id}.{task_id}"


#: 깨우는 일을 **이미 넘겨받은** DAG. 여기 없는 DAG가 깨어나면 같은 일을 하던 쪽과 겹친다.
#:
#: 전에는 "전부 멈춘 상태"를 고정했다. 그것은 전환 **전**의 모양이고, 수집을 넘겨받으면서
#: 거짓이 됐다 — 그대로 두면 전환이 테스트를 깨뜨리는 일이 되고, 고치는 사람은 무엇이 맞는
#: 상태인가가 아니라 무엇을 지워야 통과하는가를 보게 된다.
#:
#: 하나를 더 넘겨받을 때 여기에 적는 것이 그 전환의 **마지막 단추**다. 적지 않으면 이 테스트가
#: 막고, 적기만 하고 상대를 끄지 않으면 `scripts/check_duplicate_schedule.py`가 막는다.
#: 하루 요약은 넘겨받은 것이 아니라 **새로 생긴 일**이다. 그런데 깨어난 채로 태어나야 한다 —
#: 그 장이 오지 않는 것 자체를 신호로 삼기로 했으니, 멈춘 채로 태어나면 그 신호가 처음부터
#: 없다(그러면 "조용한 채널"의 뜻이 다시 둘이 된다). 겹칠 상대도 없다.
#:
#: 마케팅 게시도 같은 부류다. 겹칠 상대가 없고, **기본이 시험 실행**이라 깨어 있어도 바깥에
#: 아무것도 올라가지 않는다(`MARKETING_DRY_RUN`). 깨워 두는 이유는 글이 매일 만들어지는 것을
#: 보면서 문구를 다듬으라는 것이다 — 멈춰 두면 심사가 끝나 켜는 날 **그날 처음으로** 글을
#: 보게 되고, 그때 고칠 것이 보이면 이미 올라간 뒤다.
TRANSITIONED_DAGS = {"collect_sources", "index_changes", "daily_digest", "publish_marketing"}


def test_only_transitioned_dags_are_born_awake(dagbag):
    """깨어난 채로 태어나는 DAG는 **넘겨받은 것만**이어야 한다.

    넘겨받지 않은 DAG가 켜진 채 배포되면 지금 돌고 있는 것과 겹친다. 반대로 넘겨받은 DAG가
    멈춘 채 배포되면 그 일을 **아무도 하지 않는다** — 그쪽은 아무 오류도 내지 않으므로 더
    늦게 드러난다.
    """
    awake = {dag_id for dag_id, dag in dagbag.dags.items() if dag.is_paused_upon_creation is False}

    assert awake == TRANSITIONED_DAGS, (
        f"깨어난 DAG가 넘겨받은 목록과 다르다 — 깨어남={sorted(awake)}, "
        f"넘겨받음={sorted(TRANSITIONED_DAGS)}"
    )


def test_the_digest_dag_is_registered(dagbag):
    """요약 DAG가 올라가는지 — 올라가지 않으면 **그 장이 오지 않는 것이 신호가 아니게 된다.**"""
    assert "daily_digest" in dagbag.dags
    assert dagbag.dags["daily_digest"].schedule, "예정 실행이 없으면 하루 한 장이 오지 않는다"


def test_the_digest_dag_tasks_do_not_block_each_other(dagbag):
    """하루에 한 번 모아서 말하는 셋: 요약, 되돌아온 고장, 발행의 침묵.

    셋을 잇지 않는다 — 요약을 못 보낸 날에도 나머지 둘은 말해야 하고, 오히려 그런 날일수록
    그렇다. 하루가 조용한 날에 그 조용함의 뜻이 둘이 되면(아무 일 없었다 / 전부 죽었다) 이
    채널의 신호가 사라진다.
    """
    tasks = dagbag.dags["daily_digest"].task_dict

    assert sorted(tasks) == ["marketing_silence", "recurring", "send"]
    for task in tasks.values():
        assert task.upstream_task_ids == set(), f"{task.task_id}이 다른 작업을 기다린다"
        assert task.downstream_task_ids == set(), f"{task.task_id}이 다른 작업을 막는다"


def test_the_reindex_command_is_a_template(dagbag):
    """첫 작업이 **정한** 조합·세대가 렌더링으로 들어간다 — 템플릿이 아니면 그 글자가 그대로 간다.

    이 사실은 Airflow가 깔린 환경에서만 확인할 수 있어 여기 둔다. 템플릿이 아니라면 배치가
    모르는 조합 이름을 거절하므로 조용히 엉뚱한 세대를 만들지는 않지만, 그 회차는 **왜 실패하는지
    알 수 없는 모습**으로 끝난다.

    회차 설정(`params`)을 직접 읽지 않는다: 그 값은 비어 있을 수 있고 **빈 덮어쓰기**는 그
    기계의 설정을 가려 코드 기본값의 세대를 만든다. 첫 작업이 내보낸 값은 결코 비지 않는다.
    """
    task = dagbag.dags["reindex_all"].get_task("reindex")

    assert "command" in task.template_fields
    assert "params.variant" not in task.command
    assert 'ti.xcom_pull(task_ids="choices")["variant"]' in task.command
    # 울타리가 조각을 인용하므로 **렌더링 뒤에도 한 인자**로 남는다 — 쪼개지면 배치가 조합
    # 이름이 아닌 것을 조합 이름으로 받는다. 그래서 조각 안에서는 **큰따옴표**를 쓴다:
    # 작은따옴표는 그 인용이 `'"'"'`로 바꿔 템플릿 식을 깨뜨린다.
    assert '\'SEARCH_VARIANT={{ ti.xcom_pull(task_ids="choices")["variant"] }}\'' in task.command


def test_the_resolved_choice_renders_to_one_argument_each(dagbag):
    """실제로 **렌더링해 본다.** 식이 깨져도 글자만 보는 확인은 통과한다.

    깨지는 길이 실제로 있었다: 명령을 한 줄로 바꾸는 인용이 작은따옴표를 `'"'"'`로 바꾸므로,
    템플릿 식 안에 작은따옴표를 쓰면 그 식이 더 이상 식이 아니게 된다.
    """
    import shlex

    import jinja2

    task = dagbag.dags["reindex_all"].get_task("reindex")

    class _Ti:
        @staticmethod
        def xcom_pull(task_ids: str) -> dict[str, str]:
            assert task_ids == "choices"
            return {"variant": "context chunking", "generation": "ctx-v1"}

    rendered = jinja2.Template(task.command).render(ti=_Ti())
    arguments = shlex.split(rendered)

    assert "SEARCH_VARIANT=context chunking" in arguments, "값이 두 인자로 쪼개졌다"
    assert "SEARCH_INDEX_GENERATION=ctx-v1" in arguments


# ---------------------------------------------------------------------------
# 마케팅 DAG — 색인과 나란히, 같은 수집 회차에 매달려 돈다
# ---------------------------------------------------------------------------
def test_the_marketing_dag_is_registered(dagbag):
    assert "publish_marketing" in dagbag.dags


def test_the_marketing_dag_is_woken_by_the_collection_asset(dagbag):
    """어긋나면 **마케팅이 영원히 깨어나지 않는다.** 그 상태는 아무것도 실패시키지 않고
    "한 번도 돌지 않음"으로 조용히 남는다."""
    from dags._assets import COLLECTION_ROUND

    schedule = dagbag.dags["publish_marketing"].schedule
    assert [one.name for one in schedule] == [COLLECTION_ROUND.name]


def test_the_marketing_dag_starts_awake(dagbag):
    """기본이 시험 실행이라 켜져 있어도 바깥에 아무것도 올라가지 않는다 — 글이 만들어지는
    것을 매일 보면서 문구를 다듬으라는 뜻이다."""
    assert dagbag.dags["publish_marketing"].is_paused_upon_creation is False


def test_the_marketing_dag_runs_one_round_at_a_time(dagbag):
    assert dagbag.dags["publish_marketing"].max_active_runs == 1


def test_the_marketing_dag_wakes_n8n_and_confirms_the_round(dagbag):
    """회차를 **직접 돌리지 않는다.** 돌리면 재시도의 주인이 둘이 되고(Airflow와 n8n), 둘은
    서로를 모른 채 같은 회차를 돌려 같은 글이 두 번 올라갈 수 있다."""
    tasks = dagbag.dags["publish_marketing"].task_dict

    assert sorted(tasks) == ["confirm", "wake"]
    assert tasks["confirm"].upstream_task_ids == {"wake"}
    # 기다리는 동안 워커를 차지하면 같은 때 시작한 색인 회차가 밀린다.
    assert tasks["confirm"].mode == "reschedule"
    assert (
        dagbag.dags["publish_marketing"].dagrun_timeout.total_seconds() > tasks["confirm"].timeout
    )
    assert tasks["wake"].retries == 0, "깨우기를 재시도하면 n8n이 두 번 깨어난다"


# ---------------------------------------------------------------------------
# 자동 수정 DAG — 꺼진 채로 올라가고, 오류 이벤트로 깨어난다
# ---------------------------------------------------------------------------
def test_the_auto_repair_dag_is_registered(dagbag):
    assert "auto_repair" in dagbag.dags


def test_the_auto_repair_dag_arrives_paused(dagbag):
    """이 고리는 저장소를 고치고 배포까지 한다. 배포된 순간부터 돌기 시작하면 사람이 "지금 켜도
    되는가"를 판단할 자리가 없다."""
    assert dagbag.dags["auto_repair"].is_paused_upon_creation is True


def test_only_one_repair_run_is_active_at_a_time(dagbag):
    """두 회차가 같은 작업 복사본을 고치면 서로의 변경을 덮는다."""
    assert dagbag.dags["auto_repair"].max_active_runs == 1


def test_no_repair_task_is_retried_by_the_orchestrator(dagbag):
    """재진입 횟수는 `budget.MAX_ATTEMPTS`가 소유한다. 오케스트레이터가 또 세면 한 고장에
    설계보다 많이 들어간다 — 상한이 뜻을 잃는다."""
    repair = dagbag.dags["auto_repair"]
    assert [task.retries for task in repair.tasks] == [0] * len(repair.tasks)


def test_every_repair_task_has_a_timeout(dagbag):
    """끝나지 않는 회차가 "도는 중"으로 남으면 회차 중복 금지 때문에 이후 모든 수정이 멈춘다."""
    repair = dagbag.dags["auto_repair"]
    assert all(task.execution_timeout is not None for task in repair.tasks)


def test_the_repair_dag_never_deploys(dagbag):
    """배포는 GitHub Actions가 하고 실행 중인 회차가 끝나기를 기다린다. 고리가 같은 회차에서
    배포를 실행하거나 기다리면 서로를 기다리게 된다."""
    assert sorted(dagbag.dags["auto_repair"].task_dict) == ["repair", "settle", "wake"]


def test_ocr_retry_precedes_index_asset(dagbag):
    dag = dagbag.dags["collect_sources"]
    task = dag.get_task("retry_ocr")
    assert task.upstream_task_ids == {"collect"}
    assert task.downstream_task_ids == {"verify_ocr"}
    assert task.retries == 1
    verify = dag.get_task("verify_ocr")
    assert verify.downstream_task_ids == {"record"}
    assert verify.retries == 1
