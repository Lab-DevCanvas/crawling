# 운영 대시보드 API (`/dashboard`)

> **이 문서의 역할/범위**: REQ-F-026 "소스별 상태를 한눈에 보는 운영 대시보드"를 구현하는
> `GET /dashboard/sources` 엔드포인트의 목적, 응답 구조, 각 필드의 계산 근거를 서술한다. 이
> 저장소는 백엔드 전용이라(프론트엔드는 별도 프로젝트) "대시보드"는 화면이 아니라 이 집계 API를
> 뜻한다 — 프론트가 이 응답을 받아 화면을 그린다. 라우터/서비스/레포지토리 코드 자체의 세부
> 구현은 각 파일의 docstring을 본다.
>
> **최종 갱신**: 2026-09-17

## 왜 필요한가

`/source-configs`(소스 등록·활성화), `/raw/{source}`(원본 수집 결과), `/crawl-jobs`(수동 크롤링
작업 이력)는 각각 소스 하나 또는 작업 하나 단위로만 조회된다. 운영자가 "지금 11개 소스가 각각
잘 돌고 있는지"를 보려면 이 세 API를 소스 수만큼 반복 호출해야 했다 — 이 갭을 메우는 게
`GET /dashboard/sources` 하나다.

## 엔드포인트

### `GET /dashboard/sources`

인증 없음(`/crawl-jobs`, `/source-configs`와 동일 원칙 — 데모/내부용, 추후 별도 처리 예정). 조회
전용(GET)이라 부작용도 없다.

`src/common/source_registry.py`의 `SOURCE_REGISTRY`에 등록된 전체 소스(이름순)를 순회하며, 각
소스마다 아래 필드를 계산해 반환한다.

| 필드 | 계산 근거 |
|---|---|
| `source` | `SOURCE_REGISTRY` 키 |
| `enabled` | `SourceConfigRepository.is_enabled(source)` — `source_configs`에 레코드가 없으면 `true`(REQ-F-001 기존 원칙: 이 컬렉션 도입 이전부터 운영 중이던 소스가 갑자기 멈추면 안 됨) |
| `policy_status` | `source_configs`에 레코드가 있으면 그 `policy_status`, 없으면 `null` |
| `raw_count` | `raw_<source>` 컬렉션 문서 수 |
| `common_count` | `common_activities`에서 `source`가 이 소스인 문서 수(병합되어 숨겨진 복제본도 포함 — "정제 파이프라인까지 실제로 도달한 건수"를 보는 운영 지표라서 `include_merged=True`로 센다) |
| `last_collected_at` | `raw_<source>`에서 `last_seen_at` 최댓값(문서가 없으면 `null`) |
| `last_crawl_job_status` | `crawl_jobs`에서 `source`가 이 소스명이거나 `"all"`(전체 소스 실행)인 문서 중 `created_at`이 가장 최근인 것의 `status`(없으면 `null`) |

### 응답 예시

```jsonc
{
  "sources": [
    {
      "source": "linkareer",
      "enabled": true,
      "policy_status": "APPROVED",
      "raw_count": 234,
      "common_count": 230,
      "last_collected_at": "2026-09-17T09:00:00Z",
      "last_crawl_job_status": "completed"
    },
    {
      "source": "bokjiro",
      "enabled": true,
      "policy_status": null,
      "raw_count": 0,
      "common_count": 0,
      "last_collected_at": null,
      "last_crawl_job_status": null
    }
  ]
}
```

## 구현 위치

- `src/common/repositories/dashboard_repository.py` — 집계 계산(`SourceConfigRepository`/
  `RawRepository`/`ActivityRepository`를 조합하고, 두 리포지토리가 아직 안 주는 값(raw 최신
  수집 시각, 소스별 최근 crawl job 상태)만 `crawl_jobs`/`raw_<source>`에 가볍게 직접 쿼리한다).
- `src/api/services/dashboard_service.py` — `SOURCE_REGISTRY` 순회 순서 결정.
- `src/api/routers/dashboard.py` — HTTP 계약(`GET /dashboard/sources`).
- `src/api/deps.py` — `get_dashboard_repository`/`get_dashboard_service` provider.
