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
    assert tuple(prepare_chunks([_candidate()])) == _GOLDEN


def test_the_chunk_text_keeps_its_size_and_overlap():
    """크기·보폭이 ID와 함께 계약이다. 하나만 바뀌어도 모든 ID가 달라진다."""
    chunks = list(prepare_chunks([_candidate()]).values())
    joined = f"{_FIELDS_QUOTE}\n{_SOURCE_QUOTE}"

    assert [len(text) for _, text in chunks] == [_CHUNK_SIZE, len(joined) - _CHUNK_STRIDE]
    assert chunks[0][1] == joined[:_CHUNK_SIZE]
    assert chunks[1][1] == joined[_CHUNK_STRIDE:]
    # 겹침은 크기와 보폭의 차이로만 정해진다 — 따로 적는 상수가 아니다.
    assert chunks[1][1].startswith(joined[_CHUNK_STRIDE:_CHUNK_SIZE])


def test_the_same_text_keeps_one_chunk_id():
    """ID가 내용 해시라, 같은 글이 두 번 와도 벡터를 하나만 만든다(재사용의 근거)."""
    one = prepare_chunks([_candidate()])
    two = prepare_chunks([_candidate(), _candidate()])

    assert tuple(one) == tuple(two)
