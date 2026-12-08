"""n8n을 세우는 스크립트가 **정책 값을 들고 있는지** 본다.

이 저장소에서 n8n에 대한 시험은 이 파일이 처음이다. 그 전까지 `scripts/setup_n8n.sh`는 무엇을
고쳐도 아무것도 빨개지지 않는 자리였고, 그 스크립트가 심는 값들은 **한 번 설치한 뒤에는 사람이
다시 보지 않는** 종류다.

지금 n8n에는 워크플로가 하나도 없다. 그래서 이 값들이 비어 있어도 피해가 0이고, 그래서 가장
위험하다 — 사람이 첫 워크플로를 엮는 순간 매달린 실행이 끝나지 않고, 실패해도 아무에게도 가지
않는다. 값을 **워크플로가 생기기 전에** 심고, 그것을 이 시험이 지킨다.

본문 글자를 보는 이유: 이 스크립트가 하는 일은 `docker run` 한 줄을 조립하는 것뿐이라, 그
글자가 곧 동작이다. 실행해서 확인하려면 `docker` 대역이 필요한데, 그 대역이 지키는 것도 결국
같은 글자다.
"""

from __future__ import annotations

import pathlib
import re

CRAWLING_ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = CRAWLING_ROOT / "scripts" / "setup_n8n.sh"
RETENTION_DOCUMENT = CRAWLING_ROOT / "docs" / "error-handling-and-logging.md"

#: 보관 기간. 이 저장소의 "실행 로그 1개월" 정책과 **같은 숫자**여야 한다.
RETENTION_DAYS = 30


def _script() -> str:
    return SCRIPT.read_text(encoding="utf-8")


def test_the_container_comes_back_by_itself():
    """죽거나 재부팅되면 사람 손 없이 돌아와야 한다. `always`가 아닌 이유는 스크립트가 적는다."""
    assert "--restart unless-stopped" in _script()


def test_memory_is_capped():
    """같은 기계에 Airflow가 산다 — 상한이 없으면 워크플로 하나가 수집을 깨우는 쪽까지 멈춘다."""
    assert "--memory 1g" in _script()


def test_an_execution_cannot_run_forever():
    """n8n의 기본 실행 상한은 무제한이다 — 매달린 실행이 메모리 상한을 향해 간다."""
    assert "-e EXECUTIONS_TIMEOUT=1800" in _script()
    assert "-e EXECUTIONS_TIMEOUT_MAX=3600" in _script()


def test_execution_records_are_pruned_on_the_repository_policy():
    """기록이 무한히 쌓이면 SQLite가 커지고, 디스크 압박은 **배포 빌드 실패**로 나타난다."""
    script = _script()
    assert "-e EXECUTIONS_DATA_PRUNE=true" in script
    age = re.search(r"EXECUTIONS_DATA_MAX_AGE=(\d+)", script)
    assert age is not None, "보관 기간이 선언되지 않았다"
    assert int(age.group(1)) == RETENTION_DAYS * 24, (
        "n8n 실행 기록의 보관 기간이 저장소의 실행 로그 정책과 다른 숫자다 — "
        "다른 숫자를 쓰면 정책이 둘이 된다"
    )


def test_the_retention_table_knows_about_n8n():
    """표에 줄이 없으면, 다음 사람이 보관 정책을 세는 자리에서 n8n이 빠진다."""
    assert "n8n" in RETENTION_DOCUMENT.read_text(encoding="utf-8")
