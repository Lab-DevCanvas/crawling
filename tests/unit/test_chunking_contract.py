"""청크 ID와 자르는 규칙을 **문자열로** 고정한다.

## 왜 골든인가

청크 ID는 임베딩 캐시의 키다(`rag_embedding_cache`). 접두사·구분자·자릿수 중 하나라도 달라지면
**이전에 만든 벡터를 아무도 찾지 못한다** — 그러면 다음 색인이 전량을 다시 임베딩한다. 수천
건이면 돈과 시간이 조용히 나간다.

그 사고는 시험으로 잡히지 않았다. 기존 시험은 청크 **개수**만 봤고(`test_ai_search.py`), 개수는
ID 모양이 바뀌어도 그대로다. 즉 "모든 시험이 통과하면서 전량 재임베딩"이 가능한 상태였다.

여기서는 ID를 **알고리즘으로 다시 계산하지 않고 문자열로 적는다.** 계산하면 구현이 바뀔 때
시험도 함께 바뀌어 아무것도 지키지 못한다. 값을 바꾸고 싶다면 이 파일을 고치게 되고, 그때
**새 세대로 다시 색인해야 한다는 사실**을 고치는 사람이 마주한다.
"""

import asyncio

import pytest

from src.core.services.chunking import CharChunker, SplitChunker
from src.core.services.search_indexing import prepare_chunks
from src.core.types.ai_search import Evidence, SearchCandidate

#: 골든의 입력. 근거 둘을 합쳐 1,651자가 되도록 고른다 — 보폭(1400)을 한 번 넘겨 **두 번째
#: 청크가 생기는** 가장 작은 모양이다. 한글을 쓰는 이유: ID는 UTF-8 바이트의 해시이므로,
#: 인코딩이 바뀌면 값이 달라진다는 사실도 함께 고정된다.
_DETAIL_ID = "65f0000000000000000000aa"
_FIELDS_QUOTE = "가" * 1500
_SOURCE_QUOTE = "나" * 150

#: 위 입력이 내놓아야 하는 청크 ID. **손으로 적은 값이다.**
_GOLDEN = (
    f"{_DETAIL_ID}:char-v1:1407d9cfdeb9ef12efaf5aba6132cf990c0bf516f2c60b5b42cad7317e728ece",
    f"{_DETAIL_ID}:char-v1:c02fc115b8efcb34548e7f2e4169e6991283d39bad00a75fffea8103832b5056",
)

#: 자르는 규칙. 크기 1600·보폭 1400이므로 겹침은 200이다.
_CHUNK_SIZE = 1600
_CHUNK_STRIDE = 1400


def _candidate() -> SearchCandidate:
    stamp = "2026-01-01T00:00:00+09:00"
    evidence = [
        Evidence(f"{_DETAIL_ID}:fields", _DETAIL_ID, None, _FIELDS_QUOTE, "v1", stamp),
        Evidence(
            f"{_DETAIL_ID}:source", _DETAIL_ID, None, _SOURCE_QUOTE, "v1", stamp, "source_text"
        ),
    ]
    return SearchCandidate(_DETAIL_ID, {"_id": _DETAIL_ID}, "v1", evidence)


def test_the_chunk_ids_are_exactly_these_strings():
    """ID가 바뀌면 캐시가 전부 미스가 된다 — 개수만 보는 시험은 그것을 잡지 못한다."""
    assert tuple(asyncio.run(prepare_chunks([_candidate()], CharChunker()))) == _GOLDEN


def test_the_chunk_text_keeps_its_size_and_overlap():
    """크기·보폭이 ID와 함께 계약이다. 하나만 바뀌어도 모든 ID가 달라진다."""
    chunks = list(asyncio.run(prepare_chunks([_candidate()], CharChunker())).values())
    joined = f"{_FIELDS_QUOTE}\n{_SOURCE_QUOTE}"

    assert [len(text) for _, text in chunks] == [_CHUNK_SIZE, len(joined) - _CHUNK_STRIDE]
    assert chunks[0][1] == joined[:_CHUNK_SIZE]
    assert chunks[1][1] == joined[_CHUNK_STRIDE:]
    # 겹침은 크기와 보폭의 차이로만 정해진다 — 따로 적는 상수가 아니다.
    assert chunks[1][1].startswith(joined[_CHUNK_STRIDE:_CHUNK_SIZE])


def test_the_same_text_keeps_one_chunk_id():
    """ID가 내용 해시라, 같은 글이 두 번 와도 벡터를 하나만 만든다(재사용의 근거)."""
    one = asyncio.run(prepare_chunks([_candidate()], CharChunker()))
    two = asyncio.run(prepare_chunks([_candidate(), _candidate()], CharChunker()))

    assert tuple(one) == tuple(two)


# ---------------------------------------------------------------------------
# 전략을 **고를 수 있게** 한 뒤에 생긴 보호장치들
# ---------------------------------------------------------------------------
def test_an_unknown_strategy_name_is_refused():
    """조용히 기본 전략으로 떨어지면 **선언이 말하는 것과 만든 벡터가 갈린다** — 그 세대는
    "무엇으로 만든 것인지 말할 수 없는 색인"이 되고, 비교는 "차이 없음"을 말한다."""
    from src.core.services.chunking import build_chunker

    assert build_chunker(CharChunker.name).name == CharChunker.name
    with pytest.raises(ValueError, match="모르는 청킹 전략"):
        build_chunker("아직-없는-전략")


def test_the_registry_name_matches_the_strategy_name():
    """등록표의 키와 전략이 말하는 자기 이름이 다르면, 선언으로 고른 것과 청크 ID가 갈린다."""
    from src.core.services.chunking import CHUNKERS

    for name, factory in CHUNKERS.items():
        assert factory().name == name


def test_the_declaration_must_say_what_cut_the_vectors(tmp_path):
    """선언에 전략이 없으면 모델·차원만 맞춰 보고 전략이 다른 벡터를 받아들인다."""
    from src.shared.config.variants import VariantDeclarationError, load_catalog

    body = tmp_path / "variants.toml"
    body.write_text(
        'default = "x"\n\n[variants.x]\ndescription = "t"\n\n[variants.x.stages]\n'
        + "\n".join(
            f'{stage} = "{impl}"'
            for stage, impl in {
                "query_interpreter": "google",
                "keyword_retriever": "activity",
                "embedding": "google",
                "vector_retriever": "search_index",
                "relevance": "grounded",
                "reranker": "none",
                "generator": "google",
            }.items()
        )
        + '\n\n[variants.x.index]\nmodel = "m"\ndimension = 8\n',
        encoding="utf-8",
    )

    with pytest.raises(VariantDeclarationError, match="`index.chunker`가 비어 있다"):
        load_catalog(body)


def test_the_chunk_id_carries_the_strategys_own_name():
    """ID의 전략 칸이 **그 전략의 이름**이어야 한다.

    지금 전략의 이름과 같은 값을 ID에 박아 두면 이 묶음의 다른 시험은 전부 통과한다(값이 같으니
    골든도 같다). 그러면 이름이 다른 전략을 처음 쓰는 날, 그 전략이 만든 청크가 `char-v1`이라는
    이름을 달고 저장되고 — 캐시 키가 겹쳐 **다른 방식으로 자른 벡터를 재사용한다.**
    """

    class Named:
        name = "fake-v9"

        async def cut(self, candidate):
            return ["조각"]

    chunks = asyncio.run(prepare_chunks([_candidate()], Named()))

    assert [key.split(":")[1] for key in chunks] == ["fake-v9"]


# ---------------------------------------------------------------------------
# 필드·단락 경계로 자르는 전략
# ---------------------------------------------------------------------------
def _field_candidate(fields: dict, source: str = "") -> SearchCandidate:
    import json

    stamp = "2026-01-01T00:00:00+09:00"
    evidence = [
        Evidence("x:fields", "x", None, json.dumps(fields, ensure_ascii=False), "v1", stamp),
    ]
    if source:
        evidence.append(Evidence("x:source", "x", None, source, "v1", stamp, "source_text"))
    return SearchCandidate("x", {"_id": "x"}, "v1", evidence)


def test_fields_are_cut_on_their_own_boundaries():
    """필드 하나가 둘로 갈리면 한 조각은 이름만, 다른 조각은 값만 담는다."""
    from src.core.services.chunking import FieldChunker

    chunks = asyncio.run(
        FieldChunker().cut(_field_candidate({"title": "청년 월세 지원", "organization": "서울시"}))
    )

    assert chunks == ["title: 청년 월세 지원\norganization: 서울시"]


def test_empty_fields_do_not_become_chunks():
    """ "이름: 없음"이 조각이 되면 **값이 없는 공고끼리** 벡터 공간에서 가까워진다."""
    from src.core.services.chunking import FieldChunker

    chunks = asyncio.run(
        FieldChunker().cut(
            _field_candidate({"title": "공모전", "benefits": [], "summary": None, "regions": ""})
        )
    )

    assert chunks == ["title: 공모전"]


def test_paragraphs_in_the_source_text_are_kept_whole():
    """단락 중간에서 끊지 않는다 — 경계가 의미 단위라 겹침으로 메울 끊김이 없다."""
    from src.core.services.chunking import FieldChunker

    source = "첫 단락입니다.\n\n" + "두 번째 단락입니다. " * 10
    chunks = asyncio.run(FieldChunker().cut(_field_candidate({"title": "공고"}, source)))

    assert "첫 단락입니다." in chunks[0]
    assert all("두 번째 단락입니다." in chunk for chunk in chunks[1:]) or len(chunks) == 1


def test_a_piece_bigger_than_the_budget_is_cut_by_length():
    """경계를 지키려고 예산을 무한정 늘리면 한 조각이 공고 전체가 된다."""
    from src.core.services.chunking import FieldChunker

    chunker = FieldChunker()
    chunks = asyncio.run(
        chunker.cut(_field_candidate({"title": "공고"}, "가" * (chunker.size * 2 + 5)))
    )

    assert max(len(chunk) for chunk in chunks) <= chunker.size
    assert len(chunks) >= 3


def test_the_two_strategies_never_share_a_chunk_id():
    """같은 공고라도 전략이 다르면 ID가 달라야 한다 — 캐시가 서로의 벡터를 재사용하면 안 된다."""
    from src.core.services.chunking import FieldChunker

    candidate = _field_candidate({"title": "공고"}, "본문")
    char = asyncio.run(prepare_chunks([candidate], CharChunker()))
    fields = asyncio.run(prepare_chunks([candidate], FieldChunker()))

    assert set(char) & set(fields) == set()


def test_the_context_strategy_puts_what_the_posting_is_in_front():
    """조각 하나만 읽으면 그것이 어느 공고의 조건인지 알 수 없다 — 그 맥락을 앞에 붙인다."""
    from src.core.services.chunking import ContextChunker

    candidate = _field_candidate({"지원대상": "만 19~34세"})
    candidate.document.update(
        {"title": "청년 월세 지원", "organization": {"name": "서울시"}, "category": "housing"}
    )

    chunks = asyncio.run(ContextChunker().cut(candidate))

    assert chunks == ["청년 월세 지원 · 서울시 · housing\n지원대상: 만 19~34세"]


def test_the_context_never_calls_a_provider():
    """모델이 맥락을 쓰면 **청크 ID가 매번 흔들려** 캐시가 통째로 미스가 된다.

    그래서 맥락을 원장에서 가져온다. 같은 공고가 늘 같은 ID를 얻는지, 그리고 사전 점검이
    공급자를 부르지 않아도 되는지가 여기서 고정된다.
    """
    from src.core.services.chunking import ContextChunker

    candidate = _field_candidate({"지원대상": "만 19~34세"})
    candidate.document.update({"title": "청년 월세 지원"})

    first = asyncio.run(prepare_chunks([candidate], ContextChunker()))
    second = asyncio.run(prepare_chunks([candidate], ContextChunker()))

    assert tuple(first) == tuple(second)


def test_a_posting_without_context_fields_still_gets_chunks():
    """맥락을 만들 값이 없으면 붙이지 않는다 — 빈 접두사가 모든 조각을 닮게 만들면 안 된다."""
    from src.core.services.chunking import ContextChunker

    chunks = asyncio.run(ContextChunker().cut(_field_candidate({"지원대상": "만 19~34세"})))

    assert chunks == ["지원대상: 만 19~34세"]


# ---------------------------------------------------------------------------
# 새 전략들의 청크 ID도 골든이다
#
# 처음에는 지금 운영 전략(char-v1)만 문자열로 고정했다. 그러면 다른 전략의 조각 예산을 바꿀 때
# **그 전략의 임베딩 캐시만 조용히 전량 미스**가 되고, 골든을 둔 이유가 그 위험인데도 아무
# 시험이 그것을 마주하게 하지 않는다. 그리고 맥락 전략은 안에서 다른 전략을 불러 조각을 만들므로
# 결합이 숨어 있었다 — 그 전략의 예산을 바꾸면 두 전략의 ID가 함께 흔들린다.
# ---------------------------------------------------------------------------
_RICH_FIELDS = {"title": "청년 월세 지원", "지원대상": "만 19~34세", "benefits": ["월 20만원"]}
_RICH_SOURCE = "첫 단락.\n\n둘째 단락."
_RICH_DOCUMENT = {
    "_id": _DETAIL_ID,
    "title": "청년 월세 지원",
    "organization": {"name": "서울시"},
    "category": "housing",
}

_FIELDS_GOLDEN = (
    f"{_DETAIL_ID}:fields-v1:0e6564350f9f7a9fea749cd1d91f5251f6a691feae18f7815d190ad06179d848",
)
_CONTEXT_GOLDEN = (
    f"{_DETAIL_ID}:context-v1:da7eac698e3a41dfdd49b50fc1be1c45061f4627f25905945ed306a73091d27e",
)


def _rich_candidate() -> SearchCandidate:
    import json

    stamp = "2026-01-01T00:00:00+09:00"
    evidence = [
        Evidence("x:fields", "x", None, json.dumps(_RICH_FIELDS, ensure_ascii=False), "v1", stamp),
        Evidence("x:source", "x", None, _RICH_SOURCE, "v1", stamp, "source_text"),
    ]
    return SearchCandidate(_DETAIL_ID, dict(_RICH_DOCUMENT), "v1", evidence)


def test_the_field_strategy_ids_are_exactly_these_strings():
    from src.core.services.chunking import FieldChunker

    assert tuple(asyncio.run(prepare_chunks([_rich_candidate()], FieldChunker()))) == _FIELDS_GOLDEN


def test_the_context_strategy_ids_are_exactly_these_strings():
    from src.core.services.chunking import ContextChunker

    got = tuple(asyncio.run(prepare_chunks([_rich_candidate()], ContextChunker())))

    assert got == _CONTEXT_GOLDEN


def test_the_context_strategy_takes_the_inner_strategy_as_an_argument():
    """안에서 직접 만들면 그 전략의 예산을 바꿀 때 이 전략의 ID까지 함께 흔들린다."""
    from src.core.services.chunking import ContextChunker

    class Fixed:
        name = "fixed"

        async def cut(self, candidate):
            return ["조각"]

    chunks = asyncio.run(ContextChunker(Fixed()).cut(_rich_candidate()))

    assert chunks == ["청년 월세 지원 · 서울시 · housing\n조각"]


# ---------------------------------------------------------------------------
# 등록된 전략마다 골든이 **있어야** 한다
#
# 골든을 둔 이유는 ID가 바뀌면 임베딩 캐시가 전량 미스가 되는 것인데, 그 골든은 전략마다 손으로
# 적는다. 그래서 새 전략을 등록해도 골든이 생기지 않고 **아무것도 실패하지 않았다** — 그 전략의
# ID는 아무도 지키지 않는 상태로 운영에 들어간다.
#
# 등록표를 훑어 "골든이 있는가"를 요구하면 그 빈틈이 닫힌다. 비용은 전략을 더할 때 골든을 적는
# 일이 강제되는 것이고, 그것이 의도다.
# ---------------------------------------------------------------------------
_GOLDENS_BY_STRATEGY = {
    "split-v1": (
        f"{_DETAIL_ID}:split-v1:594e677388a8bd5b2c118ac006c68e76e08aa33c749cedf0fc6f623a7bda935b",
        f"{_DETAIL_ID}:split-v1:2e50d6a497a7ad398bf3c30bef81374e398385b3b756980c9ac1348077074626",
    ),
    "char-v1": _GOLDEN,
    "fields-v1": _FIELDS_GOLDEN,
    "context-v1": _CONTEXT_GOLDEN,
}


def test_every_registered_strategy_has_a_golden():
    """골든 없는 전략은 ID가 흔들려도 조용하다 — 전량 재임베딩이 그렇게 일어난다."""
    from src.core.services.chunking import CHUNKERS

    assert set(_GOLDENS_BY_STRATEGY) == set(CHUNKERS), (
        "등록된 전략과 골든 목록이 어긋난다 — 새 전략을 등록했다면 그 전략의 청크 ID도 "
        "문자열로 고정할 것"
    )


def test_no_two_strategies_share_a_golden():
    """두 전략의 골든이 같으면 ID 공간이 겹친다 — 캐시가 서로의 벡터를 재사용한다."""
    flattened = [value for golden in _GOLDENS_BY_STRATEGY.values() for value in golden]

    assert len(flattened) == len(set(flattened))


def test_stable_countdown_preserves_original_and_real_changes():
    fields = {"period_end": "2026-12-31", "benefits": [], "regions": None}

    def run(status, data=fields, body="D-7 교육"):
        c = _field_candidate(data, f"status: 접수중 {status}\ndetail_text: {body}")
        c.document["source"] = "allcon"
        return asyncio.run(prepare_chunks([c], CharChunker()))

    before = run("D-10")
    after = run("D-9", fields | {"benefits": None, "regions": []})
    assert before.keys() == after.keys()
    original, text = next(iter(after.values()))
    assert "D-9" in original.evidence[1].original_quote and "D-9" not in text
    assert "D-7 교육" in text
    assert run("D-9", body="D-6 교육").keys() != before.keys()
    for key, value in (
        ("period_end", "2027-01-01"),
        ("regions", ["서울"]),
        ("benefits", ["장학금"]),
        ("eligibility_description", "대학생"),
    ):
        assert run("D-9", fields | {key: value}).keys() != before.keys()
    unknown = fields | {"period_end": None}
    assert run("D-10", unknown).keys() != run("D-9", unknown).keys()


def test_keep_exact_legacy_empty_array_hash_across_chunk_boundaries():
    import hashlib

    legacy = _field_candidate({"benefits": [], "regions": None}, "본문" * 1800)
    old = {
        f"x:char-v1:{hashlib.sha256(t.encode()).hexdigest()}"
        for t in asyncio.run(CharChunker().cut(legacy))
    }
    fresh = _field_candidate({"benefits": None, "regions": []}, "본문" * 1800)
    selected = asyncio.run(prepare_chunks([fresh], CharChunker(), old))
    assert selected.keys() == old
    assert all(c is fresh for c, _ in selected.values())


def test_split_golden():
    chunks = asyncio.run(prepare_chunks([_rich_candidate()], SplitChunker()))
    assert tuple(chunks) == _GOLDENS_BY_STRATEGY["split-v1"]


def test_split_reuses_long_body_when_conditions_change():
    def chunks(age, day, body="장학금"):
        c = _field_candidate(
            {"period_end": "2027-02-01", "eligibility_description": f"{age}세 이상"},
            f"status: 접수중 D-{day}\ntarget_min_age: {age}\ndetail_text: {body}" + "공고" * 1700,
        )
        c.document["source"] = "allcon"
        return asyncio.run(prepare_chunks([c], SplitChunker()))

    before = chunks(19, 10)
    assert len(before) == 4
    assert before.keys() == chunks(19, 9).keys()
    assert len(before.keys() & chunks(21, 9).keys()) == 3
    assert next(iter(before)) == next(iter(chunks(19, 9, "지원금")))
    assert all(len(text) <= 1600 for _, text in before.values())


def test_split_does_not_embed_empty_conditions():
    for value in ([], None):
        candidate = _field_candidate({"benefits": value}, "detail_text: 대학생")
        assert asyncio.run(SplitChunker().cut(candidate)) == ["detail_text: 대학생"]
