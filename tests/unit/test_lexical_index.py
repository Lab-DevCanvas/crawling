"""두 글자 조각 색인 — 조사·합성어를 넘어 맞는지, 드문 말과 제목을 크게 세는지."""

from src.core.services.lexical_index import LexicalIndex, pieces


def _order(index: LexicalIndex, query: str) -> list[int]:
    scores = index.scores(query)
    return sorted(scores, key=lambda n: -scores[n])


def test_korean_is_cut_in_pairs_and_latin_is_kept_whole():
    assert pieces("월세지원 AI2") == ["월세", "세지", "지원", "ai2"]
    assert pieces("앱 C++") == ["앱", "c++"]


def test_compound_and_particle_forms_match_the_plain_word():
    index = LexicalIndex([[("청년월세지원사업", 1)], [("해커톤을 엽니다", 1)], [("사진 공모", 1)]])
    assert _order(index, "월세") == [0]
    assert _order(index, "해커톤") == [1]


def test_latin_words_do_not_match_inside_other_words():
    index = LexicalIndex([[("item competition", 1)], [("IT 신입", 1)]])
    assert _order(index, "it") == [1]


def test_rare_piece_and_weighted_title_rank_first():
    index = LexicalIndex(
        [
            [("청년 지원", 4), ("월세 안내", 1)],
            [("청년 월세", 4), ("지원 안내", 1)],
            [("청년 지원", 4), ("교육 안내", 1)],
        ]
    )
    assert _order(index, "청년 월세")[:2] == [1, 0]


def test_empty_index_and_unknown_query_answer_nothing():
    assert LexicalIndex([]).scores("월세") == {}
    assert len(LexicalIndex([[]])) == 1
    assert LexicalIndex([[("월세", 1)]]).scores("바다") == {}
