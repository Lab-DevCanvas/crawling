"""
applyhome(청약홈, 주택청약) raw 데이터 타입 — `raw_applyhome` 컬렉션 문서 하나의 구조.

역할/범위: `src/collectors/housing/applyhome/applyhome.py`가 반환하는 dict의 필드/의미를 타입으로
명시한다. 주택구분·분양임대 구분·유형 표기는 사이트 원문을 그대로 담는다 — 수집기가 공통 어휘로
번역하면 원본 구분이 사라지고, 어떤 어휘로 접을지는 정제 단계의 판단이기 때문이다.
"""

from dataclasses import dataclass


@dataclass
class ApplyhomeRaw:
    source: str  # 고정값 "applyhome"
    pblanc_no: str | None  # 사이트가 공고에 부여한 번호(목록 행의 data-pbno) — dedup 키
    region: str | None  # 지역
    house_kind: str | None  # 주택구분 원문(민영/국민)
    supply_type: str | None  # 분양/임대 구분 원문(분양주택/임대주택 등)
    title: str | None  # 주택명
    constructor: str | None  # 시공사
    contact: str | None  # 문의처 전화번호
    notice_date: str | None  # 모집공고일 원문
    application_period: str | None  # 청약기간 원문("시작 ~ 종료" 한 문자열)
    winner_announce_date: str | None  # 당첨자발표 원문
    detail_url: str | None  # 상세 주소를 HTML에서 얻을 수 없어 항상 None(collector docstring 참고)
    period_status: str  # ongoing/upcoming/always_open/unknown/expired (expired는 저장에서 제외)
    period_start: str | None  # 청약기간 시작일
    period_end: str | None  # 청약기간 종료일
    period_basis: str | None
    raw_period_text: str | None  # application_period와 동일
