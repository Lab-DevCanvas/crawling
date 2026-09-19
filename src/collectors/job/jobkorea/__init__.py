"""
잡코리아 신입공채 달력 수집기.

방식: httpx + BeautifulSoup(정적 HTML — JS 렌더링 불필요). 하루치 시작 공고를 일간 상세 팝업에서
모두 받아, 공고마다 상세페이지를 추가 조회해 필드를 채운다.

추출 필드: 공고 ID(GI_Read/{id}), 회사명, 공고 제목, 시작일·마감일, 상세 URL, 근무 지역,
  경력 조건, 고용형태, 직무 분류(상세 페이로드의 직무 코드를 이름으로 룩업한 결과)
  (필드 목록의 단일 진실은 src/core/types/persistence/raw/jobkorea.py의 `JobkoreaRaw`).

패키지 구성(책임이 겹치지 않게 네 파일로 나눠져 있다):
    client.py         — 네트워크 호출. 엔드포인트 URL·헤더의 단일 출처, 파싱은 하지 않는다.
    parser.py         — 순수 파싱. 원본 문자열만 받아 dict/list를 돌려준다(fixture 회귀 테스트 대상).
    classification.py — 직무 코드→이름 룩업 테이블의 원격 로딩·캐시(전역 변수 아님).
    collector.py      — 위 셋을 엮는 오케스트레이션 + `JobkoreaCollector`(BaseCollector 래퍼).

단독 실행:
    python -m src.collectors.job.jobkorea

필요 환경변수: 없음(공개 페이지).
출력: `COLLECTOR_SAVE_LOCAL_JSON=1`일 때만 src/collectors/job/res/jobkorea/results_YYYY-MM-DD.json.
"""

from src.collectors.job.jobkorea.collector import JobkoreaCollector, crawl_jobkorea

__all__ = ["JobkoreaCollector", "crawl_jobkorea"]
