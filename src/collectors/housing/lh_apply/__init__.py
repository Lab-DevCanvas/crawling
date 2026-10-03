"""
LH 청약플러스 임대·분양 공고 수집기.

방식: https://apply.lh.or.kr/lhapply/apply/wt/wrtanc/selectWrtancList.do 서버 렌더링 HTML 표를
      읽고, 공고마다 상세 페이지(`selectWrtancInfo.do`)를 한 번 더 받아 주택형별 공급 조건을
      합친다. 목록은 메뉴 번호(`mi`)로 임대와 분양이 나뉘어 있어 두 메뉴를 모두 순회한다.

추출 필드: 공고 ID(panId), 유형 원문(국민임대·행복주택·분양주택 등), 공고명, 지역, 게시일,
      마감일, 공고상태, 조회수, 상세 URL, 주택형별 공급 조건 목록(주택형·전용면적·세대수·
      금회공급 세대수·임대보증금·월임대료·인터넷청약), 첨부파일 링크, 기간 판정 메타데이터.
      필드 목록의 단일 진실은 `src/core/types/persistence/raw/lh_apply.py`의 `LhApplyRaw`다.

패키지 구성:
    client.py    — 네트워크 호출. 목록·상세 엔드포인트 URL과 메뉴 번호의 단일 출처.
    parser.py    — 순수 파싱. 원본 HTML 문자열만 받는다(fixture 회귀 테스트 대상).
    collector.py — 위 둘을 엮는 오케스트레이션 + `LhApplyCollector`(BaseCollector 래퍼).

단독 실행:
    python -m src.collectors.housing.lh_apply

필요 환경변수: 없음(공개 페이지).
출력: MongoDB(raw_lh_apply + common_activities, src/core/services/collection/crawl_runner.py 경유).
      로컬 확인용 JSON은 COLLECTOR_SAVE_LOCAL_JSON=1일 때만
      src/collectors/housing/lh_apply/res/results_YYYY-MM-DD.json에 추가로 남긴다(커밋하지 않는다).

비고:
- 목록 화면의 기본 검색 조건이 "공고중 + 최근 2개월"이라 응답에 지금 열려 있는 공고만 담긴다.
  그래서 `fetch_today()`와 `fetch_all()`이 같다 — 사이트가 돌려주는 전체가 곧 오늘의 수집분이다.
  조건 파라미터를 넘기지 않는 것도 그 때문이다.
- 유형은 목록 표의 원문(`국민임대`, `행복주택`, `분양주택` …)을 그대로 보존한다. 분양·임대 어휘로
  번역하지 않는다 — 번역하면 원본 구분이 사라지고, 어떤 어휘로 접을지는 정제 단계의 판단이다.
- 첨부파일(공고문 PDF·HWP)은 **내려받지 않고 링크 주소만 보존한다.** 외부 URL로 파일을 받는 경로는
  저장 정책과 접근 제어가 따로 필요해 이 수집기의 범위가 아니다.
- 상세 페이지는 공고 유형마다 다른 표 묶음을 렌더링한다(매입임대처럼 주택형별 표가 아예 없는
  유형도 있다). 그래서 표를 순서로 집지 않고 **헤더 이름으로 찾는다** — 주택형별 표가 없으면
  빈 목록이 된다(`parser.py` 참고).
"""

from src.collectors.housing.lh_apply.collector import LhApplyCollector, crawl_lh_apply

__all__ = ["LhApplyCollector", "crawl_lh_apply"]
