"""
REQ-F-012 교차 출처 중복 제거 — 서로 다른 소스에 같은 활동이 올라온 경우를 찾아낸다.

PM 인터뷰 결정: 완전 자동(유사도 임계값 이상이면 자동 병합)으로 하되, 관리자가 병합을 나중에
분리(원복)할 수 있는 구조를 반드시 함께 만든다(`logs/opportunity-collector.md` 2단계 인터뷰
#3·#4). 실제 병합/원복 로직은 `ActivityRepository.merge_documents()`/`unmerge_document()`에
있다 — 이 모듈은 "어떤 쌍이 같은 활동일 가능성이 높은가"만 판단한다.

**유사도 계산에 Claude API를 쓰지 않는 이유(엔지니어링 판단)**: 이 저장소 규모(~1,200건)에서
서로 다른 소스 쌍을 전수 비교하면 조합 수가 수십만 건에 이른다. seed 인터뷰 #6("Claude API
호출 비용/속도 상한 없음")은 문서당 1~2회 호출(구조화 추출/카테고리 분류/자격 구조화)을
전제로 한 결정이지, O(n²) 규모의 페어와이즈 비교까지 감안한 것은 아니라고 판단했다 — 그래서
결정론적 텍스트 유사도(표준 라이브러리 `difflib`)로 후보를 찾는다. "같은 공고가 여러 사이트에
그대로 올라온" 가장 흔한 케이스(제목이 사실상 동일)는 이것만으로 충분히 잡힌다.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass

from src.core.services.normalization import normalize_regions
from src.core.types.persistence.common_activity import CommonActivity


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
    """두 문서 다 주관기관 정보(REQ-F-008)가 있는데 기관명이 다르면 명백히 다른 활동이다 —
    제목이 비슷해도(예: "청년 인턴 채용") 기관이 다르면 병합 후보에서 제외한다. 둘 중 하나라도
    기관 정보가 없으면 판단을 보류한다(제목 유사도만으로 판단)."""
    name_a = a.organization.name if a.organization else None
    name_b = b.organization.name if b.organization else None
    if not name_a or not name_b:
        return False
    return _normalize_title(name_a) != _normalize_title(name_b)


# "2026 하계 인턴십" vs "2026 동계 인턴십", "2026 청년 채용" vs "2027 청년 채용"처럼 제목이
# 거의 동일해 보여도 실제로는 다른 회차/시기의 별개 공고인 경우를 걸러낸다 — 서브에이전트 검수에서
# threshold=0.85만으로는 이런 오탐이 실제로 재현돼(0.86~0.91 유사도) 추가한 방어선.
_YEAR_PATTERN = re.compile(r"(?:19|20)\d{2}")  # 비캡처 그룹 — findall()이 전체 매치(예: "2026")를 돌려주게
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

    - 같은 소스끼리는 비교하지 않는다(수집 단계의 (source, source_native_id) upsert가 이미
      dedup을 보장함).
    - 이미 다른 문서에 흡수된 문서(`merged_into`가 설정됨)는 이 함수가 보는 스냅샷 기준으로
      비교 대상에서 제외한다 — 같은 스냅샷 안에서 뻔한 재비교를 줄이기 위함이다. 다만 이 함수
      **자체는 연쇄 병합(복제본의 복제본)을 완전히 막지 못한다** — 여러 후보를 순차 적용하는
      중에 primary로 지정된 문서가 그새 다른 문서에 흡수될 수 있기 때문이다. 실제 연쇄 방지는
      `ActivityRepository.merge_documents()`가 적용 시점에 최신 상태를 다시 확인해서 한다
      (서브에이전트 검수에서 이 함수만으로는 불충분함이 재현돼 그쪽에서 처리하도록 정정함).
      이미 다른 복제본을 흡수한 primary는 이 함수 기준으로는 계속 비교 대상이다(한 활동이 3개
      이상 소스에 올라온 경우 순차적으로 계속 흡수할 수 있어야 하므로).
    - **오탐 방지(서브에이전트 검수에서 threshold=0.85만으로 실제 오탐 사례가 재현돼 추가)**:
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
            if _organizations_conflict(a, b) or _temporal_conflict(a.title, b.title) or _regions_conflict(a, b):
                continue
            score = title_similarity(a.title, b.title)
            if score >= threshold:
                primary, duplicate = sorted([a, b], key=lambda x: x.opportunity_id)
                candidates.append(DuplicateCandidate(primary.opportunity_id, duplicate.opportunity_id, score))
    return candidates
