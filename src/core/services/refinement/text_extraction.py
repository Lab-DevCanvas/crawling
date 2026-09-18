"""
텍스트 추출 — raw 문서(소스별로 이미 필드 단위 구조를 갖춘 dict)에서 AI 구조화 추출
(`src/core/services/refinement/structured_extraction.py`)에 넘길 "정제된 원문 텍스트" 한 덩어리를 뽑는다.

이 저장소의 raw 문서는 소스별로 이미 필드가 나뉘어 있다(예: `BokjiroRaw.target_detail`,
`selection_criteria`) — 통짜 HTML을 그대로 저장하지 않는다(수집 단계에서 collector가
BeautifulSoup으로 이미 정제, `docs/collector-integration.md` 참고). 그래서 여기서 "텍스트 추출"은
HTML 파싱이 아니라: (1) id/URL/타임스탬프/이미 파싱된 기간 필드처럼 자유 서술이 아닌 필드를
제외하고, (2) 남은 필드를 사람이 읽는 순서로 이어 붙이고, (3) 혹시 남아있을 수 있는 HTML 태그나
중복 공백을 한 번 더 정리하는 것을 뜻한다.

필드별 화이트리스트(11개 소스 각각 유지) 대신 공통 제외 규칙 하나를 모든 소스에 적용한다 — 신규
필드가 추가돼도(신규 collector, 기존 collector 확장) 등록을 깜빡해 텍스트가 누락되는 사고를
막기 위함이다(RAW_ID_FIELDS/RAW_DTO_MAP처럼 소스별 화이트리스트가 필요한 경우와 달리, 여기서는
"자유 서술이 아닌 필드가 무엇인지"가 필드 이름 패턴만으로 소스 불문하고 판별 가능하다).
"""

import dataclasses
import re

from bs4 import BeautifulSoup

from src.core.types.persistence.raw import RAW_DTO_MAP

# 자유 서술(정제 텍스트로 볼 가치가 있는) 필드가 아니라고 판단하는 기준 — 식별자/링크/타임스탬프/
# 이미 별도 파이프라인(기간 파싱)이 처리하는 필드는 AI 구조화 추출 입력에서 뺀다.
_EXCLUDED_FIELD_NAMES = frozenset(
    {
        "source",
        "period_status",
        "period_start",
        "period_end",
        "period_basis",
        "raw_period_text",  # 기간 원문은 수집 단계(src/collectors/period.py)에서 이미 period_start/end로 파싱됨
        "raw_dday",  # allforyoung — raw_period_text와 같은 성격(이미 파싱된 기간의 원문 D-day 표기)
        # 소스마다 이름이 달라 suffix 규칙(_id/_url/_at)으로 못 잡는 메타 날짜 필드들.
        # jobkorea/saramin은 period_status 체계 대신 이 필드로 직접 기간을 표현한다(동일하게 이미
        # 파싱된 값이므로 제외 대상).
        "first_registered",
        "start_date",
        "deadline",
        # 진짜 "메타 카운터"만 여기 이름으로 명시한다 — `_count` 접미사를 통째로 제외하면
        # youthcenter의 support_scale_count("지원 규모: 100명 내외" 같은 실제 콘텐츠)까지
        # 오삭제되는 걸 실제로 겪었다(서브에이전트 검수, logs/data-refinement.md 참고).
        "view_count",
    }
)
_EXCLUDED_NAME_SUFFIXES = ("_id", "_url", "_at")


def _is_free_text_field(name: str) -> bool:
    if name in _EXCLUDED_FIELD_NAMES:
        return False
    return not name.endswith(_EXCLUDED_NAME_SUFFIXES)


def _clean_text(value: str) -> str:
    """혹시 남아있는 HTML 태그를 제거하고 중복 공백/개행을 하나로 접는다."""
    if "<" in value and ">" in value:
        value = BeautifulSoup(value, "html.parser").get_text(separator=" ")
    return re.sub(r"\s+", " ", value).strip()


def _format_value(value: object) -> str | None:
    """필드 값 하나를 텍스트 한 줄로 만든다. 비어 있으면(None/빈 문자열/빈 컬렉션) None을 반환해
    호출부가 그 필드를 건너뛰게 한다."""
    if value is None:
        return None
    if isinstance(value, str):
        cleaned = _clean_text(value)
        return cleaned or None
    if isinstance(value, (list, tuple)):
        list_parts: list[str] = [p for item in value if (p := _format_value(item)) is not None]
        return ", ".join(list_parts) if list_parts else None
    if isinstance(value, dict):
        # allcon의 extra_fields처럼 사이트가 추가로 제공하는 라벨-값 쌍(스키마 밖 정보)도 버리지
        # 않고 "라벨: 값" 한 줄씩으로 포함시킨다.
        dict_parts: list[str] = []
        for key, val in value.items():
            formatted = _format_value(val)
            if formatted:
                dict_parts.append(f"{key}: {formatted}")
        return "\n".join(dict_parts) if dict_parts else None
    return _clean_text(str(value))


def extract_raw_text(source: str, raw_doc: dict) -> str:
    """raw 문서 하나에서 AI 구조화 추출 입력으로 쓸 정제 텍스트를 만든다.

    `RAW_DTO_MAP`에 등록된 소스는 그 dataclass의 필드 선언 순서를 그대로 따라 사람이 읽기 자연스러운
    순서(제목 → 기관 → 상세 서술)로 이어 붙인다. 등록 안 된 신규 소스는 raw_doc의 키 순서를 그대로
    쓴다(RawRepository의 다른 폴백들과 동일하게 "완전히 죽지는 않는" 안전망).

    반환값이 빈 문자열이면(모든 필드가 제외 대상이거나 비어 있으면) 호출부가 AI 호출 자체를
    건너뛰고 REVIEW_REQUIRED로 표시해야 한다는 신호다.
    """
    dto_cls = RAW_DTO_MAP.get(source)
    field_names = [f.name for f in dataclasses.fields(dto_cls)] if dto_cls else list(raw_doc.keys())

    lines = []
    for name in field_names:
        if not _is_free_text_field(name):
            continue
        formatted = _format_value(raw_doc.get(name))
        if formatted is None:
            continue
        separator = "\n" if "\n" in formatted else " "
        lines.append(f"{name}:{separator}{formatted}")

    return "\n".join(lines)
