"""
색인 DAG가 **실제로 배포하는 값**을 고정한다 — 오케스트레이터 없이 확인한다.

이 파일이 따로 필요한 이유는 `tests/unit/test_collection_dag_contract.py`의 머리말과 같다.
모듈 테스트는 그 파일 안의 테스트 전용 값을 보므로, 운영에 쓰이는 값이 바뀌어도 통과한다.
파싱 테스트(`tests/dags/`)는 오케스트레이터가 없으면 통째로 건너뛰어진다. 그래서 **항상 도는
자리**에서 실제 값을 본다.

`dags.index_changes`를 불러오지 않는 이유도 같다 — 그 모듈이 오케스트레이터를 불러온다. 값을
소유한 `dags._config`만 불러오고, DAG 파일이 그 값을 쓰는지는 구문으로 확인한다.
"""

from __future__ import annotations

import ast
from datetime import timedelta

import pytest

from dags._config import REPO_ROOT, IndexConfig

DAG_FILE = REPO_ROOT / "dags" / "index_changes.py"
COLLECTION_DAG = REPO_ROOT / "dags" / "collect_sources.py"
DEPLOY_SCRIPT = REPO_ROOT / "scripts" / "gcp_deploy_rag.sh"
REINDEX_DAG = REPO_ROOT / "dags" / "reindex_all.py"
COMPOSE_FILE = REPO_ROOT / "docker-compose.rag-gcp.yml"

_ENV_NAMES = (
    "INDEX_GCP_PROJECT",
    "INDEX_GCP_ZONE",
    "INDEX_VM_NAME",
    "INDEX_REMOTE_DIRECTORY",
    "INDEX_COMPOSE_FILE",
    "INDEX_COMPOSE_PROJECT",
    "INDEX_ENV_FILES",
    "INDEX_SERVICE",
    "INDEX_COMPOSE_PROFILE",
    "REINDEX_COMPOSE_PROFILE",
    "REINDEX_SERVICE",
    "INDEX_MAX_NEW_PER_DAY",
    "INDEX_MAX_PASSES",
    "INDEX_TASK_RETRIES",
    "INDEX_TIMEOUT_MINUTES",
)


@pytest.fixture
def config(monkeypatch) -> IndexConfig:
    """환경 주입이 없을 때의 값 — 배포가 아무것도 주지 않으면 이것이 쓰인다."""
    for name in _ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    return IndexConfig.from_environment()


def _source() -> str:
    return DAG_FILE.read_text(encoding="utf-8")


def _calls_in(path, function_name: str) -> set[str]:
    """그 함수 본문에서 **실제로 불린** 이름들.

    글자 검색으로는 주석과 문서화 문자열에 적힌 이름이 함께 걸려, 호출을 지워도 통과한다.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == function_name:
            called: set[str] = set()
            for inner in ast.walk(node):
                if not isinstance(inner, ast.Call):
                    continue
                func = inner.func
                if isinstance(func, ast.Name):
                    called.add(func.id)
                elif isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
                    called.add(f"{func.value.id}.{func.attr}")
            return called
    raise AssertionError(f"{path.name}에 `{function_name}` 함수가 없다")


def _dag_keywords() -> dict[str, ast.expr]:
    """실제 DAG 선언에 넘긴 인자. 글자가 아니라 구문으로 읽는다."""
    tree = ast.parse(_source(), filename=str(DAG_FILE))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "dag":
            return {kw.arg: kw.value for kw in node.keywords if kw.arg}
    raise AssertionError("DAG 선언을 찾지 못했다")


# ---------------------------------------------------------------------------
# 재시도 소유권 — 둘이 함께 세면 공고가 설계보다 빨리 포기 상태에 닿는다
# ---------------------------------------------------------------------------
def test_the_orchestrator_does_not_retry(config):
    """저장소가 실패 횟수를 세고 다음 시도를 미루고 한도를 넘으면 포기로 표시한다.

    여기서 또 세면 **같은 실패가 두 번 세어진다.** 저장소 쪽 한도가 5회이므로, 작업 재시도가
    1회만 있어도 포기까지 걸리는 실제 실패 횟수가 절반이 된다 — 그 공고는 다시 색인되지 않고,
    그 사실은 아무것도 실패시키지 않는다.
    """
    assert config.task_retries == 0


def test_the_retry_count_is_one_named_value(config):
    """소유권을 옮기기로 하면 고칠 자리가 **한 곳**이어야 한다.

    DAG 파일이 횟수를 직접 적으면 설정의 값과 둘이 되고, 한쪽만 바꿔도 아무것도 실패하지 않는다.
    """
    assert "retries=CONFIG.task_retries" in _source()
    assert "retries=1" not in _source()


# ---------------------------------------------------------------------------
# 끝나지 않는 작업이 되지 않는다
# ---------------------------------------------------------------------------
def test_the_pass_limit_is_bounded(config):
    """상한이 없으면 변경이 계속 들어올 때 이 작업이 끝나지 않고 다음 회차를 막는다."""
    assert 1 <= config.max_passes <= 200


def test_the_task_has_a_timeout(config):
    """응답 없는 회차가 무한히 "도는 중"으로 남으면, 회차 중복을 막아 둔 설정 때문에 이후 모든
    색인이 큐에서 멈춘다."""
    assert timedelta(minutes=5) <= config.timeout <= timedelta(hours=6)
    assert "execution_timeout=CONFIG.timeout" in _source()


def test_the_budget_is_bounded(config):
    """상한이 사라지면 변경이 몰린 날 임베딩 요청이 제한 없이 나간다."""
    assert 1 <= config.max_new_per_day <= 5000


# ---------------------------------------------------------------------------
# 전환이 끝났다 — 색인을 깨우는 자리가 여기 하나다
# ---------------------------------------------------------------------------
def test_the_dag_is_born_awake():
    """상시 워커를 배포가 내렸으므로, 멈춘 채로 태어나면 **색인이 아무도 하지 않는다.**

    그 상태는 아무것도 실패시키지 않는다 — 수집은 계속 돌고 검색은 옛 벡터로 답한다. 이 짝은
    `scripts/checks/duplicate_schedule.py`가 소유하지만, 그 검사기는 "둘 다 켜진 것"만 막는다
    (둘 다 꺼진 것도 통과한다). 그래서 어느 쪽을 골랐는지는 여기서 고정한다.
    """
    keywords = _dag_keywords()

    assert isinstance(keywords["is_paused_upon_creation"], ast.Constant)
    assert keywords["is_paused_upon_creation"].value is False


def test_only_one_round_runs_at_a_time():
    """두 회차가 같은 큐를 보면 뒤쪽은 저장소 잠금에 거절당해 실패로 끝난다 — 실패가 아닌
    것이 빨간불이 된다."""
    keywords = _dag_keywords()

    assert isinstance(keywords["max_active_runs"], ast.Constant)
    assert keywords["max_active_runs"].value == 1


def test_the_dag_does_not_catch_up():
    """자산이 여러 번 갱신된 뒤 켜지면, 따라잡기가 켜져 있으면 과거 회차가 한꺼번에 돈다."""
    keywords = _dag_keywords()

    assert isinstance(keywords["catchup"], ast.Constant)
    assert keywords["catchup"].value is False


# ---------------------------------------------------------------------------
# 수집과 색인이 **한 흐름**으로 이어진다
# ---------------------------------------------------------------------------
def test_the_index_dag_is_woken_by_the_collection_round_not_by_a_clock():
    """시각으로 깨우면 "이번 수집의 변경이 색인에 들어갔나"를 이어서 볼 수 없다 — 그 연결이
    이 작업의 목표였다."""
    keywords = _dag_keywords()
    schedule = keywords["schedule"]

    assert isinstance(schedule, ast.List)
    assert len(schedule.elts) == 1
    assert isinstance(schedule.elts[0], ast.Name)
    assert schedule.elts[0].id == "COLLECTION_ROUND"


def test_the_asset_is_not_defined_in_a_file_that_defines_a_dag():
    """자산을 DAG 파일에 두면 **그 DAG가 화면에서 사라진다.**

    수집 파일이 색인 파일에서 자산을 가져오면, 오케스트레이터가 수집 파일을 읽을 때 색인 파일이
    함께 실행되어 색인 DAG가 거기서 먼저 등록된다. 그 뒤 색인 파일 자체를 읽을 때는 같은
    식별자가 이미 있어 **버려진다** — 아무것도 실패하지 않고 "한 번도 돌지 않음"으로 남는다.
    실제로 그 상태였고, 오케스트레이터 환경에서 읽어 보고서야 드러났다.
    """
    source = (REPO_ROOT / "dags" / "_assets.py").read_text(encoding="utf-8")

    assert "COLLECTION_ROUND" in source
    assert "@dag" not in source


def test_the_collection_dag_produces_the_same_asset():
    """두 쪽이 같은 자산을 가리키지 않으면 **색인이 영원히 깨어나지 않는다.** 그 상태는 아무
    것도 실패시키지 않는다 — 색인 DAG가 "한 번도 돌지 않음"으로 조용히 남는다."""
    collection = COLLECTION_DAG.read_text(encoding="utf-8")

    assert "from dags._assets import COLLECTION_ROUND" in collection
    assert "outlets=[COLLECTION_ROUND]" in collection


def test_the_asset_hangs_on_the_recording_task_not_the_verdict():
    """한 소스가 실패해 그 회차가 빨간불이 되어도 **성공한 소스의 변경은 색인해야 한다.**

    판정 작업에 매달면 소스 하나의 실패가 나머지 소스의 변경까지 색인에서 빠뜨린다.
    """
    tree = ast.parse(COLLECTION_DAG.read_text(encoding="utf-8"), filename=str(COLLECTION_DAG))
    owners = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        for decorator in node.decorator_list:
            if isinstance(decorator, ast.Call) and any(
                kw.arg == "outlets" for kw in decorator.keywords
            ):
                owners.append(node.name)

    assert owners == ["record"]


# ---------------------------------------------------------------------------
# 기본값이 실제 배포 산출물과 어긋나지 않는다
# ---------------------------------------------------------------------------
# 묶음 값(디렉터리·묶음 이름·환경파일 목록·서비스 이름)의 대조는 여기 없다 —
# `scripts/check_index_parity.py`가 집합 같음으로 본다. 한 방향 포함만 보던 때 비밀값 환경파일
# 하나가 배선에서 빠진 채 통과했고, 같은 사실을 두 곳에서 들면 한쪽만 고쳐진다.
def test_the_default_machine_is_the_one_the_deploy_script_targets(config):
    deploy = DEPLOY_SCRIPT.read_text(encoding="utf-8")

    assert config.vm_name in deploy
    assert config.zone in deploy


def test_the_compose_file_name_is_the_one_in_the_repository(config):
    assert (REPO_ROOT / config.compose_file).is_file()


# ---------------------------------------------------------------------------
# 벡터 저장소는 밖에서 닿을 수 없다 — 그래서 원격 실행이 강제된다
# ---------------------------------------------------------------------------
def test_the_vector_store_is_not_exposed_outside_its_compose_network():
    """이 사실이 바뀌면 **원격 실행이 더 이상 강제되지 않는다** — 설계의 전제가 달라진다.

    지금은 저장소 서비스에 포트 공개가 없어서 그 묶음 밖에서는 주소가 존재하지 않는다. 누군가
    포트를 열면 더 단순한 구성이 가능해지고, 동시에 저장소가 네트워크에 노출된다. 어느 쪽이든
    사람이 알아야 하는 변화다.
    """
    compose = COMPOSE_FILE.read_text(encoding="utf-8")
    block = compose.split("  postgres:", 1)[1].split("\n  api:", 1)[0]

    assert "ports:" not in block


def test_neither_verdict_task_is_retried():
    """판정은 이미 기록된 요약에서 계산한다 — **재시도해도 같은 결과가 나온다.**

    물려받은 기본 재시도를 그대로 두면 빨간불이 그만큼 늦게 뜨고, 그 사이 회차가 "재시도
    대기"로 남아 끝나지도 실패하지도 않는다. 실제로 그 상태를 만들어 확인했다.
    """
    for path in (DAG_FILE, COLLECTION_DAG):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        verdicts = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == "verify"
        ]
        assert verdicts, f"{path.name}에 판정 작업이 없다"
        for node in verdicts:
            retries = [
                kw.value
                for decorator in node.decorator_list
                if isinstance(decorator, ast.Call)
                for kw in decorator.keywords
                if kw.arg == "retries"
            ]
            assert retries, f"{path.name}의 판정 작업이 재시도 횟수를 정하지 않았다"
            assert isinstance(retries[0], ast.Constant) and retries[0].value == 0


def test_the_collection_verdict_warns_about_empty_sources():
    """0건을 가져온 소스가 **보이기는 해야 한다.**

    실패로 두지 않는 이유는 `empty_reason`에 있다(새 공고가 없는 회차는 정상이다). 그렇다고
    버리면 0건이 성공과 구별되지 않고, 실제로 그 상태였다 — 열세 소스 중 둘이 한 건도
    가져오지 않았는데 회차가 전부 초록이었다.
    """
    # 글자로 찾지 않고 **불린 함수**를 본다. 글자로 보면 본문의 주석에 적힌 이름에 걸려,
    # 호출을 지워도 통과한다 — 실제로 그렇게 통과했다.
    called = _calls_in(COLLECTION_DAG, "verify")

    assert "warning_reasons" in called
    assert "logger.warning" in called


def test_every_verdict_delegates_the_send_then_fail_order():
    """**순서를 자리마다 적지 않는다.**

    보내고 나서 실패시키는 순서는 판정하는 모든 자리에서 반복된다(수집·색인·전수 색인).
    자리마다 적으면 자리마다 틀릴 수 있고, 그걸 막으려면 자리마다 검사를 둬야 한다. 한 곳에
    두면 **한 곳만 맞으면 된다** — 그래서 여기서는 "그 한 곳을 쓰는가"만 본다.

    직접 올리는 것도 막는다. 직접 올리면 그 자리에서 순서가 다시 문제가 된다.
    """
    # 전수 색인 DAG에는 판정 작업이 **하나도 없다.** 그 색인은 연산자가 돌리므로 실패가 그
    # 자리에서 빨간불이 되고(감쌀 일이 없다), 워커를 멈추고 켜던 두 작업은 그 워커가 사라져
    # 함께 없어졌다 — 색인을 깨우는 자리가 수집 회차 DAG로 옮겨졌다.
    verdicts = (
        (COLLECTION_DAG, "verify"),
        (DAG_FILE, "verify"),
    )
    assert verdicts, "판정 자리를 하나도 보지 않는다 — 이 확인이 공회전한다"
    for path, function in verdicts:
        called = _calls_in(path, function)

        assert "fail_with_alert" in called, f"{path.name}:{function}"
        for raiser in ("RuntimeError", "AlreadyReported"):
            assert raiser not in called, (
                f"{path.name}:{function}이 직접 올린다 — 순서가 다시 그 자리의 문제가 된다"
            )


def test_the_order_is_right_where_it_lives():
    """한 곳에 모았으니 **그 한 곳의 순서**를 본다. 먼저 올리면 알림이 나가지 않는다."""
    sender = REPO_ROOT / "scripts" / "orchestration" / "notifications.py"
    tree = ast.parse(sender.read_text(encoding="utf-8"), filename=str(sender))
    body = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "fail_with_alert"
    )

    found = []
    for node in ast.walk(body):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            # 올리는 예외는 `AlreadyReported`다 — 죽음 콜백이 같은 실패를 두 번째로 알리지
            # 않게 하는 표식이고, 표식을 예외의 **종류**로 둔 이유는 사유 글자를 맞춰 보는 쪽이
            # 사유 문장을 고치는 날 조용히 깨지기 때문이다.
            if node.func.id in {"notify", "AlreadyReported"}:
                kind = "notify" if node.func.id == "notify" else "raise"
                found.append((node.lineno, node.col_offset, kind))
    # 줄 위치로 정렬한다 — `ast.walk`는 원문 순서를 보장하지 않는다.
    assert [kind for _, _, kind in sorted(found)] == ["notify", "raise"]


def test_an_empty_reason_sends_nothing_and_does_not_fail():
    """사유가 없을 때 보내면 **멀쩡한 회차마다 알림이 온다** — 사람이 알림을 무시하게 된다."""
    from scripts.orchestration.notifications import WebhookTarget, fail_with_alert

    class _Logger:
        def warning(self, *args: object) -> None:
            raise AssertionError("사유가 없는데 알림을 남겼다")

    fail_with_alert(WebhookTarget(url="https://example.invalid/hook"), "제목", "", _Logger())


def test_the_send_result_is_logged_where_the_order_lives():
    """주소가 비면 조용히 꺼지므로, 꺼진 줄 모르고 "실패가 없다"고 읽는 일을 막아야 한다.

    **판정 작업이 아니라 그 순서를 모아 둔 자리를 본다.** 보내기 결과를 남기는 일도 그쪽으로
    옮겨졌기 때문이다. 전에는 판정 작업을 보면서 `or`로 파일 전체 문자열 검색을 붙여 뒀는데,
    그러면 주석이나 다른 함수에 그 글자만 있어도 통과한다 — 단언이 아무것도 보지 않았다.

    전에는 `logger.warning`을 직접 부르는 것을 고정했다. 지금은 그 일이 `log_incident`로
    옮겨졌다 — **알림으로 나간 보고를 작업 로그에도 남기는** 자리이고, 보내기 결과도 그 머리줄에
    들어간다. 화면(오케스트레이터 UI·컨테이너 로그)은 작업 로그만 보여 주므로, 전문을 알림에만
    실으면 화면을 보는 사람은 "종료 코드 1"까지만 읽는다 — 색인 회차가 아홉 번 실패하는 동안
    실제로 그랬다.

    부르는 **이름**을 고정하는 이유: 그 호출이 사라지면 화면이 다시 비는데, 그 사실은 아무것도
    실패시키지 않는다. 남기는 내용 자체는 `tests/unit/test_failure_evidence.py`가 실제 로그를
    받아 확인한다.
    """
    sender = REPO_ROOT / "scripts" / "orchestration" / "notifications.py"

    assert "log_incident" in _calls_in(sender, "fail_with_alert")
    # 죽은 작업 쪽도 같은 자리를 지나야 한다 — 그쪽이 더 심한 실패다(판정까지 가지 못한다).
    assert "log_incident" in _calls_in(sender, "send")


def test_the_external_watchdog_uses_the_same_sender():
    """두 벌을 만들면 한쪽만 고쳐진다 — 알림 모양이 갈리거나 한쪽이 조용히 꺼진다."""
    watchdog = (REPO_ROOT / "scripts" / "verify_deployment.py").read_text(encoding="utf-8")

    assert "from scripts.orchestration.notifications import" in watchdog
    assert "notify(" in watchdog
    # 꺼짐 여부를 사람이 읽을 자리도 함께 내보낸다.
    assert "readiness(" in watchdog


def test_the_watchdog_keeps_its_exit_code_path():
    """웹훅이 죽어도 알림이 아예 사라지지 않아야 한다 — 종료 코드로 알리는 수단을 남긴다."""
    watchdog = (REPO_ROOT / "scripts" / "verify_deployment.py").read_text(encoding="utf-8")
    failure_block = watchdog.split("if failures:", 1)[1]

    assert "sys.exit(1)" in failure_block


def test_the_refinement_gate_judges_only_the_refinement_feature():
    """**전부를 보는 판정을 관문에 쓰면 정제와 무관한 기능 때문에 정제가 막힌다.**

    실제로 그랬다 — 알림 주소를 넣지 않은 것은 지금의 정상인데(비밀값 정합 검사가 그렇게
    선언했다) 그 때문에 정제의 첫 작업이 영원히 실패했다.
    """
    from dags._config import REFINEMENT_FEATURE, RefinementConfig

    entrypoint = RefinementConfig.from_environment().readiness_entrypoint

    assert "--feature" in entrypoint
    assert REFINEMENT_FEATURE in entrypoint


def test_the_refinement_feature_name_exists_in_the_readiness_report():
    """이름이 어긋나면 관문이 "그런 기능 없음"으로 끝나 정제가 또 막힌다."""
    from dags._config import REFINEMENT_FEATURE
    from src.shared.config.readiness import FEATURES

    assert REFINEMENT_FEATURE in {feature.name for feature in FEATURES}


# ---------------------------------------------------------------------------
# 배포 산출물과 어긋나지 않는가 — 어긋나면 **배포 뒤에야** 드러난다
# ---------------------------------------------------------------------------
def test_the_full_reindex_uses_the_service_built_for_it(config):
    """증분용 정의를 빌려 쓰면 전수 배치에 맞춰진 상한·기본값이 사라진다.

    전수 배치를 위해 만들어진 정의가 이미 있는데 처음에는 그것을 못 보고 증분용을 돌려 썼다.
    그 정의가 묶음 파일에 실재하는지는 색인 경로 동일성 검사가 본다 — 여기서는 **둘이 다른
    서비스**라는 것만 본다.
    """
    assert config.reindex_service != config.service


def test_the_reindex_service_can_reach_the_source_ledger(config):
    """전수 색인은 **원장을 직접 전수 조회**한다 — 그 접속이 없으면 세대를 만들 수 없다."""
    compose = COMPOSE_FILE.read_text(encoding="utf-8")
    # 서비스 블록은 **다음 같은 깊이의 서비스 이름**까지다. 더 얕은 구분자로 자르면 첫 줄만
    # 잡혀 이 확인이 아무것도 보지 않는다.
    after = compose.split(f"  {config.reindex_service}:", 1)[1]
    kept = []
    for line in after.splitlines():
        starts_a_sibling = (
            line.startswith("  ") and not line.startswith("    ") and line.strip().endswith(":")
        )
        if (line and not line[0].isspace()) or starts_a_sibling:
            break
        kept.append(line)
    block = "\n".join(kept)

    assert "MONGODB_URI" in block or "env_file" in block, (
        f"{config.reindex_service}가 원장 접속을 받지 못한다: {block[:200]}"
    )


def test_the_worker_service_is_the_one_the_deploy_script_starts(config):
    """멈추고 켜는 대상이 배포가 띄우는 것과 다르면, 멈췄다고 믿는 채로 그것이 계속 돈다."""
    deploy = DEPLOY_SCRIPT.read_text(encoding="utf-8")

    assert config.service in deploy


def test_the_collection_round_carries_the_history_write_result():
    """**기록 결과를 버리면 저장소가 죽은 날에도 회차가 초록이다.**

    기록 실패는 다른 어느 수치도 바꾸지 않는다 — 수집은 이미 끝났기 때문이다. 결과를 요약에
    싣지 않으면 판정이 볼 것이 없고, 대시보드는 낡은 값을 보여 주면서 화면은 전부 초록이다.
    """
    source = COLLECTION_DAG.read_text(encoding="utf-8")
    recorder = source.split("def record(", 1)[1].split("@task", 1)[0]

    assert "record_exit_code" in recorder, "기록 결과를 요약에 싣지 않는다"
    assert "record_summary(CONTAINER, summary).exit_code" in recorder


def test_the_collection_verdict_judges_the_history_write_separately():
    """수집 실패와 기록 실패는 **손 쓸 곳이 다르다**(대상 사이트 쪽과 저장소 쪽)."""
    called = _calls_in(COLLECTION_DAG, "verify")

    assert "record_failure_reason" in called


def test_the_dag_tells_a_person_when_a_job_is_abandoned():
    """포기한 작업은 기다려도 더 돌려도 저절로 색인되지 않는다 — **사람에게 가야 한다.**

    그 상태를 읽는 곳이 하나도 없어서, 포기된 공고는 영구히 미색인으로 남고 회차는 초록으로
    끝났다. 로그만 남기면 아무도 보지 않으므로 알림까지 보내는지 본다.
    """
    source = DAG_FILE.read_text(encoding="utf-8")

    from scripts.orchestration.indexing import index_warning_reports

    assert "index_warning_reports(" in source
    reports = index_warning_reports(
        {"abandoned": 1, "vector_total": 100, "vector_indexed": 94}, context=()
    )
    assert [title for title, _ in reports] == ["색인 포기 발생", "벡터 생성률 하락"]
    assert "notify_incident(" in source, (
        "DAG가 포기를 알리지 않는다 — 로그만 남으면 아무도 보지 않는다"
    )


def test_abandonment_does_not_turn_the_round_red():
    """포기한 수는 저절로 줄지 않는다.

    실패로 바꾸면 그 뒤의 **모든 회차가 영구히 빨간불**이 되고, 그러면 그 빨간불은 새로 생긴
    문제를 더 이상 알려주지 못한다. 그래서 알리기만 하고 실패시키지 않는지 구문으로 본다.
    """
    tree = ast.parse(DAG_FILE.read_text(encoding="utf-8"), filename=str(DAG_FILE))

    failing_calls = {
        node.func.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    assert failing_calls & {"notify", "notify_incident"}

    # 포기를 다루는 가지 안에서 실패로 올리는 호출이 일어나면 안 된다.
    for node in ast.walk(tree):
        if not isinstance(node, ast.For):
            continue
        condition = ast.dump(node.iter)
        if "index_warning_reports" not in condition:
            continue
        inside = {
            inner.func.id
            for inner in ast.walk(node)
            if isinstance(inner, ast.Call) and isinstance(inner.func, ast.Name)
        }
        assert "fail_with_alert" not in inside, (
            "포기를 실패로 올린다 — 그 뒤 모든 회차가 영구히 빨간불이 된다"
        )


# ---------------------------------------------------------------------------
# 긴 작업은 자리를 붙들지 않는다
# ---------------------------------------------------------------------------
def test_the_full_reindex_runs_through_the_detached_operator():
    """여섯 시간짜리 작업을 **직접 돌리지 않는다.**

    직접 돌리면 둘이 함께 깨진다: 그 작업이 워커 자리를 끝까지 붙들고, 오케스트레이터가 중간에
    죽으면 원격 작업이 **아무도 보지 않는 채로 계속 돈다**(설계안의 미해결 항목이었다).
    전용 연산자는 분리해 띄우고 감시를 넘기므로 둘 다 풀린다.
    """
    source = REINDEX_DAG.read_text(encoding="utf-8")

    assert "SSHRemoteJobOperator" in source
    # 직접 돌리는 함수로 되돌아가면 안 된다 — 글자가 아니라 **실제 호출**로 본다.
    tree = ast.parse(source, filename=str(REINDEX_DAG))
    called = {
        node.func.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    assert "reindex_all" not in called, "전수 색인을 다시 직접 돌린다 — 자리를 붙들고 고아가 된다"


def test_the_long_job_has_exactly_one_time_limit():
    """같은 것에 숫자가 둘이면 한쪽만 올린 날 **더 작은 쪽이 조용히 이긴다.**"""
    tree = ast.parse(REINDEX_DAG.read_text(encoding="utf-8"), filename=str(REINDEX_DAG))
    limits = [
        keyword.arg
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        for keyword in node.keywords
        if keyword.arg in {"timeout", "execution_timeout"}
    ]

    assert limits == ["timeout"], f"제한 시간이 여러 자리에 있다: {limits}"


def test_the_remote_platform_is_stated_not_guessed():
    """자동 판별은 원격 셸이 달라지는 날 어긋난다 — 그때 증상은 "작업이 끝났는지 모른다"다."""
    source = REINDEX_DAG.read_text(encoding="utf-8")

    assert 'remote_os="posix"' in source


def test_a_failed_round_leaves_its_working_directory():
    """성공만 치운다 — 실패한 회차를 지우면 **왜 실패했는지 볼 것이 사라진다.**"""
    source = REINDEX_DAG.read_text(encoding="utf-8")

    assert 'cleanup="on_success"' in source
