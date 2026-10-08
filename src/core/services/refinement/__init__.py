"""
AI 데이터 정제 파이프라인 — 이미 저장된 raw+common 문서를 다시 읽어 정제 필드를 채운다
(`docs/data-refinement.md`).

- `text_extraction.py`: raw 문서에서 AI에 넘길 정제 텍스트를 뽑는다.
- `structured_extractor.py`: 프롬프트 인젝션 방어를 소유하는 도메인 서비스 — 원문을 지시문이
  아닌 데이터로 감싼다. 실제 호출은 공급자 Port에 넘기므로 어느 공급자든 같은 방어를 받는다.
- `staged_extractor.py`: 여러 공급자를 순서대로 엮는 구성 — 싼 쪽에게 먼저 묻고 결과가 모자랄
  때만 비싼 쪽으로 올린다. 방어는 위 모듈의 것을 그대로 쓴다.
- `structured_extraction.py`: organization/application/eligibility_description/benefits/regions/
  tags/status를 구조화 추출한다.
- `value_normalization.py`: 추출된 지역 후보를 표준 코드로, 혜택 금액에서 KRW 숫자값을 뽑는다.
- `categorization.py`: `CATEGORY_CHOICES` 기준 카테고리 재분류.
- `eligibility.py`: 자연어 자격조건 서술을 규칙 트리(`EligibilityRule`)로 구조화한다.
- `dedup.py`: 교차 출처 중복 후보 판정.
- `quality_gate.py`: 정제 결과로 공개 상태(`publish_status`)를 판정한다.
- `versioning.py`: 재추출 생략 판단과 "의미 있는 변경"일 때만 올리는 버전 서명.
- `refinement_runner.py`: 위 전부를 문서 전체에 적용하는 배치 실행기(`scripts/run_refinement.py`가
  호출하는 CLI 래퍼).

수집 단계의 도메인 로직은 옆 패키지 `collection/`이 갖는다.
"""
