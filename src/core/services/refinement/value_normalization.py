"""
값 정규화 — `src/core/services/refinement/structured_extraction.py`가 자유 서술로 뽑은 값을 표준 형태로
바꾼다. 날짜는 여기서 다루지 않는다(수집 단계의 `src/collectors/period.py` `judge_period()`가
이미 `period_start`/`period_end`로 파싱한다).

1. **지역**: `regions`(원문 지역 후보 문자열 배열)를 표준 코드로 변환한다. 행정표준코드나
   ISO 3166-2 같은 외부 표준 대신 시도 17개 + `NATIONWIDE` 고정 목록의 자체 코드를 쓴다 —
   허용값의 유일 진실은 이 파일의 `REGION_CODES`다. 구/군 단위는 다루지 않는다. 매칭 안 되는
   후보는 표준 코드 배열의 목적(정규화된 값만 담기)에 안 맞으므로 버린다(원문은 어차피 raw
   문서에 그대로 남아 있다).
2. **금액**: `BenefitItem.amount`(자유 서술, 예: "대상 100만원")에서 원(KRW) 숫자값을
   `amount_krw`로 뽑아 병기한다 — 원문 `amount`는 그대로 둔다(둘 다 유지, 하나로 대체하지 않음).

자격조건은 이 모듈이 건드리지 않는다 — `eligibility_description`을 규칙 트리로 바꾸는 일은
전부 `src/core/services/refinement/eligibility.py`가 맡아, 같은 값을 두 모듈이 손대지 않게 한다.
"""

from __future__ import annotations

import re

# 시도 17개 + 전국(NATIONWIDE) 고정 목록. 흔히 쓰이는 표기(전체 행정구역명/줄임말/접미사 유무)를
# 전부 키로 등록한다 — 신규 표기가 발견되면 이 dict에만 추가하면 된다(정규화 로직 자체는 안 바뀜).
REGION_CODES: dict[str, str] = {
    "서울": "SEOUL",
    "서울특별시": "SEOUL",
    "서울시": "SEOUL",
    "부산": "BUSAN",
    "부산광역시": "BUSAN",
    "대구": "DAEGU",
    "대구광역시": "DAEGU",
    "인천": "INCHEON",
    "인천광역시": "INCHEON",
    "광주": "GWANGJU",
    "광주광역시": "GWANGJU",
    "대전": "DAEJEON",
    "대전광역시": "DAEJEON",
    "울산": "ULSAN",
    "울산광역시": "ULSAN",
    "세종": "SEJONG",
    "세종특별자치시": "SEJONG",
    "경기": "GYEONGGI",
    "경기도": "GYEONGGI",
    "강원": "GANGWON",
    "강원도": "GANGWON",
    "강원특별자치도": "GANGWON",
    "충북": "CHUNGBUK",
    "충청북도": "CHUNGBUK",
    "충남": "CHUNGNAM",
    "충청남도": "CHUNGNAM",
    "전북": "JEONBUK",
    "전라북도": "JEONBUK",
    "전북특별자치도": "JEONBUK",
    "전남": "JEONNAM",
    "전라남도": "JEONNAM",
    "경북": "GYEONGBUK",
    "경상북도": "GYEONGBUK",
    "경남": "GYEONGNAM",
    "경상남도": "GYEONGNAM",
    "제주": "JEJU",
    "제주도": "JEJU",
    "제주특별자치도": "JEJU",
    "전국": "NATIONWIDE",
    "전지역": "NATIONWIDE",
    "제한없음": "NATIONWIDE",
    "전국단위": "NATIONWIDE",
}

#: 표준 코드 → 짧은 한국어 이름. 같은 코드의 별칭 중 맨 앞의 것이다.
REGION_NAMES: dict[str, str] = {}
for _name, _code in REGION_CODES.items():
    REGION_NAMES.setdefault(_code, _name)

# "수도권"처럼 한 단어가 여러 표준 코드로 펼쳐지는 예외 — 위 1:1 매핑으로는 표현이 안 된다.
_MULTI_REGION_ALIASES: dict[str, list[str]] = {
    "수도권": ["SEOUL", "GYEONGGI", "INCHEON"],
    "전남광주": ["GWANGJU", "JEONNAM"],
}

# 부정 표현이 있는 후보는 지역 조건으로 읽지 않는다("수도권 제외"를 수도권으로 읽게 된다).
_NEGATED_REGION = re.compile(r"제외|이외|아닌|불가")
_REGION_SEPARATOR = re.compile(r"[,/·]")

# 한 후보에 여러 별칭이 있으면 가장 앞의 것을 고르고, 시작 위치가 같으면 긴 것을 고른다 —
# "경기 광주시"는 경기이고 "서울특별시"는 "서울"이 아니라 전체 표기로 읽어야 한다.
_SORTED_ALIASES = sorted(
    [*REGION_CODES.keys(), *_MULTI_REGION_ALIASES.keys()],
    key=len,
    reverse=True,
)


def normalize_regions(raw_regions: list[str]) -> list[str]:
    """원문 지역 후보 배열을 표준 코드 배열로 바꾼다. 순서를 보존하며 중복은 제거하고, 어떤
    별칭에도 안 걸리는 후보는 버린다(모듈 docstring 참고). 부분 문자열 매칭이라 "경기도 일원",
    "서울 전역"처럼 접미사가 붙어도 인식한다."""
    codes: list[str] = []
    for candidate in raw_regions:
        found = [alias for alias in _SORTED_ALIASES if alias in candidate]
        if not found:
            continue
        alias = min(found, key=lambda name: (candidate.index(name), -len(name)))
        for code in _MULTI_REGION_ALIASES.get(alias) or [REGION_CODES[alias]]:
            if code not in codes:
                codes.append(code)
    return codes


def regions_in_texts(texts: list[str]) -> list[str]:
    """구분 기호로 여러 지역을 담은 원문 값을 나눠 표준 코드로 바꾼다. 부정 표현이 있는 값은
    읽지 않는다."""
    parts = [
        part.strip()
        for text in texts
        if not _NEGATED_REGION.search(text)
        for part in _REGION_SEPARATOR.split(text)
    ]
    return normalize_regions(parts)


# 하나의 교대(|) 패턴으로 합쳐 re.search()가 "텍스트상 가장 먼저 나오는 매치"를 자연스럽게
# 고르게 한다 — 억/만/원 패턴을 따로 두고 우선순위 순서대로 시도하면 텍스트에 서로 다른 패턴
# 타입의 금액이 섞였을 때(예: "3000만원 상당의 1억원") 텍스트상 먼저 나온 게 아니라 우선순위가
# 높은 패턴 타입이 뽑힌다. 교대 안에서
# eok(억) 분기를 먼저 써서, 같은 시작 위치에 "1억원"처럼 여러 분기가 동시에 매치 가능해도 억+만
# 조합을 온전히 소비하게 한다(예: "1억 5,000만원"이 "5,000만원"만 부분 매칭되는 걸 방지).
_AMOUNT_PATTERN = re.compile(
    r"(?P<eok>\d[\d,]*)\s*억\s*(?:(?P<eok_man>\d[\d,]*)\s*만)?\s*원"
    r"|(?P<man>\d[\d,]*)\s*만\s*원"
    r"|(?P<won>\d[\d,]*)\s*원"
)


def parse_krw_amount(text: str) -> int | None:
    """혜택 서술 텍스트에서 원(KRW) 금액 하나를 뽑는다. 텍스트에 금액이 여러 개 나오면(예: "최고
    500만원, 최저 50만원") 텍스트상 가장 먼저 나오는 것 하나만 반환한다 — 범위/다중 금액 표현의
    완전한 구조화는 이 파이프라인의 범위 밖이다. 못 찾으면 None(예: "수료증 지급"처럼 금액이 없는
    혜택)."""
    match = _AMOUNT_PATTERN.search(text)
    if not match:
        return None

    if match.group("eok") is not None:
        eok = int(match.group("eok").replace(",", ""))
        man = int(match.group("eok_man").replace(",", "")) if match.group("eok_man") else 0
        return eok * 100_000_000 + man * 10_000
    if match.group("man") is not None:
        return int(match.group("man").replace(",", "")) * 10_000
    return int(match.group("won").replace(",", ""))
