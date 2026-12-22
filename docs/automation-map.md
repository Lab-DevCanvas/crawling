> 버전: 1.1 · 최종 갱신: 2026-12-22
> 역할/범위: 자동화가 **어디서 시작해 어느 코드를 지나고 무엇이 지키는지** 한 장으로 짚는 지도.
> 각 자동화의 규칙과 값은 여기서 정하지 않는다 — 마지막 칸의 문서가 소유한다.

# 자동화 지도 — 어디서 시작하고 어디를 보면 되는가

## 1. 한눈에

```mermaid
flowchart LR
  C[수집<br/>collect_sources] --> I[색인<br/>index_changes]
  C --> M[발행<br/>publish_marketing → n8n]
  C -. 실패 .-> L[사고 기록]
  I -. 실패 .-> L
  M -. 실패 .-> L
  L --> R[자동 수정<br/>auto_repair]
  R --> P[PR → CI → 배포]
  L --> D[하루 요약<br/>daily_digest]
```

기계는 셋이다. 시각을 정하고 깨우는 일은 `taco-airflow-vm`(Airflow·n8n), 수집·발행·자동 수정의 실제
작업과 공개 API는 `taco-crawling-vm`, 검색과 색인은 `taco-rag-pilot-vm`이 한다. Airflow는 다른 기계에
들어가 정해진 명령 하나로 컨테이너를 띄울 뿐, 작업 코드를 자기 안에서 실행하지 않는다.

## 2. 자동화마다

### 수집과 중복 제거

| | |
|---|---|
| 시작 | `dags/collect_sources.py` — 매일 12:00·18:00(KST) |
| 지나는 코드 | `scripts/run_collectors.py` → `src/core/services/collection/crawl_runner.py` → `src/collectors/` → `src/infra/crawl_storage.py` |
| 중복을 막는 자리 | 저장할 때 `(source, source_native_id)`로 덮어쓰고, 저장 직후 `merge_reposts()`가 다시 올라온 공고를 묶는다(`src/core/services/refinement/dedup.py`) |
| 지키는 시험 | `test_crawl_runner.py` · `test_dedup.py` · `test_linkareer_activity_parsing.py`, 등록 검사 `scripts/check_registration.py` |
| 운영에서 확인 | Airflow의 `collect_sources`에서 소스별 작업의 로그. 저장·병합 수와 품질 문제가 한 줄씩 나온다 |
| 문서 | [수집기 연동](./collector-integration.md) · [중복 병합](./duplicate-merge-plan.md) |

### 재시작과 복구

| 고장 | 되살리는 것 | 지키는 시험 |
|---|---|---|
| 컨테이너가 죽었다 | Docker의 재시작 정책 | `tests/deploy/test_deploy_rehearsal.py` |
| Airflow 구성요소 하나가 죽었다 | `deploy/airflow/run-components.sh`가 전체를 끝내 위로 넘긴다 | `test_orchestrator_components.py` |
| 살아 있는데 멈췄다(Airflow·n8n) | `scripts/watch_orchestrator_machine.py`, 1분마다 | `test_watch_orchestrator_machine.py` |
| 검색 기계의 메모리·디스크 부족 | 되살리지 않고 알린다 — `scripts/watch_rag_machine.py` | `test_failure_alerts_wiring.py` |
| 오케스트레이터 전체가 멈췄다 | `.github/workflows/server-verify.yml`이 하루 한 번 밖에서 보고 이슈를 연다 | `test_verify_deployment_checks.py` |

운영에서 확인: 그 기계에서 `systemctl list-timers 'taco-*'`, `docker ps`. 문서:
[Airflow 운영](./airflow-operations.md) "멈추거나 죽었을 때", 재시도 값은
[오류 처리와 로그](./error-handling-and-logging.md).

### 오류의 자동 수정

| | |
|---|---|
| 시작 | `dags/auto_repair.py` — 10분마다 새 사고가 있는지 본다 |
| 지나는 코드 | 사고 기록 `scripts/orchestration/incidents.py` → 회차 `scripts/repair_round.py` → 판정 `src/core/services/repair/`(분류·진단·울타리·전달·한도) |
| 멈추는 자리 | 울타리(`fences.py`)가 시험·검사·배포 파일의 변경을 거절하고, 한도(`budget.py`)가 횟수를 묶는다. 실패하던 시험이 통과하고 CI가 초록이어야 병합된다. 배포 뒤 검증이 실패하면 되돌린다 |
| 지키는 시험 | `test_repair_*.py` · `test_auto_repair_*.py` |
| 운영에서 확인 | Discord의 자동 수정 보고, 저장소의 자동 수정 PR, Airflow의 `auto_repair` |
| 문서 | [자동 수정 고리](./auto-repair-loop-plan.md) · [안전 경계](./self-healing-plan.md) |

### 마케팅 발행

| | |
|---|---|
| 시작 | `dags/publish_marketing.py` — 수집이 끝나면 n8n을 깨우고, 하루 한 편만 올라간다 |
| 지나는 코드 | `deploy/n8n/marketing-publish.json` → `deploy/n8n/run-round.sh` → `scripts/marketing/run_round.py` → 선정·글 `src/core/services/marketing/` → 카드와 게시 `src/infra/marketing/` |
| 사람이 바꾸는 자리 | `marketing/`의 글 틀·카드 모양·플랫폼 선언 |
| 지키는 시험 | `test_marketing_*.py` · `test_n8n_setup.py` · `test_threads_token_rotation.py` |
| 운영에서 확인 | Discord의 발행 보고에 글 주소가 있다. 회차가 아예 돌지 않은 날은 `scripts/marketing/check_silence.py`가 알린다 |
| 문서 | [마케팅 자동화](./marketing-automation.md) · [n8n](../deploy/n8n/README.md) |

### 오류 추적과 제품 분석

| | |
|---|---|
| 시작 | 공개 API의 요청마다(오류·걸린 시간 10% 표본). 배치는 `scripts/audit_trail.py`를 지난 예외만. 수집 회차가 끝날 때마다 정기 감시 소식 |
| 지나는 코드 | 오류 `src/api/errors/handlers.py` → `src/infra/error_tracking_sentry.py`. 걸린 시간 `src/api/services/request_tracing.py` → 같은 구현. 정기 감시 `dags/collect_sources.py` → `scripts/orchestration/cron_monitor.py`. 사용 `src/api/services/request_analytics.py` → `src/infra/product_analytics_posthog.py` |
| 무엇이 나가는가 | `pipelines/product_events.toml`의 선언, 가리기 `src/shared/pii_mask.py` |
| 지키는 시험 | `test_error_tracking.py` · `test_request_tracing.py` · `test_cron_monitor.py` · `test_product_analytics.py` · `test_product_events.py` · `test_pii_mask.py`, 선언 검사 `scripts/check_product_events.py` |
| 켜는 방법 | 값을 넣고 배포 워크플로를 한 번 실행한다(운영은 켜져 있다) |
| 문서 | [제품 분석](./product-analytics.md) 9절 |

## 3. 고장이 났을 때 따라가는 순서

1. Discord 알림의 제목에서 어느 자동화인지 찾아 위 표로 간다.
2. 알림의 `trace` 값으로 로그를 찾는다. 한 사건의 값은 기계를 넘어도 같다
   ([관측 정책](./observability-policy.md)).
3. 첨부된 역추적을 `scripts/triage_incident.py`에 넘기면 손댈 파일과 돌릴 시험이 나온다.
4. 자동 수정이 이미 맡았는지 PR 목록을 본다.
