"""
SourceConfig — `source_configs` 컬렉션 문서 하나의 구조.

역할/범위: Opportunity Collector 요구사항정의서 REQ-F-001(수집 소스 등록·설정)의 0단계 잔여 격차를
메우는 운영자용 소스 관리 레코드다. 기존 `SOURCE_REGISTRY`(`src/collectors/registry.py`)는
"이 소스를 어떻게 파싱/정규화하는지"를 코드로 고정하는 **개발자용** 등록 지점이고, 이 `SourceConfig`는
"이 소스를 지금 실제로 수집해도 되는지"를 **운영자가 API로 켜고 끌 수 있는** 별도의 운영 제어
레이어다 — 서로 대체 관계가 아니라 함께 쓰인다:

    SOURCE_REGISTRY (코드, 배포해야 바뀜)  →  "이 소스를 어떻게 수집/정규화하는가"
    SourceConfig    (DB, API로 바로 바뀜)  →  "이 소스를 지금 수집해도 되는가"

`src/core/services/crawl_runner.py`의 `run_source()`/`run_all()`은 실행 직전에 `SourceConfig`를 조회해
`enabled=False`인 소스를 건너뛴다(레코드가 아예 없으면 — 기존 11개 운영 소스처럼 아직 운영자가
따로 등록하지 않은 경우 — 기존 동작 그대로 실행한다. 갑자기 전부 멈추는 회귀를 막기 위한 안전한
기본값이다).
"""

from dataclasses import dataclass
from datetime import datetime

# REQ-F-001 처리 규칙 1): collection_type은 이 4개 중 하나만 허용한다.
COLLECTION_TYPES = ("API", "STATIC_WEB", "DYNAMIC_WEB", "FILE")

# 정책(robots.txt·이용정책) 확인 상태. PENDING이 기본값 — 운영자가 확인 후 APPROVED로 바꿔야
# enabled=true로 전환할 수 있다(REQ-F-001 처리 규칙 3).
POLICY_STATUSES = ("PENDING", "APPROVED", "REJECTED")


@dataclass
class SourceConfig:
    source_id: str  # 변경되지 않는 소스 고유 ID(SOURCE_REGISTRY 키와 같은 이름 공간을 쓰되, 이 컬렉션이 그 존재를 강제하지는 않는다 — 아직 코드가 없는 신규 소스도 미리 등록해둘 수 있다)
    name: str  # 운영자 표시명
    collection_type: str  # "API" | "STATIC_WEB" | "DYNAMIC_WEB" | "FILE"
    base_url: str  # 공식 출처 URL
    schedule: str  # 소스별 갱신주기 설명(예: "0 3,9 * * *" 또는 "하루 2회")
    rate_limit: float  # 초당 최대 요청 수
    policy_status: str  # "PENDING" | "APPROVED" | "REJECTED"
    enabled: bool  # true면 크롤링 대상 — policy_status가 APPROVED일 때만 true로 전환 가능
    created_at: datetime
    updated_at: datetime
