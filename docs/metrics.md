# `docs/metrics.md` — 서비스 지표(KPI) 측정 API

> **이 문서의 역할/범위**: REQ-F-029(서비스 지표 측정)로 추가된 `/metrics` 라우터의 목적과
> 엔드포인트를 설명한다. 실제 구현은 `src/infra/repositories/metrics_repository.py`(집계
> 쿼리) → `src/api/services/metrics_service.py`(응답 조립) → `src/api/routers/metrics.py`(HTTP
> 계약)로 이어진다 — 레이어 분리 원칙은 `docs/layer-responsibilities.md` 참고.
>
> **최종 갱신**: 2026-09-17

## 왜 필요한가

이 저장소는 백엔드 전용 API 서버다(FE 대시보드는 별도 프로젝트). "서비스 지표(KPI) 측정"은
화면이 아니라 **집계 API 하나**로 충족한다 — `common_activities` 컬렉션 전체를 스냅샷으로 훑어
운영 현황(전체 건수, 카테고리/기간상태/출처별 분포, 2단계 정제 진행률, REQ-F-012 중복 병합 건수)을
숫자로 돌려준다. 시계열 추이나 알림 같은 기능은 범위 밖이다 — 이 API는 "지금 이 순간의 스냅샷"만
제공한다.

## `GET /metrics/summary`

파라미터 없음. `common_activities` 컬렉션 전체를 대상으로 한 스냅샷 집계를 반환한다.

**응답 예시**

```jsonc
{
  "total_activities": 1228,
  "by_category": {"contest": 400, "youth-policy": 300},
  "by_period_status": {"ongoing": 900, "expired": 50},
  "by_source": {"linkareer": 200, "bokjiro": 100},
  "refinement_coverage": {"refined": 800, "not_yet_refined": 428},
  "merged_duplicates": 15
}
```

- `by_category`/`by_period_status`/`by_source`: 각 필드 값별 문서 수(`CommonActivity`의
  `category`/`period_status`/`source` 필드 기준, `src/core/types/persistence/common_activity.py`). 값이
  null인 문서는 제외한다.
- `refinement_coverage`: REQ-F-008~013(2단계 데이터 정제) 진행률. `refinement_confidence`가
  채워진 문서(`refined`)와 아직 정제되지 않은 문서(`not_yet_refined`)로 나눈다.
- `merged_duplicates`: REQ-F-012(교차 출처 자동 병합)로 다른 문서에 흡수된(`merged_into`가
  채워진) 문서 수.

`publish_status`(REQ-F-014 품질 게이트)별 집계는 이 문서 갱신 시점에 `CommonActivity`에 아직
없어 포함하지 않는다 — 해당 필드가 추가되면 이 응답에도 반영을 검토한다.

이 API도 저장소의 다른 API와 동일하게 무인증 공개 API다.
