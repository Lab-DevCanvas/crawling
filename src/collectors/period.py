"""
공통 기간 판정 유틸리티 — 모든 수집 모듈이 "이미 끝난 항목인지"를 같은 기준으로 판단하기 위해 공유한다.

사용법:
    from src.collectors.period import judge_period, PeriodStatus, parse_date_flexible, parse_period_range_text

    info = judge_period(end="20260910", today=today)
    # info == {"period_status": "ongoing", "period_start": None, "period_end": "2026-09-10",
    #          "period_basis": "end_date", "raw_period_text": None}

판정 기준(Asia/Seoul 기준 오늘 날짜와 비교):
    - 종료일이 있고 오늘보다 과거          → EXPIRED  (저장 시 제외 대상 — 유일한 제외 사유)
    - 종료일이 있고 오늘 이상(당일 포함)    → ONGOING
    - 종료일은 없지만 시작일이 미래         → UPCOMING
    - 종료일도 시작일도 없지만 "상시/수시/연중" 등 명시적 힌트가 있음 → ALWAYS_OPEN
    - 그 외(파싱 실패, 필드 자체가 없음)    → UNKNOWN

**보수적 원칙**: EXPIRED로 명확히 판정된 경우만 제외한다. ALWAYS_OPEN/UNKNOWN은 "언제 끝나는지 모른다"는
뜻이지 "끝났다"는 뜻이 아니므로 항상 보존한다 — 오탈락(정상 데이터를 잘못 제외)이 오히려 더 위험하다는
판단이다.

⚠️ 정합성 유지 규칙: 판정 기준이 바뀌면 이 docstring도 함께 갱신할 것(docs/coding-standards.md §6-1).
"""

import re
from datetime import date, datetime

from src.collectors.constants import KST

# "기간 없이 상시 운영"임을 나타내는 흔한 표현 — 이 중 하나라도 텍스트에 포함되면 always_open 힌트로 취급
ALWAYS_OPEN_HINTS = ("상시", "수시", "연중", "예산 소진", "예산소진", "마감시까지", "채용시")


class PeriodStatus:
    ONGOING = "ongoing"
    UPCOMING = "upcoming"
    ALWAYS_OPEN = "always_open"
    UNKNOWN = "unknown"
    EXPIRED = "expired"


#: 이 해 이후의 종료일은 날짜가 아니라 "종료일 없음"이라는 표시로 읽는다(예: `2099-12-31`).
OPEN_ENDED_YEAR = 2099


def today_kst() -> date:
    return datetime.now(KST).date()


def _safe_date(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def parse_date_flexible(value) -> date | None:
    """다양한 포맷의 날짜값을 date로 변환한다. 실패하면 None(예외를 던지지 않음).

    지원 포맷: YYYYMMDD(복지로/온통청년), YYYY-MM-DD·YYYY.MM.DD(공공데이터포털/캠퍼스픽),
    YY.MM.DD(올콘, 2자리 연도는 20YY로 간주), epoch 밀리초 정수(링커리어).
    """
    if value is None:
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(value / 1000, tz=KST).date()
        except (OverflowError, OSError, ValueError):
            return None

    text = str(value).strip()
    if not text:
        return None

    m = re.fullmatch(r"(\d{4})(\d{2})(\d{2})", text)
    if m:
        return _safe_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))

    m = re.fullmatch(r"(\d{4})[.\-](\d{1,2})[.\-](\d{1,2})", text)
    if m:
        return _safe_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))

    m = re.fullmatch(r"(\d{2})\.(\d{1,2})\.(\d{1,2})", text)
    if m:
        return _safe_date(2000 + int(m.group(1)), int(m.group(2)), int(m.group(3)))

    return None


def parse_period_range_text(text: str | None) -> tuple[date | None, date | None]:
    """ "2026-04-23 ~ 2026-05-24" 같은 "시작 ~ 종료" 범위 텍스트를 (시작일, 종료일)로 분리해 파싱한다."""
    if not text:
        return None, None
    parts = text.split("~")
    if len(parts) != 2:
        return None, None
    return parse_date_flexible(parts[0].strip()), parse_date_flexible(parts[1].strip())


def has_always_open_hint(*texts: str | None) -> bool:
    """주어진 텍스트들 중 하나라도 "상시/수시/연중" 등의 표현을 포함하면 True."""
    for text in texts:
        if text and any(hint in text for hint in ALWAYS_OPEN_HINTS):
            return True
    return False


def judge_period(
    *,
    start=None,
    end=None,
    today: date,
    always_open_hint: bool = False,
    raw_period_text: str | None = None,
) -> dict:
    """시작/종료일(다양한 포맷 허용)과 오늘 날짜로 기간 상태를 판정해 공통 필드 딕셔너리를 반환한다.

    반환 필드: period_status, period_start, period_end(둘 다 ISO 형식 문자열 또는 None),
    period_basis(판정에 실제로 쓰인 근거 — 사람이 나중에 검증할 수 있도록 남김), raw_period_text(원본 텍스트).
    """
    start_d = parse_date_flexible(start)
    end_d = parse_date_flexible(end)
    if end_d is not None and end_d.year >= OPEN_ENDED_YEAR:
        # "끝이 없다"를 먼 날짜로 적어 보내는 소스가 있다. 날짜로 두면 마감일로 읽힌다.
        end_d, always_open_hint = None, True

    if end_d is not None:
        status = PeriodStatus.EXPIRED if end_d < today else PeriodStatus.ONGOING
        basis = "end_date"
    elif always_open_hint:
        status, basis = PeriodStatus.ALWAYS_OPEN, "always_open_hint"
    elif start_d is not None and start_d > today:
        status, basis = PeriodStatus.UPCOMING, "start_date_only"
    else:
        status, basis = PeriodStatus.UNKNOWN, "no_period_data"

    return {
        "period_status": status,
        "period_start": start_d.isoformat() if start_d else None,
        "period_end": end_d.isoformat() if end_d else None,
        "period_basis": basis,
        "raw_period_text": raw_period_text,
    }


def is_expired(period_status: str) -> bool:
    return period_status == PeriodStatus.EXPIRED
