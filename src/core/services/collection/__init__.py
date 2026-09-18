"""
수집 오케스트레이션 — collector 실행부터 공통 스키마 매핑까지.

- `crawl_runner.py`: collector 생성·실행·저장 오케스트레이션. `scripts/run_collectors.py`(cron)와
  `src/api/services/crawl_job_service.py`(수동 트리거 API)가 같은 함수를 공유한다.
- `schema_mapping.py`: collector 원본 아이템(사이트마다 제각각인 필드명)을 `common_activities`
  공통 스키마로 매핑하는 소스별 함수와 그 등록표(`SOURCE_NORMALIZERS`).

수집 이후 단계(AI 정제)는 옆 패키지 `refinement/`가 갖는다.
"""
