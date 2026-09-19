"""
사람인 채용달력 수집기.

방식: 사람인 달력 화면이 호출하는 공개 JSON API를 직접 호출한다(HTML 크롤링 아님). 응답이 월 단위라
한 번 받아 그날 키만 고르면 되고, 상세페이지 추가 조회는 없다.

추출 필드: 공고 ID(rec_idx), 회사명, 공고 제목, 시작일·마감일, 상세 URL, 근무 지역, 경력 조건.
  고용형태·직무 분류는 달력 API 응답에 없어 각각 항상 null·빈 리스트다
  (필드 목록의 단일 진실은 src/core/types/persistence/raw/saramin.py의 `SaraminRaw`).

패키지 구성:
    client.py    — 네트워크 호출. 엔드포인트 URL·헤더·기본 필터 파라미터의 단일 출처.
    parser.py    — 순수 파싱. 원본 JSON 문자열만 받는다(fixture 회귀 테스트 대상).
    collector.py — 위 둘을 엮는 오케스트레이션 + `SaraminCollector`(BaseCollector 래퍼).

단독 실행:
    python -m src.collectors.job.saramin

필요 환경변수: 없음(공개 API).
출력: `COLLECTOR_SAVE_LOCAL_JSON=1`일 때만 src/collectors/job/res/saramin/results_YYYY-MM-DD.json.
"""

from src.collectors.job.saramin.collector import SaraminCollector, crawl_saramin

__all__ = ["SaraminCollector", "crawl_saramin"]
