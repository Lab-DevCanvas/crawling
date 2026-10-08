"""
lh_apply(LH 청약플러스, 주택청약) raw 데이터 타입 — `raw_lh_apply` 컬렉션 문서 하나의 구조.

역할/범위: `src/collectors/housing/lh_apply/`의 `crawl_lh_apply()`가 반환하는 dict의 필드/의미를
타입으로 명시한다. 유형 표기는 사이트 원문을 그대로 담는다 — 수집기가 공통 어휘로 번역하면 원본
구분이 사라지고, 어떤 어휘로 접을지는 정제 단계의 판단이기 때문이다.

주택형별 공급 조건을 중첩 목록으로 담는 이유: 보증금·월임대료·전용면적은 공고가 아니라 주택형
단위로 정해지고 상세의 주택형별 표에만 있다. 공고 단위 필드로 납작하게 눌러 담으면 어느 주택형의
값인지가 사라진다.
"""

from dataclasses import dataclass


@dataclass
class LhApplyRaw:
    source: str  # 고정값 "lh_apply"
    pan_id: str | None  # LH가 공고에 부여한 ID(목록 제목 링크의 data-id1) — dedup 키
    menu_id: str | None  # 목록 메뉴 번호 — 임대 공고와 분양 공고가 다른 번호로 노출된다
    notice_board: str | None  # 그 메뉴가 담는 공고 묶음의 화면상 이름(임대주택 공고/분양주택 공고)
    notice_type: str | None  # 유형 원문(국민임대·행복주택·매입임대·분양주택 등)
    title: str | None  # 공고명
    region: str | None  # 지역
    posted_date: str | None  # 게시일 원문
    deadline: str | None  # 마감일 원문
    status: str | None  # 공고상태 원문(공고중 등)
    view_count: str | None  # 조회수 원문(천 단위 구분 기호 포함)
    detail_url: str | None  # 상세 페이지 링크(공고 ID + 유형 코드 3종으로 조립)
    house_types: list[dict[str, str | None]]  # 주택형별 공급 조건 — 아래 키 구성
    #   house_type(주택형), exclusive_area(전용면적 ㎡), household_count(세대수),
    #   supply_count(금회공급 세대수, 예비자 포함), deposit(임대보증금),
    #   monthly_rent(월임대료), internet_apply(인터넷청약 가능 여부 표기)
    attachments: list[dict[str, str | None]]  # 첨부파일 — file_name, url(내려받지는 않는다)
    period_status: str  # ongoing/upcoming/always_open/unknown/expired (expired는 저장에서 제외)
    period_start: str | None  # 게시일 파싱 결과
    period_end: str | None  # 마감일 파싱 결과
    period_basis: str | None
    raw_period_text: str | None  # 판정 근거가 된 "게시일 ~ 마감일" 원문
