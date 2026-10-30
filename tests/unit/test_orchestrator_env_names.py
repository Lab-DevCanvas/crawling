"""
오케스트레이터 환경값 이름을 **코드에서** 뽑는 도구를 고정한다.

왜 필요한가: 그 이름 목록이 배포가 기계로 보내는 값의 집합을 정한다. 목록이 모자라면 비밀값
저장소에 값을 넣어도 **기계에 도달하지 않고**, 기능만 조용히 꺼진 채 배포가 성공한다. 그래서
"손으로 적은 목록을 쓰지 않는다"는 성질 자체를 고정한다.
"""

from __future__ import annotations

from pathlib import Path

from scripts.orchestrator_env_names import CONFIG, declared_names

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_names_come_from_the_config_module():
    """실제 설정 모듈에서 이름이 나오고, 알림 주소가 그 안에 있다."""
    names = declared_names(CONFIG.read_text(encoding="utf-8"))

    assert "FAILURE_WEBHOOK_URL" in names, names
    # 손잡이가 수십 개다 — 한둘만 잡히면 추출이 깨진 것이다.
    assert len(names) > 20, names


def test_names_are_sorted_and_unique():
    """정렬·중복 제거를 보장한다 — 그러지 않으면 렌더 결과가 호출마다 달라져 비교할 수 없다."""
    names = declared_names(CONFIG.read_text(encoding="utf-8"))

    assert names == sorted(set(names))


def test_only_the_reader_call_counts():
    """환경을 읽는 통로가 아닌 호출의 문자열은 이름으로 세지 않는다."""
    source = (
        "def _env(name, default):\n"
        "    return default\n"
        "\n"
        "\n"
        "def other(name):\n"
        "    return name\n"
        "\n"
        "\n"
        "A = _env('REAL_NAME', 'x')\n"
        "B = other('NOT_A_NAME')\n"
        "C = _env(VARIABLE, 'x')\n"
    )

    assert declared_names(source) == ["REAL_NAME"]


def test_a_renamed_reader_is_not_silently_ignored():
    """통로의 이름이 바뀌면 이름이 **하나도** 안 잡힌다 — 그 상태를 비어 있음으로 드러낸다.

    조용히 빈 목록을 돌려주면 배포가 아무 값도 보내지 않고 성공한다. 그래서 진입점은 빈 목록을
    실패로 다룬다(그 판정은 `scripts/orchestrator_env_names.py`의 `main()`이 갖는다).
    """
    renamed = "A = read_environment('SOME_NAME', 'x')\n"

    assert declared_names(renamed) == []
