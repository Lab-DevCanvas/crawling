"""
data_go_kr(공공데이터포털, 공모전) raw 데이터 타입 — `raw_data_go_kr` 컬렉션 문서 하나의 구조.

역할/범위: `src/collectors/contest/data_go_kr/data_go_kr.py`가 반환하는 dict의 필드/의미를
타입으로 명시한다. 이 소스는 고유 ID 필드가 없어(`SOURCE_REGISTRY["data_go_kr"].native_id_field is None`)
`source_native_id`는 title+detail_url 해시로 대체된다(`mongodb-schema.md` 참고, 이 dataclass에는
해시 필드를 넣지 않는다 — 그건 저장 시 RawRepository가 부여하는 메타 필드이지 collector가 만드는
필드가 아니기 때문).
"""

from dataclasses import dataclass


@dataclass
class DataGoKrRaw:
    source: str  # 고정값 "data_go_kr"
    title: str | None  # 공모전 제목
    recruit_period: str | None  # 목록 카드에 표시된 모집기간 원문("시작 ~ 종료" 한 문자열)
    host: str | None  # 주최기관명
    detail_url: str | None  # 상세페이지 링크(주최기관마다 다른 외부 사이트)
    period_status: (
        str  # ongoing/upcoming/always_open/unknown/expired (expired는 저장 자체에서 제외됨)
    )
    period_start: str | None  # recruit_period 파싱 결과 시작일
    period_end: str | None  # recruit_period 파싱 결과 종료일
    period_basis: str | None
    raw_period_text: str | None  # recruit_period와 동일
