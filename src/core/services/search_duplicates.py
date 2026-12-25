"""검색 후보의 확실한 행사 중복만 묶는다. 원장 병합 및 근거 혼합은 하지 않는다."""

import re
import unicodedata
from urllib.parse import urlsplit

from src.core.types.ai_search import SearchCandidate


def _title(value: str) -> str:
    title = unicodedata.normalize("NFKC", value).lower().strip()
    title = re.sub(r"^\[\s*총\s*상금[^\]]+\]\s*", "", title)
    title = re.sub(r"\s*(?:참가자\s*모집|참여자\s*모집)(?:\s*안내)?\s*$", "", title)
    return re.sub(r"[^가-힣a-z0-9]", "", title)


def normalized_duplicate_title(value: str | None) -> str:
    """중복 판정에 쓰는 정규 제목. 이 저장소에서 이 질문의 답은 **여기 하나**다.

    원장 병합(`src/core/services/refinement/dedup.py`)도 이 함수를 쓴다 — 같은 질문에 규칙이
    둘이 되면 검색 결과와 원장이 서로 다른 건수를 말하고, 그 차이는 아무 검사도 보지 못한다.
    """
    return _title(value or "")


def _specific_official_url(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        url = urlsplit(value)
        if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password:
            return None
        if len([part for part in url.path.split("/") if part]) < 2:
            return None
        return f"{url.hostname.lower()}{url.path.rstrip('/')}?{url.query}"
    except ValueError:
        return None


def normalized_organization(value: str) -> str:
    """기관 식별자를 보존하며 법인 표기만 제거한다."""
    value = unicodedata.normalize("NFKC", value).lower()
    value = re.sub(r"주식회사|\(주\)|㈜|\(사\)|사단법인", "", value)
    return _title(value)


def group_search_duplicates(
    candidates: list[SearchCandidate],
) -> tuple[list[SearchCandidate], dict[str, list[SearchCandidate]]]:
    """정규 제목·카테고리·마감일이 같고 기관 충돌이 없는 후보를 첫 후보에 묶는다."""
    retained: list[SearchCandidate] = []
    groups: dict[str, list[SearchCandidate]] = {}
    #: 같은 행사일 수 있는 것끼리 모은 대표들. 기관은 이 안에서만 견준다.
    primaries: dict[tuple, list[SearchCandidate]] = {}
    for candidate in candidates:
        key = _event_key(candidate.document)
        alike = primaries.setdefault(key, []) if key else []
        primary = next((p for p in alike if _same_host(candidate.document, p.document)), None)
        if primary:
            groups.setdefault(primary.detail_id, []).append(candidate)
            continue
        retained.append(candidate)
        alike.append(candidate)
    return retained, groups


def _event_key(doc: dict) -> tuple | None:
    """같은 행사인지 견줄 값. 하나라도 비었거나 제목이 짧아 흔하면 중복을 판정하지 않는다."""
    title = _title(doc.get("title") or "")
    end, category = doc.get("period_end"), doc.get("category")
    if len(title) < 12 or not (doc.get("source") and end and category):
        return None
    return title, end, category


def _same_host(doc: dict, other: dict) -> bool:
    """공식 주소가 같거나, 양쪽에 적힌 기관이 같다."""
    official = _specific_official_url(doc.get("search_official_url"))
    if official and official == _specific_official_url(other.get("search_official_url")):
        return True
    org = (doc.get("organization") or {}).get("name")
    other_org = (other.get("organization") or {}).get("name")
    if not org or not other_org:
        return False
    return normalized_organization(org) == normalized_organization(other_org)
