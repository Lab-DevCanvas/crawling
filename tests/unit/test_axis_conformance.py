"""축에 등록된 **모든 구현**이 같은 계약을 지키는지 본다.

## 왜 이 모양인가

축을 하나 더할 때 사람이 기억해야 하는 것이 많으면 빠뜨린다. 이 묶음은 **등록표를 훑어** 시험을
만들므로, 구현을 등록하는 순간 그 구현에 대한 계약 시험이 **저절로 생긴다**. 등록하지 않으면
조립이 거절하고(`_reject_unusable`), 등록했는데 계약을 어기면 여기서 깨진다.

그래서 이 파일에는 구현 이름이 **하나도 적혀 있지 않다.** 이름을 적으면 새 구현이 이 묶음
밖에서 태어날 수 있고, 그것이 바로 "등록은 했는데 아무 검사도 받지 않는 자리"다.

## 등록표가 비면 실패한다

훑을 것이 없으면 이 묶음은 **0건을 통과**시키며 초록이 된다 — 가장 나쁜 모양이다(검사가 사라진
것과 통과가 구별되지 않는다). 그래서 등록표가 비어 있는지 먼저 본다.
"""

import asyncio
import inspect

import pytest

from src.api import deps
from src.core.services.chunking import CHUNKERS
from src.core.types.ai_search import Evidence, SearchCandidate
from src.shared.config.variants import NONE_IMPLEMENTATION, STAGE_NAMES


# ---------------------------------------------------------------------------
# 축 1 — 자르는 전략(색인 배치가 쓴다)
# ---------------------------------------------------------------------------
def test_the_chunker_registry_is_not_empty():
    assert CHUNKERS, "등록표가 비면 아래 시험들이 0건을 통과시키며 초록이 된다"


@pytest.fixture
def candidate() -> SearchCandidate:
    stamp = "2026-01-01T00:00:00+09:00"
    fields = '{"title": "청년 월세 지원", "지원대상": "만 19~34세"}'
    return SearchCandidate(
        "65f0000000000000000000aa",
        {"_id": "65f0000000000000000000aa", "title": "청년 월세 지원"},
        "v1",
        [
            Evidence("x:fields", "x", None, fields, "v1", stamp),
            Evidence("x:source", "x", None, "첫 단락.\n\n둘째 단락.", "v1", stamp, "source_text"),
        ],
    )


@pytest.mark.parametrize("name", sorted(CHUNKERS))
def test_every_chunker_names_itself_as_registered(name):
    """등록표의 키와 전략이 말하는 자기 이름이 다르면, 선언으로 고른 것과 청크 ID가 갈린다."""
    assert CHUNKERS[name]().name == name


@pytest.mark.parametrize("name", sorted(CHUNKERS))
def test_every_chunker_cuts_a_normal_posting(name, candidate):
    """조각을 하나도 못 만드는 전략은 그 세대를 **빈 색인**으로 만든다."""
    chunks = asyncio.run(CHUNKERS[name]().cut(candidate))

    assert chunks, f"{name}이 조각을 만들지 않았다"
    assert all(chunk.strip() for chunk in chunks), f"{name}이 빈 조각을 만들었다"


@pytest.mark.parametrize("name", sorted(CHUNKERS))
def test_every_chunker_is_deterministic(name, candidate):
    """청크 ID가 내용 해시다 — 같은 공고에서 매번 다른 글이 나오면 캐시가 전부 미스가 된다."""
    chunker = CHUNKERS[name]()

    assert asyncio.run(chunker.cut(candidate)) == asyncio.run(chunker.cut(candidate))


@pytest.mark.parametrize("name", sorted(CHUNKERS))
def test_every_chunker_survives_a_posting_without_evidence(name):
    """근거가 없는 공고는 원장에 실제로 있다 — 거기서 터지면 색인 회차 전체가 멈춘다."""
    empty = SearchCandidate("a", {"_id": "a"}, "v1", [])

    assert asyncio.run(CHUNKERS[name]().cut(empty)) == []


@pytest.mark.parametrize("name", sorted(CHUNKERS))
def test_every_chunker_is_async(name):
    """맥락을 붙이는 전략은 공급자를 부를 수 있다 — 계약이 비동기여야 나중에 바꾸지 않는다."""
    assert inspect.iscoroutinefunction(CHUNKERS[name]().cut)


# ---------------------------------------------------------------------------
# 축 2~5 — 요청 경로의 단계들(조립표가 소유한다)
# ---------------------------------------------------------------------------
def test_the_stage_factory_table_is_not_empty():
    assert deps._STAGE_FACTORIES, "조립표가 비면 아래 시험들이 0건을 통과시킨다"


def _stage_implementations() -> list[tuple[str, str]]:
    """단계마다 등록된 구현 이름 — **등록표에서 읽는다.** 여기 이름을 적지 않는다."""
    return [
        (stage, name)
        for stage, factories in sorted(deps._STAGE_FACTORIES.items())
        for name in sorted(factories)
    ]


@pytest.mark.parametrize(("stage", "name"), _stage_implementations())
def test_every_registered_implementation_has_a_declared_stage(stage, name):
    """선언이 모르는 단계에 구현을 등록하면 그 단계는 **아무 검사도 받지 않는다.**"""
    assert stage in STAGE_NAMES
    assert name != NONE_IMPLEMENTATION, "`none`은 '쓰지 않는다'는 뜻이고 구현 이름이 아니다"


@pytest.mark.parametrize(("stage", "name"), _stage_implementations())
def test_every_registered_implementation_is_a_callable_factory(stage, name):
    """표의 값은 **만드는 함수**다 — 목록이면 이름을 바꿔도 같은 구현이 돌고 비교가 거짓이 된다."""
    assert callable(deps._STAGE_FACTORIES[stage][name])


def test_every_declared_stage_has_at_least_one_implementation():
    """구현이 없는 단계는 선언에 적을 수 있는 값이 `none`뿐이다 — 끌 수 없는 단계면 조립이 막힌다."""
    for stage in sorted(STAGE_NAMES):
        assert deps._STAGE_FACTORIES.get(stage), f"단계 '{stage}'에 등록된 구현이 없다"


# ---------------------------------------------------------------------------
# 만들어진 단계가 **버려지지 않는지**
#
# 조립표는 단계를 만들기만 한다. 만든 것을 서비스에 넘기는 일은 `deps.py`의 생성자 호출이
# 손으로 하는데, 거기서 빠뜨리면 그 단계는 **만들어진 뒤 버려진다** — 조립도 기동 검증도
# 조합 구별 시험도 전부 통과하고 지문도 바뀌므로, 평가가 두 조합을 "차이 없음"으로 판정한다.
# 이 저장소가 가장 경계한다고 적어 둔 실패의 정확한 모양이다.
# ---------------------------------------------------------------------------
#: 단계 이름 → 그 단계가 실려야 하는 서비스의 속성 이름.
#:
#: 손으로 적는다. 자동으로 만들면(이름 규칙으로 추측하면) 넘기지 않은 단계도 "속성이 없으니
#: 넘기지 않은 것이 맞다"로 통과한다 — 검사가 자기 전제를 증명하는 모양이 된다. 단계를 하나
#: 더하면 이 표를 고치게 되고, 그 자리에서 "그래서 서비스에 어떻게 실리는가"를 마주한다.
STAGE_ATTRIBUTES = {
    "query_interpreter": "interpreter",
    "keyword_retriever": "keyword",
    "embedding": "embedding",
    "vector_retriever": "vector",
    "relevance": "relevance",
    "reranker": "reranker",
    "generator": "generator",
}


def test_the_attribute_map_covers_every_declared_stage():
    """단계를 더하고 이 표를 잊으면 아래 시험이 그 단계를 보지 않는다."""
    assert set(STAGE_ATTRIBUTES) == set(STAGE_NAMES)


def test_every_built_stage_reaches_the_service(fake_db, monkeypatch):
    """선언이 쓴다고 적은 단계가 **서비스에 실려 있는지** 본다.

    조립이 만든 것을 생성자 호출이 넘기지 않으면 그 단계는 조용히 사라진다 — 그리고 그 조합은
    다른 조합과 같은 결과를 내면서도 "다른 조합"으로 보인다.
    """
    from src.shared.config import get_settings
    from src.shared.config.variants import load_catalog

    monkeypatch.setenv("AI_SEARCH_ENABLED", "true")
    monkeypatch.setenv("AI_VECTOR_ENABLED", "true")
    monkeypatch.setenv("AI_RERANK_ENABLED", "true")
    monkeypatch.setenv("AI_POSTGRES_DSN", "postgresql://x/y")
    monkeypatch.setenv("DECISION_ENABLED", "true")
    monkeypatch.setenv("DECISION_API_KEY", "test-key")
    monkeypatch.setenv("DECISION_BASE_URL", "https://example.invalid/v1")

    catalog = load_catalog()
    try:
        for name, variant in catalog.variants.items():
            monkeypatch.setenv("SEARCH_VARIANT", name)
            get_settings.cache_clear()
            service = deps.get_ai_search_service(fake_db, None)
            for stage, attribute in STAGE_ATTRIBUTES.items():
                if variant.uses(stage):
                    assert getattr(service, attribute) is not None, (
                        f"{name}: 선언은 {stage}를 쓴다는데 서비스에 실려 있지 않다 "
                        f"— 만들어진 뒤 버려졌다"
                    )
    finally:
        get_settings.cache_clear()
