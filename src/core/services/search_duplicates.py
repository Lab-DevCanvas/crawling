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
    for candidate in candidates:
        doc = candidate.document
        title = _title(doc.get("title") or "")
        duplicate_of = None
        for primary in retained:
            other = primary.document
            if not doc.get("source") or not other.get("source"):
                continue
            if len(title) < 12 or title != _title(other.get("title") or ""):
                continue
            if not doc.get("period_end") or doc["period_end"] != other.get("period_end"):
                continue
            if not doc.get("category") or doc.get("category") != other.get("category"):
                continue
            org = (doc.get("organization") or {}).get("name")
            other_org = (other.get("organization") or {}).get("name")
            official = _specific_official_url(doc.get("search_official_url"))
            same_official = official and official == _specific_official_url(
                other.get("search_official_url")
            )
            if not org or not other_org:
                if not same_official:
                    continue
            if (
                org
                and other_org
                and normalized_organization(org) != normalized_organization(other_org)
                and not same_official
            ):
                continue
            duplicate_of = primary.detail_id
            break
        if duplicate_of:
            groups.setdefault(duplicate_of, []).append(candidate)
        else:
            retained.append(candidate)
    return retained, groups
