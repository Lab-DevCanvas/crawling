"""
온통청년 오픈API의 코드값을 사람이 읽는 명칭과 시도 코드로 바꾼다.

역할/범위: 원본(`raw_youthcenter`)에는 API가 준 코드 문자열을 그대로 저장하고, 명칭이 필요한 쪽
(공통 필드 변환·표시용 조건)이 이 표를 읽는다. 코드만 저장하면 표가 틀렸을 때 표만 고쳐 다시
변환할 수 있고, 명칭으로 저장하면 다시 수집해야 한다.

표에 없는 코드는 추측하지 않는다 — `unknown_codes()`가 찾아내고 수집 품질 점검이 알린다.
"""

from __future__ import annotations

#: 신청기간 구분(`aplyPrdSeCd`).
APPLY_PERIOD_FIXED = "0057001"
APPLY_PERIOD_ALWAYS = "0057002"
APPLY_PERIOD_CLOSED = "0057003"

#: "제한 없음"을 뜻하는 명칭. 이 값 하나만 있으면 자격 조건이 아니다.
NO_LIMIT = "제한없음"

#: 원본 필드 → (코드 → 명칭).
LABELS: dict[str, dict[str, str]] = {
    "apply_period_code": {
        APPLY_PERIOD_FIXED: "특정기간",
        APPLY_PERIOD_ALWAYS: "상시",
        APPLY_PERIOD_CLOSED: "마감",
    },
    "business_period_code": {"0056001": "특정기간", "0056002": "기타"},
    "marriage_code": {"0055001": "기혼", "0055002": "미혼", "0055003": NO_LIMIT},
    "income_code": {"0043001": NO_LIMIT, "0043002": "연소득", "0043003": "기타"},
    "job_codes": {
        "0013001": "재직자",
        "0013002": "자영업자",
        "0013003": "미취업자",
        "0013004": "프리랜서",
        "0013005": "일용근로자",
        "0013006": "(예비)창업자",
        "0013007": "단기근로자",
        "0013008": "영농종사자",
        "0013009": "기타",
        "0013010": NO_LIMIT,
    },
    "school_codes": {
        "0049001": "고졸 미만",
        "0049002": "고교 재학",
        "0049003": "고졸 예정",
        "0049004": "고교 졸업",
        "0049005": "대학 재학",
        "0049006": "대졸 예정",
        "0049007": "대학 졸업",
        "0049008": "석·박사",
        "0049009": "기타",
        "0049010": NO_LIMIT,
    },
    "major_codes": {
        "0011001": "인문계열",
        "0011002": "사회계열",
        "0011003": "상경계열",
        "0011004": "이학계열",
        "0011005": "공학계열",
        "0011006": "예체능계열",
        "0011007": "농산업계열",
        "0011008": "기타",
        "0011009": NO_LIMIT,
    },
    "special_codes": {
        "0014001": "중소기업",
        "0014002": "여성",
        "0014003": "기초생활수급자",
        "0014004": "한부모가정",
        "0014005": "장애인",
        "0014006": "농업인",
        "0014007": "군인",
        "0014008": "지역인재",
        "0014009": "기타",
        "0014010": NO_LIMIT,
    },
    "provision_code": {
        "0042001": "인프라 구축",
        "0042002": "프로그램",
        "0042003": "직접대출",
        "0042004": "공공기관",
        "0042005": "계약(위탁운영)",
        "0042006": "보조금",
        "0042007": "대출보증",
        "0042008": "공적보험",
        "0042009": "조세지출",
        "0042010": "바우처",
        "0042011": "정보제공",
        "0042012": "경제적 규제",
        "0042013": "기타",
    },
}

#: 법정동 시도 코드(앞 두 자리) → 표준 지역 코드. 개편 전 코드(29 광주, 46 전남, 42 강원, 45 전북)는
#: 옛 값으로 등록된 정책이 남아 있을 수 있어 함께 둔다.
_SIDO: dict[str, str] = {
    "11": "SEOUL",
    "26": "BUSAN",
    "27": "DAEGU",
    "28": "INCHEON",
    "29": "GWANGJU",
    "30": "DAEJEON",
    "31": "ULSAN",
    "36": "SEJONG",
    "41": "GYEONGGI",
    "42": "GANGWON",
    "43": "CHUNGBUK",
    "44": "CHUNGNAM",
    "45": "JEONBUK",
    "46": "JEONNAM",
    "47": "GYEONGBUK",
    "48": "GYEONGNAM",
    "50": "JEJU",
    "51": "GANGWON",
    "52": "JEONBUK",
}

#: 전남광주통합특별시(12)의 자치구. 표준 지역 코드는 광주와 전남을 구분하므로 구 단위로 나눈다.
_MERGED_SIDO = "12"
_GWANGJU_DISTRICTS = frozenset({"12210", "12240", "12270", "12300", "12330"})

_ALL_REGIONS = frozenset(_SIDO.values())


def split_codes(value: object) -> list[str]:
    """쉼표로 이은 코드 문자열을 나눈다. 순서를 보존하고 중복을 없앤다."""
    parts = (part.strip() for part in str(value or "").split(","))
    return list(dict.fromkeys(part for part in parts if part))


def labels(field: str, value: object) -> list[str]:
    """코드 문자열을 명칭 목록으로 바꾼다. 표에 없는 코드는 뺀다."""
    table = LABELS[field]
    return [table[code] for code in split_codes(value) if code in table]


def restrictions(field: str, value: object) -> list[str]:
    """자격을 좁히는 명칭만 돌려준다. "제한없음"이 섞여 있으면 제한이 없는 것으로 본다."""
    names = labels(field, value)
    return [] if NO_LIMIT in names else names


def _region(code: str) -> str | None:
    if code.startswith(_MERGED_SIDO):
        return "GWANGJU" if code[:5] in _GWANGJU_DISTRICTS else "JEONNAM"
    return _SIDO.get(code[:2])


def region_codes(value: object) -> list[str]:
    """거주지역 코드(`zipCd`)를 표준 지역 코드로 바꾼다. 모든 시도를 담고 있으면 전국이다."""
    found = list(dict.fromkeys(r for c in split_codes(value) if (r := _region(c)) is not None))
    return ["NATIONWIDE"] if _ALL_REGIONS <= set(found) else found


def unknown_codes(item: dict) -> list[str]:
    """표에 없는 코드를 `필드=코드` 꼴로 돌려준다. 코드표가 바뀌었다는 신호다."""
    found = [
        f"{field}={code}"
        for field, table in LABELS.items()
        for code in split_codes(item.get(field))
        if code not in table
    ]
    found += [f"region_codes={c}" for c in split_codes(item.get("region_codes")) if not _region(c)]
    return found
