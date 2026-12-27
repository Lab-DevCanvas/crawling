"""RAG 기계의 비밀값 선언과 그 렌더러.

## 왜 기계가 보는가

이 기계의 설정 파일은 오래 **손으로** 만들어졌다. 저장소에서 받아 올리는 길을 내면 두 가지가
조용히 틀어질 수 있다.

1. **빈 값으로 멀쩡한 설정을 덮는다.** 올린 파일이 기존 파일보다 우선하므로, 비밀값 저장소에
   키가 없을 때 빈 값이 나가면 그 키는 사라진 것과 같다. 그 실패는 배포가 끝난 뒤 검색이 죽는
   모습으로만 드러난다 — 그래서 렌더러가 **그 자리에서 실패해야** 한다.
2. **아무도 읽지 않는 비밀값이 기계에 쌓인다.** 선언한 키가 앱의 설정 필드도 아니고 Compose가
   쓰는 값도 아니면, 그 비밀값은 쓸모 없이 그 기계에 놓인다. 지켜야 할 것만 늘어난다.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

from src.shared.config import CRAWLING_ROOT
from src.shared.config.readiness import Settings, non_app_env_keys

DECLARATION = Path(CRAWLING_ROOT) / "deploy" / "rag-gcp" / "env.keys"
RENDERER = Path(CRAWLING_ROOT) / "scripts" / "render_rag_env.sh"
COMPOSE = Path(CRAWLING_ROOT) / "docker-compose.rag-gcp.yml"

_KEY_RE = re.compile(r"^(#?)\s*([A-Z][A-Z0-9_]*)=")

#: 앱의 설정 필드가 아닌데 선언해도 되는 키 — 사유와 함께 `src/shared/config/readiness.py`가
#: 소유한다. 여기서 사본을 두지 않는 이유: 두 곳에 적으면 한쪽만 늘어나고, 그때 비밀값 정합
#: 검사와 이 시험이 서로 다른 답을 낸다.
NON_APP = non_app_env_keys()


def _declared() -> list[tuple[str, bool]]:
    rows = []
    for line in DECLARATION.read_text(encoding="utf-8").splitlines():
        match = _KEY_RE.match(line)
        if match:
            rows.append((match.group(2), match.group(1) == ""))
    return rows


def test_the_declaration_is_not_empty():
    assert _declared(), "선언이 비어 있으면 렌더러가 빈 파일을 만들고, 그것은 조용히 통과한다"


def test_every_declared_key_is_read_by_something():
    """앱 설정이거나 Compose가 읽는 값이거나 — 둘 다 아니면 쓸모 없는 비밀값이다."""
    fields = {name.upper() for name in Settings.model_fields}
    compose_text = COMPOSE.read_text(encoding="utf-8")

    for key, _ in _declared():
        used_by_compose = key in NON_APP and f"${{{key}" in compose_text
        assert key in fields or used_by_compose, (
            f"{key}는 앱 설정 필드도 아니고 Compose가 읽는 값도 아니다 — "
            f"읽는 곳이 없는 비밀값을 그 기계에 두지 않는다"
        )


def _bash() -> str:
    """돌릴 수 있는 셸의 경로.

    윈도우에서 `bash`는 WSL 쪽으로 잡히고 그 안에는 이 저장소가 없다. CI(리눅스)에서는 첫
    후보가 바로 맞으므로 거기서는 **엄격히 돈다**. 어느 후보도 돌지 않으면 건너뛴다 —
    셸이 없는 환경의 실패를 이 시험의 실패로 보고하면 진짜 결함을 가린다.
    """
    for candidate in ("bash", "C:/Program Files/Git/bin/bash.exe"):
        try:
            probe = subprocess.run(
                [candidate, "-c", "exit 0"], capture_output=True, text=True, check=False
            )
        except OSError:
            continue
        if probe.returncode == 0:
            return candidate
    pytest.skip("실행할 수 있는 bash가 없다")


def _render(env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [_bash(), str(RENDERER), str(DECLARATION)],
        capture_output=True,
        text=True,
        # 출력 인코딩을 **명시한다.** 비우면 윈도우에서 플랫폼 로케일(GBK)로 읽으려다 한국어
        # 오류 문구에서 깨지고, 그 실패는 렌더러의 결함처럼 보인다 — CI와 로컬이 같은 결과를
        # 내야 이 시험이 의미가 있다.
        encoding="utf-8",
        errors="replace",
        env=env,
        check=False,
    )


def _full_env() -> dict[str, str]:
    """선언한 키만 채운 환경.

    실행 환경을 통째로 비우지 않는 이유: 셸과 `sed`·`mktemp`가 그 환경에서 살아야 한다(비우면
    렌더러가 아니라 셸이 실패하고, 그 실패는 이 시험이 보려는 것과 아무 관계가 없다). 그래서
    **선언한 키만** 지우고 채운다.
    """
    env = {key: value for key, value in os.environ.items() if not _KEY_RE.match(f"{key}=")}
    env |= {key: f"값-{key}" for key, required in _declared() if required}
    return env


def test_rendering_emits_every_required_key():
    result = _render(_full_env())

    assert result.returncode == 0, result.stderr
    rendered = dict(line.split("=", 1) for line in result.stdout.strip().splitlines())
    assert rendered == {key: f"값-{key}" for key, required in _declared() if required}


@pytest.mark.parametrize("value", ["", None])
def test_a_missing_required_key_fails_loudly(value):
    """빈 값이 나가면 서버의 멀쩡한 설정을 **빈 값으로 덮는다.** 그 자리에서 실패해야 한다."""
    env = _full_env()
    target = next(key for key, required in _declared() if required)
    if value is None:
        del env[target]
    else:
        env[target] = value

    result = _render(env)

    assert result.returncode != 0
    assert target in result.stderr


def test_optional_keys_are_omitted_when_absent():
    """적지 않은 선택 키는 줄을 만들지 않는다 — 빈 줄이 기존 값을 가리면 안 된다."""
    result = _render(_full_env())

    emitted = {line.split("=", 1)[0] for line in result.stdout.strip().splitlines()}
    for key, required in _declared():
        if not required:
            assert key not in emitted


def test_optional_keys_are_passed_through_when_present():
    env = _full_env()
    target = next(key for key, required in _declared() if not required)
    env[target] = "켜짐"

    result = _render(env)

    assert f"{target}=켜짐" in result.stdout


def test_bootstrap_credentials_never_leave_the_machine():
    """비밀값 저장소에 로그인하는 값 자체는 그 기계에 가지 않는다."""
    env = _full_env() | {"INFISICAL_CLIENT_SECRET": "비밀"}

    result = _render(env)

    assert "INFISICAL" not in result.stdout


# ---------------------------------------------------------------------------
# 받은 값이 **컨테이너에 도달하는가**
#
# 처음 지을 때는 `docker compose --env-file`로만 넘겼다. 그 옵션은 compose 파일의 `${}` 치환을
# 채울 뿐이고 **컨테이너 환경은 서비스의 `env_file`에서 온다** — 그래서 치환에 쓰이는 네 키만
# 전달되고 공급자 키(필수)는 앱에 도달하지 않았다. 켜도 아무 일이 없는 상태였고, 그 사실은
# 그 기계에서 검색을 해 보기 전까지 드러나지 않는다.
# ---------------------------------------------------------------------------
COMPOSE = Path(CRAWLING_ROOT) / "docker-compose.rag-gcp.yml"
RENDERED = ".env.rag-infisical"


def test_the_rendered_file_is_listed_for_every_app_service():
    """`env_file`에 없으면 그 서비스의 앱은 받은 값을 **보지 못한다.**"""
    lines = [
        line.strip()
        for line in COMPOSE.read_text(encoding="utf-8").splitlines()
        if line.strip().startswith("env_file:")
    ]

    assert lines, "compose에 env_file이 하나도 없다 — 이 시험이 공회전한다"
    for line in lines:
        assert RENDERED in line, f"{line}에 {RENDERED}이 없다"


def test_the_rendered_file_comes_last_so_it_wins():
    """손으로 만든 파일의 같은 키를 가려야 한다 — 뒤에 적은 파일이 우선한다."""
    for line in COMPOSE.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("env_file:"):
            files = stripped.split("[", 1)[1].rstrip("]").split(",")
            assert files[-1].strip() == RENDERED, f"{stripped}: 마지막이 아니다"


def test_the_deploy_creates_the_file_even_when_unused():
    """compose가 `env_file`에 적은 파일이 없으면 **아예 뜨지 않는다.**"""
    deploy = (Path(CRAWLING_ROOT) / "scripts/gcp_deploy_rag.sh").read_text(encoding="utf-8")

    assert "install -m 600 -o root -g root /dev/null" in deploy


# ---------------------------------------------------------------------------
# 필수 키가 **조용히 선택으로 내려가지 않게** 한다
#
# 선언에서 `KEY=`를 `# KEY=`로 바꾸면 렌더러는 그 키가 비어도 통과하고, 저장소 정합 검사의
# 범위도 함께 줄어든다 — 그 기계는 공급자 키 없이 배포되고 검색만 조용히 죽는다. 실제로
# `SEARCH_INDEX_GENERATION`을 선택으로 내려 봤더니 아무 시험도 깨지지 않았다.
# ---------------------------------------------------------------------------
REQUIRED_KEYS = frozenset(
    {
        "GOOGLE_AI_STUDIO_API_KEY",
        "RAG_POSTGRES_PASSWORD",
        "MONGODB_URI",
        "MONGODB_DB_NAME",
        "SEARCH_INDEX_GENERATION",
    }
)


def test_the_required_keys_are_exactly_these():
    """늘릴 때도 줄일 때도 이 목록을 **함께** 고치게 한다 — 조용한 변경을 막는다."""
    declared = {
        line.split("=", 1)[0]
        for line in DECLARATION.read_text(encoding="utf-8").splitlines()
        if line and not line.startswith("#") and "=" in line
    }

    assert declared == REQUIRED_KEYS


def test_every_app_service_says_it_runs_in_production():
    """`API_ENV`가 없는 서비스의 오류는 `local` 환경으로 들어가 운영 오류 목록에서 빠진다."""
    services = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]
    apps = {name: one for name, one in services.items() if "env_file" in one}

    assert apps, "앱 서비스가 하나도 없다 — 이 시험이 공회전한다"
    for name, one in apps.items():
        assert one["environment"].get("API_ENV") == "prod", f"{name}에 API_ENV가 없다"
