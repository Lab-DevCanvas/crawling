"""
수집 DAG가 **실제로 배포하는 값**을 고정한다 — 오케스트레이터 없이 확인한다.

## 왜 이 파일이 따로 필요한가

`tests/unit/test_orchestration_containers.py`의 메모리 보호 단언들은 그 파일 안의 **테스트 전용
스펙**을 본다. 그래서 운영에 실제로 쓰이는 값이 바뀌어도 전부 통과한다 — 실제로 상한을 `40g`으로,
환경파일을 없는 경로로 바꿔도 모든 관문이 초록이었다. **기계를 통째로 멈추게 한 사고의 결과물인
상한이 사실상 무제한이 되어도 아무도 모르는 상태였다.**

파싱 테스트(`tests/dags/`)도 이 값을 보지 않고, 그 파일은 오케스트레이터가 없으면 통째로
건너뛰어진다. 그래서 **항상 도는 자리**에서 실제 값을 본다.

여기서 `dags.collect_sources`를 불러오지 않는 이유: 그 모듈은 오케스트레이터를 불러온다. 대신
값을 소유한 `dags._config`만 불러오고, DAG 파일이 그 값을 쓰는지는 글자로 확인한다.
"""

from __future__ import annotations

import ast
from datetime import timedelta

import pytest

from dags._config import REPO_ROOT, CollectionConfig

DAG_FILE = REPO_ROOT / "dags" / "collect_sources.py"
CRONTAB = REPO_ROOT / "cron" / "crontab.example"


@pytest.fixture
def config(monkeypatch) -> CollectionConfig:
    """환경 주입이 없을 때의 값 — 배포가 아무것도 주지 않으면 이것이 쓰인다."""
    for name in (
        "COLLECTOR_IMAGE",
        "COLLECTOR_MEMORY_LIMIT",
        "COLLECTOR_ENV_FILE",
        "COLLECTOR_MAX_CONCURRENT_SOURCES",
        "COLLECTOR_SOURCE_TIMEOUT_MINUTES",
    ):
        monkeypatch.delenv(name, raising=False)
    return CollectionConfig.from_environment()


# ---------------------------------------------------------------------------
# 메모리 보호 — 실제 값
# ---------------------------------------------------------------------------
def test_the_real_memory_limit_is_bounded(config):
    """상한이 사라지거나 터무니없이 커지면 수집이 기계 메모리를 모두 먹는다 — 실제로 그렇게
    기계가 통째로 응답 불능이 된 적이 있고, 지금 상한이 그 사고의 결과다."""
    assert config.memory_limit.endswith("m"), "상한은 메가바이트 단위로 적는다"
    megabytes = int(config.memory_limit.removesuffix("m"))
    assert 0 < megabytes <= 1024, f"상한 {config.memory_limit}는 한 소스에 과하다"


def test_only_one_source_runs_at_a_time_by_default(config):
    """**이것이 이 파일의 핵심이다.**

    소스마다 상한이 있어도 동시에 돌면 상한이 더해진다. 소스가 열셋이면 400MB가 5.2GB가 되고,
    그것은 설계가 배분한 몫을 넘긴다. 올리려면 그 기계의 여유를 재서 올린다.
    """
    assert config.max_concurrent_sources == 1


def test_a_source_has_a_timeout(config):
    """없으면 응답 없는 컨테이너가 무한히 도는 중으로 남고, 회차 중복 방지 때문에 **이후 모든
    예정 수집이 멈춘다.** cron은 회차가 독립이라 그런 일이 없었다."""
    assert timedelta(0) < config.source_timeout <= timedelta(hours=2)


def test_the_environment_file_path_is_absolute(config):
    """상대 경로는 명령을 실행하는 프로세스의 작업 디렉터리에서 풀린다. 작업 런너의 그것은 `/`라
    배포에서 환경파일을 못 찾고, 더 나쁘게는 **그 자리의 다른 환경파일로 수집한다.**"""
    from pathlib import Path

    assert Path(config.env_file).is_absolute()


def test_the_image_name_is_not_empty(config):
    assert config.image.strip()


# ---------------------------------------------------------------------------
# 환경으로 덮을 수 있어야 한다 — 기계가 아직 정해지지 않았다
# ---------------------------------------------------------------------------
def test_every_value_can_be_overridden(monkeypatch):
    """코드에 박아 두면 기계를 옮길 때 코드를 고쳐야 한다."""
    monkeypatch.setenv("COLLECTOR_IMAGE", "다른이미지")
    monkeypatch.setenv("COLLECTOR_MEMORY_LIMIT", "800m")
    monkeypatch.setenv("COLLECTOR_ENV_FILE", "/srv/배포위치/환경파일")
    monkeypatch.setenv("COLLECTOR_MAX_CONCURRENT_SOURCES", "2")
    monkeypatch.setenv("COLLECTOR_SOURCE_TIMEOUT_MINUTES", "45")

    config = CollectionConfig.from_environment()

    assert config.image == "다른이미지"
    assert config.memory_limit == "800m"
    assert config.env_file == "/srv/배포위치/환경파일"
    assert config.max_concurrent_sources == 2
    assert config.source_timeout == timedelta(minutes=45)


def test_a_blank_override_falls_back_to_the_default(monkeypatch, config):
    """배포가 빈 값을 주는 일이 있다 — 그때 빈 이미지 이름으로 컨테이너를 띄우면 안 된다."""
    monkeypatch.setenv("COLLECTOR_IMAGE", "   ")

    assert CollectionConfig.from_environment().image == config.image


# ---------------------------------------------------------------------------
# 수집 시각 — 진짜 출처와 맞춰 본다
# ---------------------------------------------------------------------------
def _dag_constant(name: str) -> str:
    """DAG 파일에서 상수 값을 글자로 읽는다(그 모듈을 불러오지 않기 위함)."""
    tree = ast.parse(DAG_FILE.read_text(encoding="utf-8"), filename=str(DAG_FILE))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == name for t in node.targets
        ):
            assert isinstance(node.value, ast.Constant), f"{name}은 상수여야 한다"
            return str(node.value.value)
    raise AssertionError(f"DAG 파일에 {name}이 없다")


def _is_cron_field(value: str) -> bool:
    """시각 표기인가 — 숫자와 `*,-/`만으로 이루어졌는가."""
    return bool(value) and all(character in "0123456789*,-/" for character in value)


def _retired_crontab_schedule() -> str:
    """꺼 둔 crontab 줄이 적은 시각.

    **주석까지 읽는 이유**: 그 예약은 오케스트레이터로 넘어가면서 꺼졌지만, 줄 자체는 되돌릴 때
    읽으려고 남겨 두었다. 활성 줄만 읽으면 전환하는 순간 이 고정이 사라지고, 그러면 수집 시각이
    조용히 옮겨져도 아무것도 말하지 않는다.

    꺼져 있어야 한다는 것 자체는 `scripts/check_duplicate_schedule.py`가 반대쪽에서 본다 —
    둘이 함께 켜져 있으면 수집이 두 번 돈다.
    """
    for raw in CRONTAB.read_text(encoding="utf-8").splitlines():
        line = raw.lstrip().lstrip("#").strip()
        fields = line.split()
        # 분·시·일·월·요일 다섯 칸 뒤에 명령이 오는 줄만 예약으로 본다. 첫 칸이 시각 표기인지
        # 함께 보는 이유: 그 스크립트를 **설명하는 산문**도 같은 이름을 담고 있어, 이름만 보면
        # 그 문장이 예약으로 읽힌다(실제로 그렇게 읽혔다).
        if len(fields) > 5 and "collect_all.sh" in line and _is_cron_field(fields[0]):
            return " ".join(fields[:5])
    raise AssertionError("crontab 예시에서 수집 예약 줄을 찾지 못했다")


def test_the_dag_schedule_matches_the_crontab():
    """**이 테스트가 없으면 수집 시각을 고정하는 것이 아무것도 없다.**

    DAG의 상수를 DAG가 만든 값과 비교하는 것은 닫힌 고리다 — 둘이 함께 바뀌면 통과한다. 바깥
    출처는 전에 돌던 crontab이므로 그쪽과 맞춰 본다. 어긋나면 수집 시각이 조용히 옮겨지고,
    그러면 전환의 결과와 수집량 변화가 섞여 원인을 가릴 수 없다 — 전환했으니 더 필요하다.
    """
    schedule = _dag_constant("SCHEDULE_UTC")
    cron_fields = _retired_crontab_schedule()

    assert schedule == cron_fields, (
        f"DAG 시각({schedule})과 crontab 시각({cron_fields})이 다르다 — "
        f"수집 시각을 바꾸려면 양쪽을 함께 고칠 것"
    )


def test_the_crontab_entry_is_retired():
    """켜 둔 채로 두면 같은 수집이 두 번 돈다 — 대상 사이트에 요청이 두 배로 간다."""
    active = [
        line
        for line in CRONTAB.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]

    assert active == [], f"crontab 예시에 아직 켜진 줄이 있다: {active}"


# ---------------------------------------------------------------------------
# DAG가 그 값을 실제로 쓰는가
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "fragment",
    [
        "max_active_tasks=CONFIG.max_concurrent_sources",
        "max_active_tis_per_dag=CONFIG.max_concurrent_sources",
        "execution_timeout=CONFIG.source_timeout",
    ],
)
def test_the_dag_applies_the_limits(fragment):
    """값을 정의해 두고 쓰지 않으면 아무것도 막지 못한다 — 실제로 동시 실행 제한이 없는 상태였다."""
    assert fragment in DAG_FILE.read_text(encoding="utf-8")


def test_the_dag_builds_its_container_from_the_config():
    """값을 DAG 안에 다시 적으면 이 파일의 단언이 운영 값을 보지 못하게 된다."""
    source = DAG_FILE.read_text(encoding="utf-8")

    assert "CONFIG = CollectionConfig.from_environment()" in source
    for field in (
        "image=CONFIG.image",
        "memory_limit=CONFIG.memory_limit",
        "env_file=CONFIG.env_file",
    ):
        assert field in source, f"컨테이너 스펙이 설정에서 오지 않는다: {field}"
