"""
도메인 서비스 — 두 갈래의 배치성 도메인 로직을 하위 패키지로 나눠 담는다.

- `collection/`: 수집 오케스트레이션. collector를 실행해 받은 원본 아이템을 저장 Port로 넘기고,
  소스별 필드를 `common_activities` 공통 스키마로 매핑한다.
- `refinement/`: AI 데이터 정제 파이프라인. 이미 저장된 raw+common 문서를 다시 읽어 구조화
  추출·값 정규화·카테고리 분류·자격 구조화·중복 병합·품질 판정을 수행한다.

둘 다 API 서버(`src/api/`)와 배치 스크립트(`scripts/`) 양쪽에서 재사용되고, 저장 기술과 전달
방식을 모른다(`docs/layer-responsibilities.md`). 각 패키지가 무엇을 담는지는 그 `__init__.py`가
소유한다.
"""
