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

from src.shared.config import CRAWLING_ROOT, Settings

DECLARATION = Path(CRAWLING_ROOT) / "deploy" / "rag-gcp" / "env.keys"
RENDERER = Path(CRAWLING_ROOT) / "scripts" / "render_rag_env.sh"
COMPOSE = Path(CRAWLING_ROOT) / "docker-compose.rag-gcp.yml"

_KEY_RE = re.compile(r"^(#?)\s*([A-Z][A-Z0-9_]*)=")

#: 앱의 설정 필드가 아닌데 선언해도 되는 키 — **Compose 파일이 직접 읽는 값**. 사유를 함께
#: 적는다: 이유 없는 예외는 영구히 남아 그 자리를 다시 검사 밖으로 만든다.
COMPOSE_ONLY = {
    # PostgreSQL 컨테이너의 비밀번호이자 앱에 넘기는 접속 문자열의 일부. 앱은 완성된 DSN을
    # 받으므로 이 값 자체는 `Settings` 필드가 아니다.
    "RAG_POSTGRES_PASSWORD",
}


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
        used_by_compose = key in COMPOSE_ONLY and f"${{{key}" in compose_text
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
