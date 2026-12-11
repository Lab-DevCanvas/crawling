"""README의 지도가 **실제로 들어 있는 것 전부**를 가리키는가.

## 왜 이 확인이 필요한가

바깥에서 저장소를 읽은 에이전트가 **마케팅 자동화(n8n)와 RAG를 전혀 알아보지 못했다**
(2026-12-10에 실제로 보고된 일). 원인은 코드가 아니라 입구였다: README의 역할 문장이 이
저장소를 "수집·저장·조회 API"라고 적고 있었고, `n8n`은 183번째 줄에 한 번, `RAG`는 한 번도
나오지 않았다. 처음 읽는 사람은 그 문장에서 멈춘다.

없는 것을 적는 것보다, **있는 것을 적지 않는 것**이 찾기 어렵다 — 아무것도 실패하지 않고
문서는 사실만 말하고 있는데, 읽은 사람이 저장소의 절반을 보지 못한다. 그래서 "덩어리를
더했는데 지도에 적지 않았다"를 기계가 잡는다.
"""

from __future__ import annotations

from pathlib import Path

import pytest

CRAWLING_ROOT = Path(__file__).resolve().parents[2]
README = CRAWLING_ROOT / "README.md"
AGENTS = CRAWLING_ROOT / "AGENTS.md"

#: 지도가 반드시 이름을 부르고 길을 알려 줘야 하는 것 — 왜 그래야 하는지와 함께.
#:
#: 고르는 기준: **그 폴더를 지워도 수집·조회가 도는** 독립 덩어리. 부분 시스템이 늘면 여기에
#: 더하고, 그러면 이 시험이 지도에 적을 때까지 빨간불로 남는다.
MUST_APPEAR: tuple[tuple[str, str], ...] = (
    ("n8n", "마케팅 발행 회차와 재시도를 n8n이 맡는다 — 바깥에서 이것을 못 본 일이 있었다"),
    ("RAG", "검색은 조합을 갈아끼우는 설계이고, 저장소에서 가장 큰 문서 묶음을 갖는다"),
    ("Airflow", "수집이 스스로 도는 이유 전부가 여기 있다"),
    ("작업대", "ASGI 앱이 **둘**이라는 사실을 모르면 라우터를 잘못 건다"),
    ("마케팅", "글을 바깥 플랫폼에 올린다 — 저장소 안에서 끝나지 않는 유일한 흐름이다"),
    ("pre-commit", "관문이 CI와 로컬 양쪽에 걸려 있다는 것을 모르면 로컬만 고친다"),
)

#: 지도가 가리켜야 하는 폴더 — 있는데 지도에 없으면, 그 덩어리는 읽는 사람에게 없는 것이다.
MUST_POINT_AT: tuple[str, ...] = (
    "src/collectors/",
    "src/api/",
    "dags/",
    "scripts/orchestration/",
    "scripts/marketing/",
    "deploy/n8n/",
    "pipelines/",
)


@pytest.fixture(scope="module")
def readme() -> str:
    return README.read_text(encoding="utf-8")


@pytest.mark.parametrize(("word", "why"), MUST_APPEAR, ids=[w for w, _ in MUST_APPEAR])
def test_the_map_names_it(readme, word, why):
    """지도가 그 이름을 부르는가."""
    assert word in readme, f"README가 `{word}`를 한 번도 말하지 않는다 — {why}"


@pytest.mark.parametrize("folder", MUST_POINT_AT)
def test_the_map_points_at_it(readme, folder):
    """지도가 그 폴더로 가는 길을 알려 주는가."""
    assert folder in readme, f"README가 `{folder}`를 가리키지 않는다 — 읽는 사람에게 없는 폴더다"


def test_every_named_folder_exists():
    """지도가 없는 폴더를 가리키지 않는가 — 그 쪽은 읽는 사람을 막다른 길로 보낸다."""
    missing = [folder for folder in MUST_POINT_AT if not (CRAWLING_ROOT / folder).is_dir()]

    assert not missing, f"{missing}가 실재하지 않는다 — 지도를 고치거나 이 목록을 고칠 것"


def test_the_agent_entry_point_leads_to_the_map():
    """에이전트가 가장 먼저 읽는 문서가 지도로 보내는가.

    AGENTS.md는 데이터 흐름(수집→저장→정제→조회)만 설명한다. 그것이 저장소의 절반이라는 사실을
    그 자리에서 말하지 않으면, 읽은 에이전트는 나머지 절반을 모른 채로 고친다.
    """
    agents = AGENTS.read_text(encoding="utf-8")

    assert "README.md#" in agents, "AGENTS.md가 지도로 가는 링크를 들고 있지 않다"
    assert "여덟" in agents, "덩어리가 몇 개인지 말하지 않으면 빠진 것을 알아챌 수 없다"
