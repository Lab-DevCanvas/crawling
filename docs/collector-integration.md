# Collector 연동 표준 — BaseCollector 재사용 + 신규 collector 추가 절차

> **이 문서의 역할/범위**: 기존 `BaseCollector` 패턴(`docs/coding-standards.md` §3에서 처음 정의됨)이
> `src/` 구조로 옮긴 뒤 어떻게 유지되는지, 그리고 이 collector의 결과물이 MongoDB
> (`mongodb-schema.md`)와 어떻게 연결되는지, 신규 collector를 추가할 때 체크리스트를 정의한다.
>
> **작성일**: 2026-08-24 · **최종 갱신**: 2026-08-24 · **버전**: 1.1.0

## 1. BaseCollector 패턴은 그대로다

`src/collectors/base.py`의 `BaseCollector(ABC)`는 `common/base_collector.py`에서 이름만 옮긴
것이고 동작은 바뀌지 않았다. 기존 6개 collector(`bokjiro`, `youthcenter`, `linkareer`, `allcon`,
`campuspick`, `data_go_kr`)는 `import` 경로만 `from src.collectors.base import BaseCollector`로
바뀌었다.

```python
class BokjiroCollector(BaseCollector):
    source = "bokjiro"

    def fetch_today(self) -> list[dict]: ...
    def fetch_all(self) -> list[dict]: ...


if __name__ == "__main__":
    load_dotenv(...)
    BokjiroCollector(service_key=...).run(mode="today")
```

`run()`이 fetch → transform → `res/results_YYYY-MM-DD.json` 저장까지 하는 것은 그대로다 —
collector 계층은 **MongoDB를 모른다.** MongoDB 적재는 collector 바깥(`scripts/run_collectors.py`)에서
일어난다. 이 경계를 지키는 이유: collector를 단독 스크립트로 실행해 결과를 눈으로 확인하는 기존
워크플로(`python src/collectors/.../bokjiro.py`)가 계속 동작해야 하기 때문이다.

## 2. collector 결과 → MongoDB 적재 흐름

```text
BaseCollector.run()
  → res/results_YYYY-MM-DD.json 저장 (기존과 동일, 변경 없음)
  → scripts/run_collectors.py가 반환값(items)을 받아
      → src/common/repositories/raw_repository.py: RawRepository(db, source).upsert_many(items)로
        raw_<source> 컬렉션에 upsert (2026-08-24부터 클래스 기반 — mongodb-schema.md 참고)
      → src/common/normalize.py: source별 정규화 함수로 변환 → common_activities 컬렉션에 upsert
```

정규화 함수는 소스마다 필드명이 다르므로 **소스 하나당 매핑 함수 하나**를 만든다:

```python
# src/common/normalize.py
def _linkareer(item: dict) -> dict:
    return {
        "title": item.get("title"),
        "source": "linkareer",
        "source_native_id": str(item.get("activity_id")),
        "category": "contest",
        "detail_url": item.get("detail_url"),
        "summary": item.get("organization"),
        "period_status": item.get("period_status", "unknown"),
        "period_start": item.get("period_start"),
        "period_end": item.get("period_end"),
        "raw_period_text": item.get("raw_period_text"),
    }

SOURCE_NORMALIZERS: dict[str, Callable[[dict], dict]] = {
    "linkareer": _linkareer,
    # ...
}
```

## 3. 신규 collector 추가 체크리스트

새 사이트(예: 대외활동 소스)를 추가할 때 순서:

1. `src/collectors/<category>/<site>/` 폴더 생성, `<site>.py`에 `<Site>Collector(BaseCollector)`
   작성(`docs/coding-standards.md` §1·§6 네이밍/docstring 규칙 그대로 적용).
2. 필요하면 `src/collectors/period.py`의 `judge_period()`로 기간 판정 필드 5종을 채운다.
3. `src/common/normalize.py`에 `_<site>(item)` 매핑 함수를 추가하고 `SOURCE_NORMALIZERS`에 등록한다.
4. 원본 고유 ID 필드명을 `src/common/repositories/raw_repository.py`의 `RAW_ID_FIELDS`에 등록한다
   (없으면 해시 폴백 자동 적용 — `mongodb-schema.md` "source_native_id를 만들 수 없는 소스" 참고).
5. `scripts/run_collectors.py`의 `_build_collectors()`에 인스턴스 생성 코드를 추가한다(API 키가
   필요하면 bokjiro/youthcenter 예시처럼 존재 여부를 확인 후 조건부로 추가).
6. `.env.example`에 새 환경변수가 있으면 키 이름을 추가한다(`secrets-and-config.md`).
7. `tests/unit/`에 정규화 함수(또는 기간 판정 등 순수 로직) 최소 테스트를 추가한다(`testing.md`).

이 순서를 지키면 API 서버 코드(`src/api/`)는 전혀 건드리지 않고도 새 소스가 `/activities`에서
바로 조회 가능해진다 — `common_activities`가 이미 소스 불문 공통 스키마이기 때문이다.

## 4. 대외활동(공모전 제외) 수집 모듈 (2026-08-24 착수 완료)

원 요청 항목 ①("공모전 제외 대외활동 수집 모듈")은 새 category `"activity"`와 새
`src/collectors/activity/<site>/` 폴더로 구현됐다(Ouroboros interview로 사이트/범위 확정 후 착수).

| collector | source | 방식 | 비고 |
|---|---|---|---|
| `LinkareerActivityCollector` | `linkareer_activity` | SSR(`__NEXT_DATA__`) | 링커리어의 대외활동(activityTypeID=1)/교육(=6)/동아리(=2) 3개 목록을 한 collector가 순회, `sub_category`로 구분 |
| `CampuspickActivityCollector` | `campuspick_activity` | 정적 SSR fallback(`#seo-fallback`) | 기존 `contest/campuspick.py`와 완전히 같은 파싱 패턴(경로만 `/contest`→`/activity`) |
| `AllforyoungCollector` | `allforyoung` | RSC 스트리밍 페이로드(`self.__next_f.push`) | jobkorea.py의 RSC 파싱 패턴 재사용 |

**source 네이밍 규칙**: 같은 사이트에 이미 공모전 collector가 있는 경우(링커리어·캠퍼스픽), 대외활동
collector의 `source`는 `<site>_activity`로 구분한다(`linkareer`≠`linkareer_activity`) — 같은
사이트라도 raw 컬렉션과 dedup 공간을 완전히 분리하기 위함(`mongodb-schema.md` 참고). 새 사이트만
있는 경우(요즘것들)는 그냥 사이트명을 source로 쓴다.

**사전 조사와 실제 구조가 달랐던 항목**(정정 경위 — `docs/coding-standards.md` §6-1 정합성 원칙):
캠퍼스픽은 사전 조사 자료에 "CSR, `api2.campuspick.com` 내부 API 호출 필요(구조 예상)"로 적혀
있었으나, 실제로는 다른 캠퍼스픽 페이지들과 동일하게 `#seo-fallback` 정적 목록이 있어 API 호출이나
headless 브라우저 없이 정적 HTML 파싱만으로 수집 가능함을 확인했다(Chrome 네트워크 탭으로 직접
확인 — `api2.campuspick.com`은 광고 노출 로그만 호출하고 목록 데이터는 이미 SSR로 내려옴). 요즘것들도
사전 조사와 달리 실제 API 엔드포인트 역공학 없이 페이지 HTML(RSC 페이로드)만으로 충분했다.

**신규 collector 추가 시 참고**: 위 3개 collector 모두 §3의 체크리스트를 그대로 따랐고,
`common_activities`(category="activity")에도 정규화 매핑됐다(`src/common/normalize.py`).
`tests/unit/test_activity_collectors.py`, `tests/unit/test_normalize.py`에 최소 테스트가 있다
(`docs/testing.md` 참고).
