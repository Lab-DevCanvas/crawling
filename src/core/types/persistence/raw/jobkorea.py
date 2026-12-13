"""
jobkorea(잡코리아, 신입공채 달력) raw 데이터 타입 — `raw_jobkorea` 컬렉션 문서 하나의 구조.

역할/범위: `src/collectors/job/jobkorea/`의 `crawl_jobkorea()`가 반환하는 dict의 필드/의미를
타입으로 명시한다.
"""

from dataclasses import dataclass, field


@dataclass
class JobkoreaRaw:
    source: str  # 고정값 "jobkorea"
    source_job_id: str | None  # 잡코리아 내부 공고 ID(GI_Read/{id})
    company: str | None  # 회사명(상세페이지 h2, 없으면 달력의 회사명으로 대체)
    title: str | None  # 공고 제목(상세페이지에서만 확인 가능)
    start_date: str | None  # 공고 시작일(ISO, 상세 없으면 달력 조회일로 대체)
    deadline: str | None  # 공고 마감일(ISO, 상세페이지에서만 확인 가능)
    detail_url: str | None  # 상세페이지 링크
    location: str | None  # 근무 지역(상세페이지 RecruitmentItem "근무지주소"에서 지역만 추출)
    experience: str | None  # 경력 조건(상세페이지 QualificationItem "경력")
    employment_type: str | None  # 고용형태(상세페이지 RecruitmentItem "고용형태")
    job_category: list[
        str
    ]  # 직무 분류(상세페이지 RSC 페이로드의 jobClassificationCodes → CDN 룩업)

    application_url: str | None = None  # 확인된 홈페이지 지원 주소. null은 홈페이지 지원 없음

    detail_text: str | None = (
        None  # 원천이 제공하는 텍스트 본문. 이미지 전용 본문은 추정하지 않는다
    )
    positions: list[dict] = field(default_factory=list)  # 원천 포지션별 경력·근무지·업무·자격조건
    position_count: int | None = None  # 원천 전체 포지션 수. 받은 목록보다 많을 수 있다
