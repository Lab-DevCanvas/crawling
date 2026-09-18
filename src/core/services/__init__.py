"""
2단계(데이터 정제) — REQ-F-007~014 + REQ-SE-002.

역할/범위: 이 패키지는 raw 문서(비정형 원문)를 AI로 구조화해 `common_activities`에 정제 필드를
채워 넣는 파이프라인을 담는다(`docs/data-refinement.md` 참고, 진행 배경은
`logs/opportunity-collector.md` "2단계"). collector(`src/collectors/`)나 API 레이어와 달리
"이미 저장된 raw/common 문서를 다시 가공"하는 배치성 로직이라 `src/core/services/`에 둔다
(`docs/layer-responsibilities.md` — repository와 마찬가지로 API 서버와 scripts 양쪽에서 재사용).

정제 파이프라인 외에 수집 단계의 도메인 로직도 이 패키지에 있다:

- `normalize.py`: collector 원본 아이템 → `common_activities` 공통 스키마 정규화 매핑.
- `crawl_runner.py`: collector 생성·실행·MongoDB 적재 오케스트레이션(`scripts/run_collectors.py`와
  `src/api/services/crawl_job_service.py`가 공유).

- `text_extraction.py`: REQ-F-007 — raw 문서에서 AI에 넘길 정제 텍스트를 뽑는다.
- `ai_client.py`: Claude API 호출 공통 래퍼 + REQ-SE-002(프롬프트 인젝션 방어)의 기술적 핵심.
- `structured_extraction.py`: REQ-F-008 — organization/application/eligibility_description/
  benefits/regions/tags/status를 구조화 추출한다.
- `normalization.py`: REQ-F-009 — 지역 후보를 표준 코드로, 혜택 금액에서 KRW 숫자값을 뽑는다.
- `categorization.py`: REQ-F-010 — 카테고리 8종 재분류.
- `eligibility.py`: REQ-F-011 — 자연어 자격조건 서술을 규칙 트리(`EligibilityRule`)로 구조화한다.
- `refinement_runner.py`: 위 전부를 raw+common 문서 전체에 적용하는 배치 실행기
  (`scripts/run_refinement.py`가 호출하는 CLI 래퍼).
"""
