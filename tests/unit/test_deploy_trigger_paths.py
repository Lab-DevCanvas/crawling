"""
서버가 **도는 동안 읽는** 파일이 배포 판정에 들어 있는지 본다 — 셸 없이.

## 왜 별도 파일인가

`tests/unit/test_should_deploy.py`는 셸 스크립트를 **실제로 돌려** 판정 논리를 검증하므로, 셸을
돌릴 수 없는 환경에서는 모듈 단위로 건너뛰어진다. 그런데 아래 확인은 스크립트의 **글자만** 보므로
어디서나 돌 수 있다 — 거기 두면 그 건너뛰기에 함께 휩쓸려, 평소에 아무것도 막지 않는다.

## 무엇을 막는가

판정 경로에서 빠진 파일은 **그 파일만 바꾼 커밋이 배포되지 않는다.** 서버는 옛 내용으로 계속
돌고 저장소는 다른 말을 한다 — 변형 선언을 도입한 작업이 없애려 한 바로 그 상태가 배포 계층에서
되살아난다. 실제로 `pipelines/`가 빠져 있었고, 그 안의 선언은 API가 요청마다 읽는다.
"""

from __future__ import annotations

from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = CRAWLING_ROOT / "scripts" / "should_deploy.sh"

#: 서버가 도는 동안 읽는, 코드가 아닌 파일들의 경로 앞자리.
RUNTIME_PATHS = ("pipelines/",)


def test_the_script_is_readable():
    """스크립트를 못 읽으면 아래 확인들이 조용히 아무것도 보지 않는다."""
    assert SCRIPT.is_file()
    assert "grep -Eq" in SCRIPT.read_text(encoding="utf-8")


def test_every_runtime_path_triggers_a_deploy():
    source = SCRIPT.read_text(encoding="utf-8")

    for prefix in RUNTIME_PATHS:
        assert f"|{prefix}|" in source, (
            f"배포 판정 경로에 `{prefix}`가 없다 — 그 파일만 바꾼 커밋이 배포되지 않는다"
        )


def test_the_declaration_the_api_reads_lives_under_a_runtime_path():
    """목록이 실제 파일 위치와 어긋나면 위 확인이 **아무것도 보지 않는다.**"""
    from src.shared.config.variants import DEFAULT_VARIANTS_PATH

    relative = DEFAULT_VARIANTS_PATH.relative_to(CRAWLING_ROOT).as_posix()

    assert any(relative.startswith(prefix) for prefix in RUNTIME_PATHS), (
        f"선언 파일({relative})이 어느 런타임 경로에도 속하지 않는다"
    )


def test_the_declaration_ships_in_the_image():
    """이미지에 들어가지 않으면 배포돼도 **그 파일이 서버에 없다.**

    서버는 기동은 하고 검색만 설정 오류로 거절하므로, 그 상태는 배포 성공으로 보인다.
    """
    ignored = (CRAWLING_ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    patterns = {line.strip() for line in ignored if line.strip() and not line.startswith("#")}

    assert "pipelines/" not in patterns
    assert "pipelines" not in patterns
