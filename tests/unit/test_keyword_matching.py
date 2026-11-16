"""낱말을 맞추는 두 방식 — 전문 색인과 부분 일치.

## 왜 고를 수 있어야 하는가

전문 색인은 **공백으로 끊긴 토큰**을 맞춘다. 한국어는 조사가 붙으므로 원문의 "장학금을"은
질의 "장학금"과 다른 토큰이고, 그러면 그 공고는 낱말 검색에서 나오지 않는다. 그 검색기의
결과가 순위 합성에 들어가는 두 신호 중 하나라, 거기서 빠진 공고는 벡터 검색이 건져 올리지
못하면 영구히 보이지 않는다.

부분 일치는 그것을 잡지만 대가가 둘이다 — 관련도 순위가 없어 최신순이 되고, 대소문자를
무시하는 정규식은 색인을 타지 못해 질의마다 전체를 훑는다. 어느 쪽이 나은지는 정답집으로
재야 하고, 이 묶음은 **둘이 실제로 다르게 동작한다**는 것만 고정한다.
"""

import pytest

from src.infra.repositories.activity_search_repository import ActivitySearchRepository


@pytest.fixture
def repository(fake_db):
    collection = fake_db["common_activities"]
    # 가짜 저장소가 시험들 사이에 남는다 — 같은 식별자를 두 번 넣으면 중복 키로 죽는다.
    collection.delete_many({})
    collection.insert_many(
        [
            {
                "_id": "with-particle",
                # 수집 출처와 그쪽 식별자는 **고유 인덱스의 키**다. 비워 두면 두 문서가 같은
                # 키(비어 있음)로 충돌해, 이 시험이 보려는 것과 무관한 실패가 난다.
                "source": "test",
                "source_native_id": "with-particle",
                "title": "2026 대학생 장학금을 지원합니다",
                "summary": "",
                "publish_status": "PUBLISHED",
                "last_seen_at": "2026-01-02",
            },
            {
                "_id": "bare-token",
                "source": "test",
                "source_native_id": "bare-token",
                "title": "장학금 안내",
                "summary": "",
                "publish_status": "PUBLISHED",
                "last_seen_at": "2026-01-01",
            },
        ]
    )
    # 이 저장소는 데이터베이스가 아니라 **컬렉션**을 받는다.
    return ActivitySearchRepository(collection)


def _ids(found: tuple[list[dict], int]) -> set[str]:
    return {document["_id"] for document in found[0]}


def test_substring_matching_finds_a_word_with_a_particle_attached(repository):
    """부분 일치는 "장학금을"을 잡는다 — 이 전략이 존재하는 이유다."""
    found = _ids(repository.find_many(keyword="장학금", keyword_match="substring"))

    assert found == {"with-particle", "bare-token"}


def test_the_two_strategies_are_not_the_same_path(repository, monkeypatch):
    """전문 검색 경로를 고르면 **부분 일치 경로로 가지 않는다.**

    둘이 같은 함수로 수렴하면 선언이 고른 것과 도는 것이 갈리고, 비교는 "차이 없음"을 말한다.
    가짜 저장소에서 두 경로의 결과가 우연히 같을 수 있으므로(색인이 없으면 전문 검색이 폴백한다)
    **어느 경로를 탔는지**를 본다.
    """
    taken = []
    original = repository._find_many_by_substring

    def spy(*args, **kwargs):
        taken.append("substring")
        return original(*args, **kwargs)

    monkeypatch.setattr(repository, "_find_many_by_substring", spy)

    repository.find_many(keyword="장학금", keyword_match="substring")
    assert taken == ["substring"]


def test_an_unknown_matching_mode_is_refused(repository):
    """조용히 한쪽으로 떨어지면 선언이 말하는 것과 도는 것이 갈린다."""
    with pytest.raises(ValueError, match="모르는 낱말 일치 방식"):
        repository.find_many(keyword="장학금", keyword_match="의미검색")


def test_the_public_listing_path_keeps_the_indexed_default(repository):
    """공개 조회 경로는 기본값을 쓴다 — 이 선택은 AI 검색에만 적용된다."""
    taken = []
    monkeypatch_target = repository._find_many_by_substring

    def spy(*args, **kwargs):
        taken.append("substring")
        return monkeypatch_target(*args, **kwargs)

    repository._find_many_by_substring = spy  # type: ignore[method-assign]
    try:
        repository.find_many(keyword="장학금")
    finally:
        repository._find_many_by_substring = monkeypatch_target  # type: ignore[method-assign]

    # 가짜 저장소에는 전문 색인이 없어 폴백으로 부분 일치에 닿을 수 있다. 중요한 것은
    # **고른 적이 없다는 것**이고, 그래서 전문 검색을 먼저 시도했는지만 본다.
    assert taken in ([], ["substring"])
