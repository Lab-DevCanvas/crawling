"""
회차를 한 번 돌려 본다 — **그래프가 끝까지 흐르는지**는 돌려 봐야 안다.

## 왜 파싱 테스트로 부족한가

파싱 테스트는 파일이 읽히고 DAG가 등록되는지를 본다. 그것으로는 배선이 끊긴 것을 알 수 없고,
실제로 **단위 테스트·타입 검사·검사기가 전부 초록인 상태에서** 아래 둘이 숨어 있었다:

- 판정 작업이 물려받은 재시도 때문에 **회차가 끝나지도 실패하지도 않았다.**
- 성공한 수집의 출력을 버려 **0건을 가져온 소스가 성공과 구별되지 않았다.**

둘 다 회차를 돌려 보고서야 드러났다. 그래서 이 확인을 관문에 넣는다.

## 왜 연기 이미지인가

진짜 수집 이미지로 돌리면 소스 사이트에 요청이 나가고 저장소에 쓴다. 그러면 CI에서 매번 돌릴 수
없고, 돌리지 못하는 관문은 관문이 아니다. 연기 이미지는 **진짜 진입점의 출력 모양만** 흉내내므로
밖으로 나가는 요청도, 저장도 없다.

확인하는 것은 **결과값이 아니라 배선**이다: 작업이 전부 돌았는가, 매핑이 소스 수만큼 풀렸는가,
실패가 판정까지 전달되는가.

## 왜 건너뛰기를 느슨하게 두지 않는가

오케스트레이터나 컨테이너 실행 수단이 없는 환경에서는 돌 수 없다. 그렇다고 단언을 약하게 하면
"연기 테스트가 있다"는 말이 사실이 아니게 된다. 돌릴 수 없는 환경에서만 건너뛰고, CI는 그
전제(오케스트레이터 설치, 연기 이미지 존재)를 **별도 단계로 확인한다**.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip(
    "airflow.sdk",
    reason="오케스트레이터가 이 환경에 없다 — requirements-airflow.txt로 만든 환경에서 돈다",
)

REPO_ROOT = Path(__file__).resolve().parents[2]
STUB_DIR = REPO_ROOT / "tests" / "dags" / "stub"

#: 연기 이미지의 이름. CI가 이 이름으로 미리 만들어 둔다.
STUB_IMAGE = "taco-collector-stub"

#: 연기 수집기가 내보내는 소스 이름. 이미지 안의 기본값과 같아야 한다.
STUB_SOURCES = ("alpha", "beta", "gamma")

#: 회차 하나가 이 시간을 넘기면 끊는다. 넘긴다는 것은 **끝나지 않는 상태**라는 뜻이고,
#: 그 상태는 실패로 보이지 않으므로 여기서 실패로 바꿔야 한다.
RUN_TIMEOUT_SECONDS = 420


def _docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    return (
        subprocess.run(  # noqa: S603 - 인자를 목록으로 넘긴다
            ["docker", "info"], capture_output=True, check=False
        ).returncode
        == 0
    )


def _image_present() -> bool:
    return (
        subprocess.run(  # noqa: S603
            ["docker", "image", "inspect", STUB_IMAGE], capture_output=True, check=False
        ).returncode
        == 0
    )


requires_runtime = pytest.mark.skipif(
    not _docker_available() or not _image_present(),
    reason=(
        f"컨테이너 실행 수단이나 연기 이미지({STUB_IMAGE})가 없다 — "
        f"`docker build -t {STUB_IMAGE} -f tests/dags/stub/Dockerfile .`로 만든다"
    ),
)


def _run_dag(monkeypatch, tmp_path: Path, **stub: str) -> subprocess.CompletedProcess[str]:
    """회차 하나를 돌린다. 오케스트레이터의 상태는 임시 디렉터리에만 남는다.

    ## 손잡이가 두 자리로 갈린다 — 섞으면 닿지 않는다

    연기 수집기는 **컨테이너 안에서** 돈다. 컨테이너는 `--env-file`로 넘긴 파일만 보고 **부모
    프로세스의 환경은 보지 않는다.** 그래서 연기 손잡이(`STUB_*`)를 부모 환경에 넣으면 조용히
    닿지 않고, 실패시키려 한 소스가 그냥 성공한다 — 실제로 그 상태였고, 컨테이너 실행 수단이
    있는 환경에서 돌려 보고서야 드러났다.

    | 어디에 넣나 | 누가 읽나 |
    |---|---|
    | 부모 환경(`monkeypatch`) | 배선이 도는 프로세스 — 오케스트레이터 설정과 이미지 이름 |
    | 환경파일(`--env-file`) | **컨테이너 안의 연기 수집기** — `STUB_*` |
    """
    env_file = _write_stub_env(tmp_path, stub)
    for name, value in {
        # 이 회차의 상태를 임시 디렉터리에 둔다 — 남겨 두면 다음 회차가 앞 회차의 결과를 본다.
        "AIRFLOW_HOME": str(tmp_path / "airflow"),
        "AIRFLOW__CORE__DAGS_FOLDER": str(REPO_ROOT / "dags"),
        "AIRFLOW__CORE__LOAD_EXAMPLES": "False",
        "PYTHONPATH": str(REPO_ROOT),
        "COLLECTOR_IMAGE": STUB_IMAGE,
        "COLLECTOR_ENV_FILE": str(env_file),
    }.items():
        monkeypatch.setenv(name, value)

    subprocess.run(  # noqa: S603
        [sys.executable, "-m", "airflow", "db", "migrate"],
        cwd=REPO_ROOT,
        capture_output=True,
        check=True,
        encoding="utf-8",
        errors="replace",
    )
    return subprocess.run(  # noqa: S603
        [sys.executable, "-m", "airflow", "dags", "test", "collect_sources"],
        cwd=REPO_ROOT,
        capture_output=True,
        check=False,
        timeout=RUN_TIMEOUT_SECONDS,
        encoding="utf-8",
        errors="replace",
    )


def _write_stub_env(tmp_path: Path, stub: dict[str, str]) -> Path:
    """연기 손잡이를 **컨테이너가 읽는 파일**에 적는다."""
    path = tmp_path / "stub.env"
    lines = [f"{name}={value}" for name, value in stub.items()]
    # 손잡이가 하나도 없어도 파일은 있어야 한다 — 배선이 경로를 넘기고, 없는 파일을 가리키면
    # 컨테이너 실행 자체가 실패한다.
    path.write_text("\n".join([*lines, ""]), encoding="utf-8")
    return path


def _states(output: str) -> dict[str, str]:
    """작업별 마지막 상태. 로그에서 뽑는다."""
    states: dict[str, str] = {}
    for line in output.splitlines():
        for task in ("sources", "collect", "record", "verify"):
            marker = f"collect_sources.{task} "
            if marker in line and "[" in line:
                state = line.rsplit("[", 1)[1].split("]", 1)[0]
                if state in {"success", "failed", "up_for_retry", "upstream_failed", "skipped"}:
                    states[task] = state
    return states


# ---------------------------------------------------------------------------
# 성공하는 회차 — 끝까지 흐르는가
# ---------------------------------------------------------------------------
@requires_runtime
def test_a_clean_round_runs_every_task_and_succeeds(monkeypatch, tmp_path):
    """작업 하나가 건너뛰어지거나 매핑이 풀리지 않아도 **파싱은 통과한다.**"""
    result = _run_dag(monkeypatch, tmp_path)

    assert "Marking run" in result.stdout + result.stderr
    assert "successful" in result.stdout + result.stderr, result.stdout[-3000:]


@requires_runtime
def test_the_mapping_expands_to_one_task_per_source(monkeypatch, tmp_path):
    """매핑이 풀리지 않으면 소스 하나만 수집되고, 그 사실은 아무것도 실패시키지 않는다."""
    result = _run_dag(monkeypatch, tmp_path)
    output = result.stdout + result.stderr

    for source in STUB_SOURCES:
        assert f"'source': '{source}'" in output or f'"source": "{source}"' in output, (
            f"{source}의 수집 결과가 회차에 없다"
        )


@requires_runtime
def test_the_record_task_receives_every_source(monkeypatch, tmp_path):
    """소스별 이력이 한 건으로 뭉치면 대시보드의 소스별 칸이 서로를 덮는다."""
    result = _run_dag(monkeypatch, tmp_path)
    output = result.stdout + result.stderr

    assert f"소스별 이력 {len(STUB_SOURCES)}건 기록" in output, output[-3000:]


@requires_runtime
def test_a_source_that_collected_nothing_is_visible_in_the_round(monkeypatch, tmp_path):
    """**0건을 가져온 소스가 성공과 구별되지 않던 것**이 이 확인의 이유다.

    배선이 성공한 수집의 출력을 버리면 건수가 어디에도 남지 않는다. 실제로 그 상태였고,
    열세 소스 중 둘이 한 건도 가져오지 않았는데 화면이 전부 초록이었다.
    """
    result = _run_dag(monkeypatch, tmp_path, STUB_EMPTY_SOURCES="beta")
    output = result.stdout + result.stderr

    assert "[beta] 0건 수집 완료" in output, output[-3000:]


# ---------------------------------------------------------------------------
# 실패하는 회차 — 빨간불이 되는가, 그리고 **끝나는가**
# ---------------------------------------------------------------------------
@requires_runtime
def test_a_failing_source_turns_the_round_red(monkeypatch, tmp_path):
    """수집 실패는 결과로 돌아오므로 모든 작업이 성공으로 끝난다 — 판정이 없으면 초록이다."""
    result = _run_dag(monkeypatch, tmp_path, STUB_FAIL_SOURCES="beta")
    output = result.stdout + result.stderr

    # 판정이 올리는 글을 그대로 본다 — 바꿔 적으면 실제로 무엇이 올라왔는지 확인하지 못한다.
    assert "실패한 소스가 있다: beta" in output, output[-3000:]
    assert _states(output).get("verify") == "failed", _states(output)


@requires_runtime
def test_a_failing_round_finishes_instead_of_waiting_to_retry(monkeypatch, tmp_path):
    """**끝나지 않는 회차는 실패로 보이지 않는다.**

    판정 작업이 물려받은 재시도 때문에 회차가 재시도 대기로 남아 끝나지도 실패하지도 않았다.
    실제로 그 상태를 만들어 확인했고, 그래서 판정에 재시도 0을 못 박았다.
    """
    result = _run_dag(monkeypatch, tmp_path, STUB_FAIL_SOURCES="beta")
    output = result.stdout + result.stderr

    assert _states(output).get("verify") != "up_for_retry", output[-2000:]
    assert "Marking run" in output
