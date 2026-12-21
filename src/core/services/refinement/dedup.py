"""
교차 출처 중복 제거 — 서로 다른 소스에 같은 활동이 올라온 경우를 찾아낸다.

병합은 유사도 임계값 이상이면 사람 확인 없이 자동으로 일어나되, 흡수된 문서에 `merged_into`
포인터를 남겨 관리자가 언제든 분리(원복)할 수 있게 한다. 실제 병합/원복 로직은
`ActivityRepository.merge_documents()`/`unmerge_document()`에 있다 — 이 모듈은 "어떤 쌍이 같은
활동일 가능성이 높은가"만 판단한다.

**유사도 계산에 AI를 쓰지 않는 이유**: 서로 다른 소스 쌍을 전수 비교하면 문서 수의 제곱에
비례하는 조합이 생긴다(현재 규모에서도 수십만 쌍). 문서당 1~2회로 끝나는 구조화 추출/카테고리
분류/자격 구조화와 달리 이 비교는 AI 호출로 감당할 수 있는 규모가 아니다 — 그래서 결정론적
텍스트 유사도(표준 라이브러리 `difflib`)로 후보를 찾는다. "같은 공고가 여러 사이트에 그대로
올라온" 가장 흔한 케이스(제목이 사실상 동일)는 이것만으로 충분히 잡힌다.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Sequence
from dataclasses import dataclass

from src.core.services.refinement.value_normalization import normalize_regions
from src.core.services.search_duplicates import normalized_duplicate_title, normalized_organization
from src.core.types.persistence.common_activity import CommonActivity
from src.core.types.persistence.repost_subject import RepostSubject


def _normalize_title(title: str | None) -> str:
    if not title:
        return ""
    return " ".join(title.split()).strip().lower()


def title_similarity(a: str | None, b: str | None) -> float:
    """제목 문자열 유사도(0~1). 둘 중 하나라도 비어 있으면 판단 불가로 보고 0을 반환한다
    (빈 제목끼리는 유사도 1.0이 나오는 `difflib`의 함정을 피함)."""
    norm_a, norm_b = _normalize_title(a), _normalize_title(b)
    if not norm_a or not norm_b:
        return 0.0
    return difflib.SequenceMatcher(None, norm_a, norm_b).ratio()


def _organizations_conflict(a: CommonActivity, b: CommonActivity) -> bool:
    """두 문서 다 주관기관 정보가 있는데 기관명이 다르면 명백히 다른 활동이다 —
    제목이 비슷해도(예: "청년 인턴 채용") 기관이 다르면 병합 후보에서 제외한다. 둘 중 하나라도
    기관 정보가 없으면 판단을 보류한다(제목 유사도만으로 판단). 법인 표기("(주)", "주식회사",
    "㈜")의 차이는 같은 기관으로 본다."""
    name_a = a.organization.name if a.organization else None
    name_b = b.organization.name if b.organization else None
    if not name_a or not name_b:
        return False
    return normalized_organization(name_a) != normalized_organization(name_b)


# "2026 하계 인턴십" vs "2026 동계 인턴십", "2026 청년 채용" vs "2027 청년 채용"처럼 제목이
# 거의 동일해 보여도 실제로는 다른 회차/시기의 별개 공고인 경우를 걸러낸다 — 이런 쌍은 제목
# 유사도가 0.86~0.91로 나와 threshold=0.85만으로는 오탐이 되므로 별도 방어선을 둔다.
_YEAR_PATTERN = re.compile(
    r"(?:19|20)\d{2}"
)  # 비캡처 그룹 — findall()이 전체 매치(예: "2026")를 돌려주게
_SEASON_KEYWORDS = ("봄", "여름", "가을", "겨울", "동계", "하계", "상반기", "하반기")
_ROUND_PATTERN = re.compile(r"(\d+)\s*차")


def _temporal_conflict(title_a: str | None, title_b: str | None) -> bool:
    """두 제목 다 연도/계절/차수 표시가 있는데 서로 다르면 다른 시점의 별개 공고로 본다. 한쪽만
    표시가 있으면(예: 한 사이트만 "2026"을 명시) 판단을 보류한다(정보 비대칭을 병합 거부 사유로
    쓰지 않는다 — organization과 동일한 원칙)."""
    norm_a, norm_b = _normalize_title(title_a), _normalize_title(title_b)
    if not norm_a or not norm_b:
        return False

    years_a, years_b = set(_YEAR_PATTERN.findall(norm_a)), set(_YEAR_PATTERN.findall(norm_b))
    if years_a and years_b and years_a != years_b:
        return True

    seasons_a = {kw for kw in _SEASON_KEYWORDS if kw in norm_a}
    seasons_b = {kw for kw in _SEASON_KEYWORDS if kw in norm_b}
    if seasons_a and seasons_b and seasons_a != seasons_b:
        return True

    rounds_a, rounds_b = set(_ROUND_PATTERN.findall(norm_a)), set(_ROUND_PATTERN.findall(norm_b))
    if rounds_a and rounds_b and rounds_a != rounds_b:
        return True

    return False


def _regions_conflict(a: CommonActivity, b: CommonActivity) -> bool:
    """제목에서 언급된 지역이 서로 다르면(예: "경기도 일자리 박람회" vs "경상남도 일자리
    박람회") 다른 지역 행사로 본다. `NATIONWIDE`는 다른 지역과 공존 가능한 개념이라(전국 행사의
    지역별 설명 등) 충돌로 치지 않는다. 제목에서 지역이 아예 안 읽히면 판단을 보류한다."""
    regions_a = set(normalize_regions([a.title or ""])) - {"NATIONWIDE"}
    regions_b = set(normalize_regions([b.title or ""])) - {"NATIONWIDE"}
    if not regions_a or not regions_b:
        return False
    return regions_a.isdisjoint(regions_b)


@dataclass
class DuplicateCandidate:
    primary_opportunity_id: str  # 흡수하는 쪽(그대로 남는 문서)
    duplicate_opportunity_id: str  # 흡수되는 쪽(merged_into가 채워질 문서)
    similarity: float


def find_duplicate_candidates(
    activities: list[CommonActivity], *, threshold: float
) -> list[DuplicateCandidate]:
    """서로 다른 소스의 활동 쌍 중 제목 유사도가 `threshold` 이상이고, 아래 충돌 검사를 전부
    통과한 후보를 찾는다.

    - 같은 소스끼리는 이 함수가 비교하지 않는다. 그 경우는
      `find_same_source_repost_candidates()`가 따로 본다 — **upsert가 그것을 보장하지
      않는다.** upsert는 `(source, source_native_id)`로 묶는데, 사이트가 같은 모집을 다시
      올리면 원본 ID가 새로 붙어 우리 눈에 다른 공고가 된다(2026-12-12 측정에서 링커리어
      대외활동의 한 모집이 그렇게 21~26건까지 쌓여 있었다).
    - 이미 다른 문서에 흡수된 문서(`merged_into`가 설정됨)는 이 함수가 보는 스냅샷 기준으로
      비교 대상에서 제외한다 — 같은 스냅샷 안에서 뻔한 재비교를 줄이기 위함이다. 다만 이 함수
      **자체는 연쇄 병합(복제본의 복제본)을 완전히 막지 못한다** — 여러 후보를 순차 적용하는
      중에 primary로 지정된 문서가 그새 다른 문서에 흡수될 수 있기 때문이다. 실제 연쇄 방지는
      `ActivityRepository.merge_documents()`가 적용 시점에 최신 상태를 다시 확인해서 한다
      (이 함수만으로는 연쇄 병합을 막을 수 없으므로 최종 방어선은 적용 시점에 있다).
      이미 다른 복제본을 흡수한 primary는 이 함수 기준으로는 계속 비교 대상이다(한 활동이 3개
      이상 소스에 올라온 경우 순차적으로 계속 흡수할 수 있어야 하므로).
    - **오탐 방지(제목 유사도 임계값만으로는 걸러지지 않는 쌍이 실제로 있다)**:
      기관명이 다르거나(`_organizations_conflict`), 제목에서 읽히는 연도/계절/차수가 다르거나
      (`_temporal_conflict` — 예: "2026 하계 인턴십" vs "2026 동계 인턴십"), 제목에서 읽히는
      지역이 다르면(`_regions_conflict` — 예: "경기도 일자리 박람회" vs "경상남도 일자리
      박람회") 제목 유사도가 임계값을 넘어도 후보에서 제외한다. 셋 다 "양쪽 다 신호가 있는데
      서로 다를 때만" 충돌로 본다 — 한쪽에만 정보가 있으면 판단을 보류한다(정보 비대칭을 병합
      거부 사유로 쓰지 않는다).
    - 한 쌍에서 어느 쪽을 primary로 할지는 `opportunity_id` 사전순으로 고정한다 — 매 실행마다
      결과가 달라지지 않게(같은 입력이면 항상 같은 병합 방향).
    """
    candidates = []
    eligible = [a for a in activities if a.merged_into is None]
    for i, a in enumerate(eligible):
        for b in eligible[i + 1 :]:
            if a.source == b.source:
                continue
            if (
                _organizations_conflict(a, b)
                or _temporal_conflict(a.title, b.title)
                or _regions_conflict(a, b)
            ):
                continue
            score = title_similarity(a.title, b.title)
            if score >= threshold:
                primary, duplicate = sorted([a, b], key=lambda x: x.opportunity_id)
                candidates.append(
                    DuplicateCandidate(primary.opportunity_id, duplicate.opportunity_id, score)
                )
    return candidates


#: 정규 제목이 이보다 짧으면 보지 않는다. 짧은 제목은 서로 다른 공고에서도 우연히 같아진다.
#: 검색 결과를 묶는 규칙(`group_search_duplicates`)이 쓰는 값과 같은 숫자다.
_MIN_TITLE_LENGTH = 12


#: 제목과 마감일만으로 같은 모집이라고 볼 수 있는 분류. 주최자가 직접 글을 올리므로 같은 제목은 같은
#: 모집이고, 기관 이름의 차이는 올릴 때마다 달라진 표기다("서울메아리"와 "메아리 등산동아리").
_TITLE_IS_ENOUGH = frozenset({"activity", "contest"})

#: 기관 이름에서 자치단체로 읽는 낱말의 끝 글자.
_LOCAL_GOVERNMENT = ("도", "시", "군", "구")


def _issuer(organization: str) -> str:
    """공고를 낸 곳. 자치단체는 부서를 떼고 시·군·구까지만 본다.

    같은 사업의 담당 부서는 바뀌어 적히지만("경상북도"와 "경상북도 지방정부전략국"), 시·군·구가
    다르면 다른 사업이다.
    """
    words = organization.split()
    if not words or not words[0].endswith(_LOCAL_GOVERNMENT):
        return normalized_organization(organization)
    kept = [words[0]]
    for word in words[1:]:
        if not word.endswith(_LOCAL_GOVERNMENT):
            break
        kept.append(word)
    return "".join(kept)


def _placement(one: RepostSubject) -> tuple[str, tuple[str, ...]]:
    """제목이 같아도 서로 다른 공고임을 가르는 값 — 어디의 누가 냈는가.

    정책·주택·채용에는 여러 지역과 회사가 **같은 이름으로** 내는 공고가 흔하다("전세보증금반환보증
    보증료 지원사업"을 충청남도와 경상북도가 각각 낸다). 분류를 모르는 문서도 이쪽으로 본다 —
    잘못 묶으면 공고 하나가 목록에서 사라지고, 묶지 않으면 두 번 보일 뿐이다.
    """
    if one.category in _TITLE_IS_ENOUGH:
        return "", ()
    return _issuer(one.organization), tuple(sorted(one.regions))


def find_same_source_repost_candidates(
    activities: Sequence[RepostSubject],
) -> list[DuplicateCandidate]:
    """**같은 소스가 같은 모집을 다시 올린 것**을 묶는다. AI를 쓰지 않는다.

    ## 왜 이것이 따로 필요한가

    수집 단계의 upsert는 `(source, source_native_id)`로 중복을 막는다. 그런데 사이트가 같은
    모집을 날마다 다시 올리면서 **새 원본 ID**를 붙인다 — 그러면 우리에게는 다른 공고다.

    ## 판정 — 교차 출처보다 **좁게** 본다

    정규 제목이 같고(12자 이상), `category`가 같고, `period_end`가 있고 같은 것만 묶는다. 정책·주택·
    채용은 낸 기관과 지역까지 같아야 한다(`_placement`). 제목 유사도(`difflib`)를 쓰지 않는 이유:
    같은 소스 안에서는 같은 모집이 **글자 그대로** 다시 올라오므로 느슨한 척도가 필요 없고, 느슨하게
    보면 같은 사이트의 비슷한 다른 모집('1기'와 '2기')이 걸린다.

    ## 어느 것을 남기는가

    **가장 먼저 수집된 문서**(`first_collected_at`)를 뿌리로 둔다. 그 선택이 수집 순서에만
    의존해서 몇 번 돌려도 같은 답이 나오기 때문이다 — '본문이 가장 긴 것'처럼 내용으로 고르면
    보충이 돌 때마다 뿌리가 바뀐다. 시각이 같으면 `opportunity_id` 사전순으로 가른다.

    `score`는 1.0으로 둔다. 느슨한 척도를 쓰지 않았으므로 "얼마나 닮았나"가 아니라 "조건을
    다 만족했다"는 뜻이다.
    """
    buckets: dict[tuple[object, ...], list[RepostSubject]] = {}
    for activity in activities:
        if activity.merged_into is not None:
            continue
        title = normalized_duplicate_title(activity.title)
        if len(title) < _MIN_TITLE_LENGTH or not activity.period_end or not activity.category:
            continue
        key = (
            activity.source,
            title,
            activity.category,
            activity.period_end,
            *_placement(activity),
        )
        buckets.setdefault(key, []).append(activity)

    candidates: list[DuplicateCandidate] = []
    for group in buckets.values():
        if len(group) < 2:
            continue
        ordered = sorted(group, key=lambda a: (a.first_collected_at, a.opportunity_id))
        root = ordered[0]
        for duplicate in ordered[1:]:
            candidates.append(
                DuplicateCandidate(root.opportunity_id, duplicate.opportunity_id, 1.0)
            )
    return candidates


def find_mismatched_reposts(activities: Sequence[RepostSubject]) -> list[str]:
    """이미 묶여 있지만 **낸 기관이나 지역이 달라** 묶이면 안 되는 문서의 식별자.

    같은 소스 안에서 묶인 것만 본다. 소스가 걸친 병합은 다른 판정(`find_duplicate_candidates()`)의
    결과다.
    """
    known = {one.opportunity_id: one for one in activities}
    return [
        one.opportunity_id
        for one in activities
        if one.merged_into is not None
        and (root := known.get(one.merged_into)) is not None
        and root.source == one.source
        and _placement(root) != _placement(one)
    ]
