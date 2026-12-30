# `docs/directory-structure.md` 변경 이력

> 대응 문서: [`../docs/directory-structure.md`](../docs/directory-structure.md). 이 파일은 로그다 —
> 현재 디렉토리 트리와 네이밍 규칙은 대응 문서를 본다. 이 파일이 생기기 전의 구조 이전 이력은
> [`migration.md`](./migration.md)에 있다.

## 2026-12-30 — v1.85 포스터 교차 판독 진입점 등록

## 2026-12-29 — v1.84 포스터 보충 진입점

- 수집 후 OCR 재시도 명령을 등록했다.

## 2026-12-25 — v1.83 순위 재채점 도구

- `scripts/score_search_runs.py`를 트리에 더했다.

## 2026-12-25 — v1.82 분류 모델 재정렬 모듈

- `src/core/services/search_rerank_decision.py`를 트리에 더했다.

## 2026-12-23 — v1.81 홈 추천 점수 배치 등록

홈 추천 점수 배치 등록 내용을 반영했다.

## 2026-12-22 — v1.80 공개 캐시 모듈

캐시 계약, 저장 구현과 갱신 진입점을 추가했다.

## 2026-12-21 — v1.79 감시 스크립트와 본문 가리기 모듈

`watch_orchestrator_machine.py`, `pii_mask.py`를 더했다.

## 2026-12-21 — v1.78 탐색 분류 보충 스크립트 등록

기존 공고의 분류를 확인하고 보충하는 진입점을 추가했다.


## 2026-12-20 — v1.77 마케팅 선언 등록

`marketing/` 아래 `selection.toml`을 지우고 `digest.toml`·`cards.toml`을 등록했다.

## 2026-12-18 — v1.76 기간 상태 판정 파일 등록

`src/core/services/activity_period.py`를 트리에 더했다.

## 2026-12-18 — v1.75 상한 감시 파일 등록

`scripts/limit_watch.py`를 트리에 더했다.

## 2026-12-17 — v1.74 오류 추적과 제품 분석 파일 등록

선언 하나, 검사기 하나, 선언을 읽는 모듈 하나를 트리에 더했다.

## 2026-12-17 — v1.73 자동 수정 고리의 새 파일

`delivery.py`, `repair_report.py`, `deploy/repair/prepare.sh`를 추가하고 고리의 설명을 새 동작에 맞췄다.

## 2026-12-17 — v1.72 구조화 필드 보충 명령

`scripts/backfill_structured_fields.py`를 추가하고 청약홈 설명을 고쳤다.

## 2026-12-15 — v1.71 사람인 포스터 보충 명령

- 포스터 미리보기와 본문 보충 스크립트를 등록했다.

## 2026-12-14 — v1.70 사람인 홈페이지 지원 주소 수집

- 공개 모바일 상세의 지원 목적지를 대표 홈페이지와 분리하고 기존 공고 보충 절차를 반영했다.

## 2026-12-14 — v1.69 상세 내용 보충 경로 등록

상세 내용 보충 경로 등록을 반영했다.
## 2026-12-12 — v1.68 고리의 회차가 도는 이미지

`deploy/repair/`를 더했다. 회차 하나가 쓰는 넷(저장소 의존성·pytest·git·gh)이 **어느 자리에도
다 있지 않았다** — 오케스트레이터 컨테이너에는 쓰기 가능한 사본도 pytest도 없고, 수집 기계의
호스트는 해석기가 3.11이라 PEP 695 문법에서 시험 수집이 터지고, 저장소 이미지에는 git·gh가
없다. 저장소 이미지를 밑으로 삼는 이유: 고리가 재는 초록이 **배포될 자리의 초록**이어야 뜻이 있다.

## 2026-12-12 — v1.67 자동 수정 고리의 남은 자리를 등록했다

판정부 세 모듈(`diagnose`·`testgen`·`release`), 회차 진입점(`scripts/repair_round.py`), 배선(`dags/auto_repair.py`). 회차를 `scripts/orchestration/`에 두었다가 옮긴 이유는 `logs/auto-repair-loop-plan.md` v2.6에 있다 — 그 폴더는 `src.*`를 불러올 수 없다.

## 2026-12-12 — v1.66 고장 분류

`src/core/services/repair/classify.py`를 트리에 올렸다. 4xx를 수정 대상에서 빼는 판정이 여기
있다 — 서버가 제대로 거절한 것을 고치려 들면 그 검사를 약화시키게 된다.

## 2026-12-12 — v1.65 고리 회차 원장

`src/core/services/repair/ledger.py`를 트리에 올렸다. 기록이 모자란 회차를 성공으로 받아들이지
않는 판정이 여기 있다 — 기록은 없어도 아무것도 실패하지 않기 때문이다.

## 2026-12-12 — v1.64 자동 수정 고리의 울타리 패키지

`src/core/services/repair/`를 트리에 올렸다. 울타리를 순수 판정으로 떼어 둔 이유: 울타리는
**넘으려 할 때까지 한 번도 확인되지 않는** 코드다. 아무것도 막지 않는 울타리와 제대로 막는
울타리는 평소에 똑같이 보인다 — 둘 다 조용하다.

## 2026-12-12 — v1.63 예외 코드 검사기 등록

`scripts/check_error_codes.py`를 트리에 올렸다. 이 문서에서 수단을 찾는 사람에게 없는 스크립트는
없는 것과 같다.

## 2026-12-12 — v1.62 같은 소스 재게시 병합 스크립트를 등록했다

`scripts/merge_same_source_reposts.py`. 판정은 `refinement/dedup.py`가 소유하고 이 파일은
적용만 한다. 왜 필요한지는
[`logs/duplicate-merge-plan.md`](duplicate-merge-plan.md)가 소유한다.

## 2026-12-12 — v1.61 상세 본문 보충 스크립트를 등록했다

`scripts/backfill_detail_text_summaries.py`. 이미 저장된 공고의 본문을 뒤늦게 받아 요약
자리에 넣는다 — `--limit`으로 나눠 돌리는 것을 전제로 만들었다. 왜 필요한지는
[`logs/limitations.md`](limitations.md)가 소유한다.

## 2026-12-12 — v1.60 청년센터 원문 주소 보충 스크립트를 등록했다

`scripts/backfill_youthcenter_detail_urls.py`. 바깥을 부르지 않는다 — 주소가 정책번호에서
만들어지므로 조회할 것이 없다. 왜 이 보충이 필요한지는
[`logs/limitations.md`](limitations.md)가 소유한다.

## 2026-12-11 — v1.58 새 검사기 둘을 트리에 넣었다

`scripts/check_declared_deps.py`(선언되지 않은 묶음)와 `scripts/check_doc_freshness.py`
(고친 문서가 판 머리말을 함께 올렸는지)를 트리에 적었다. 등록부 관문이 "트리에 없는
스크립트는 그 문서에서 수단을 찾는 사람에게 없는 것"이라며 막았다.

## 2026-12-09 — v1.57 잡코리아 지원 URL 보충 진입점

잡코리아 지원 URL 보충 진입점를 추가했다.

## 2026-12-08 — v1.53 사람인 원문 주소 보충 스크립트를 트리에 적는다

`scripts/backfill_saramin_origin_links.py`를 적었다. 한 번 돌리고 끝나는 종류가 아니라 **나눠
돌릴 수 있는** 스크립트라(요청 1,100회가 든다) 문서에서 수단을 찾는 사람이 반드시 발견해야 한다.

## 2026-12-08 — v1.52 재시도 정책 검사기를 트리에 등록한다

`scripts/check_retry_policy.py`를 트리에 적었다. 문서만 읽는 사람에게 없는 수단으로 남지 않게.

## 2026-12-07 — v1.51 트리에 빠져 있던 최상위 폴더와 낡은 검사기 열거

`marketing/`이 **트리에 없었다.** 책임표에만 있어서 등록 검사가 통과했다 — 그 검사가 문서
어디에든 이름이 있으면 됐기 때문이고, 완전함을 자임하는 것은 트리다. 트리에 넣고, 검사기가
트리에서 찾도록 좁혔다(`scripts/checks/registration.py`). 좁히자마자 이 빠짐이 잡혔다.

진입점 스크립트 **일곱**도 트리에 없었다(골든셋 생성과 RAG 증거 수집, 주소 알림·인증서 재발급,
n8n 설치 등). 문서에서 수단을 찾는 사람에게는 없는 스크립트다 — 적고, 빠지면 CI가 막게 했다.

`scripts/checks/`를 설명하는 줄이 검사기 아홉을 열거하고 있었는데 실제로는 열아홉이다. 열거를
지우고 목록의 소유 문서(`docs/ci-cd.md`)를 가리킨다 — 같은 종류의 낡음이 다시 쌓이지 않는다.

`marketing/` 책임 줄의 `workflows/`는 실재하지 않는 폴더였다. 지우고, 새로 생긴
`hashtags.toml`을 적었다.

## 2026-12-01 — v1.50 마케팅 자동화가 읽는 값을 최상위로 가른다

마케팅 자동화를 더하면서 `marketing/`을 최상위에 뒀다. 코드와 갈라 둔 이유는 사람이 가장 자주
바꾸는 것이 문구여서다 — 코드 안에 두면 문구 한 줄 고치는 일이 서버 재배포가 된다.

플랫폼마다 "지금 올릴 수 있는가"를 선언으로 둔 것도 같은 이유다. 네 곳 중 셋이 앱 심사를
기다리는데, 심사가 끝나는 날 **값 하나를 참으로 바꾸는 것**이 할 일의 전부가 되게 했다.

## 2026-11-22 — v1.49 빠져 있던 스크립트 24개와 공용 관측 폴더

이 문서가 "트리와 책임의 단일 진실"을 자임하는데 `scripts/`의 파일 24개가 트리에 없었다
(`audit_trail.py`·`daily_digest.py`·생성기 셋·검사기 여섯·렌더러 둘 등). 트리에 없는 파일은
"없는 것"이 되므로, 빠진 전부를 더하고 그 상태를 기계가 확인할 수 있게 두었다.

`src/shared/observability/`를 트리와 책임표에 더했다 — 로깅 구성이 `src/api/`에서 그쪽으로
옮겨졌다(배치 컨테이너도 같은 모양을 써야 한다). `src/shared/config/` 아래 `variants.py`도
빠져 있어 함께 더했다.

`dags/`의 "전부 멈춘 상태로 태어난다"와 `cron/`의 "지금 수집을 깨우는 자리"는 전환 전의
모양이었다. 깨어 있는 DAG 목록은 [Airflow 운영](../docs/airflow-operations.md)이 소유하므로
가리키게 했고, `cron/`의 역할은 "되돌릴 때 쓰는 것"으로 통일했다. `pipelines/`가 **기동 시 한
번** 읽힌다는 사실은 이 문서가 소유한다 — 읽는 자리와 캐시를 함께 적었다(루트 `README.md`는
"요청마다"라고 적고 있었고, 그것을 믿으면 선언만 바꾸고 반영됐다고 판단한다).
## 2026-11-22 — v1.48 전수 색인 DAG의 작업 순서

트리의 설명이 없어진 작업(상시 워커 정지·복구)을 가리키고 있었다. 지금 그 DAG는 조합·세대를
받지 않은 회차를 거절한 뒤 전수 색인을 돌린다.

## 2026-11-16 — v1.47 검색 축 모듈 셋과 알림 경로

`core/services`의 축 모듈 셋(자르는 방식·관련성 판정·질문 해석)을 트리에 등록했다. 변형 선언을
"요청마다 읽는다"는 서술을 **기동 시 한 번**으로 고쳤다(캐시가 있다) — 배포 판정 경로에 포함되는
이유는 그대로이므로 이유를 바꿔 적었다. 머지 과정에서 같은 이름이 두 번 적힌 트레이스 모듈 줄을
정리했다(남은 것이 지금 실재하는 구현이다).

## 2026-11-16 — v1.43 검색 실행 기록과 조회 진입점

요청·메시지 식별자로 검색 단계 결과를 연결하는 내부 진단 계약과 해당 문서의 책임 범위를 갱신했다.

## 2026-11-10 — v1.42 벡터 조회 인덱스 생성 명령 등록

- 기존 검색 세대에 HNSW 인덱스를 만드는 배치 진입점을 트리에 추가했다.

## 2026-11-05 — v1.41 관심사 벡터 위치 등록

pipelines의 사전 생성 관심사 벡터 책임을 등록했다.

## 2026-11-02 — v1.40 원자 저장과 저장 재시도 파일 위치

`outcome.py`, `linkareer_detail.py`, `retry.py`, 실패 기록·한도 표시 저장소, `secret_scrub.py`, 일회성 복구 스크립트를 트리에 더했다.

## 2026-11-02 — v1.39 닉네임과 탈퇴 정책 위치

계정 닉네임과 탈퇴 동작 및 동시 저장 방어를 현재 구현에 맞게 문서화했다.

## 2026-11-01 — v1.38 개인 작업공간 계층 등록

로그인한 호출자의 저장·지원 계획·대화 데이터를 분리하고 동시 덮어쓰기 방어와 입력 한도를 문서화했다.

## 2026-10-27 — v1.35 RAG 로그·이미지 보관 정책

RAG 이미지 정리 스크립트와 systemd 서비스·타이머 위치를 등록했다.

## 2026-10-24 — v1.35 새 폴더 셋이 이 문서에 없었다

`dags/`·`pipelines/`·`scripts/orchestration/`이 **이 문서에 한 번도 등장하지 않았다.** 이 문서는
트리와 폴더별 책임의 단일 진실이고, 작업 체크리스트가 "구조가 바뀌었다면 이 문서의 트리와
책임표가 맞는가"를 요구하는데 세 폴더를 더하면서 지키지 않았다.

**그 결과가 맥락 손실이다**: 이 문서만 읽는 사람(새 에이전트, PR 리뷰어, 다른 팀원)은 그 폴더들이
있는 줄도 모른다. 코드에는 있고 문서에는 없는 상태는 "어디에 무엇을 두는가"를 물을 곳이 없게
만든다.

트리에 세 폴더와 그 안의 파일별 역할을 넣고, 책임표에 세 줄을 더했다. 각 줄에 **넣지 않는 것**을
함께 적었다 — 특히 `dags/`에 로직을 두면 어느 검사도 닿지 않는 코드가 된다는 사실과, 그것을 막는
확인이 어디 있는지를 적었다.

`cron/` 줄도 고쳤다. 지금 수집을 깨우는 자리이고 전환이 끝나면 `dags/`가 받는다는 관계가 없으면,
읽는 사람이 둘 중 무엇이 도는지 알 수 없다.

## 2026-10-22 — v1.34 AI 검색 단계 스트리밍

실제 처리 단계와 검증된 최종 결과를 SSE로 전달한다. 전송 수명은 streams 계층이 맡고,
기존 JSON 계약·인증 경로를 유지한다. 취소·단계 순서·오류 코드·내부 오류 비노출을 검증한다.

## 2026-10-18 — v1.33 관련성 판정 도메인 서비스

관련성 정책과 원문 구절 선택 검증을 맡는 도메인 서비스를 트리에 등록했다.

## 2026-10-14 — v1.32 실제 실행 리비전 기준 배포 판정

워크플로 성공 기록 대신 실행 중인 세 컨테이너의 커밋을 비교하도록 보완했다. 누적 코드 변경과 과거 CI를 구분하고 배포 후 실행 커밋과 health를 검증한다.

## 2026-10-11 — v1.24 RAG IP HTTPS 구성

RAG 호스트 HTTPS 설정과 초기 설치 스크립트의 위치·책임을 추가했다.

## 2026-10-11 — v1.30 계정 계층을 **실제로** 트리에 넣고 깨진 줄을 고쳤다

아래 v1.29 항목은 "계정 계층의 Port를 반영"했다고 적었는데, 그 커밋이 이 문서에서 바꾼 것은
**버전 줄 하나뿐이었다.** 트리에는 계정 경로가 하나도 없었다. 로그가 문서보다 넓게 주장하고
있었고, 그 상태는 트리를 직접 들여다보기 전까지 드러나지 않는다 — 경로 실재 검사는 인용된
경로만 보므로 **없는 항목**은 잡지 못한다.

이번에 계정 어휘·정책·Port·인증 어댑터와 이번 단계의 API 표면(인증 폴더, 두 라우터, 두 스키마,
계정 조회 서비스)을 넣었다.

함께 고친 것: `types/` 아래에 정제 AI Port가 그려져 있었고 그 줄 끝에 다른 항목의 주석이 붙어
두 설명이 한 줄에 겹쳐 있었다. v1.27에서 고쳤던 것과 같은 종류의 깨짐이다 — Port를 제자리
(`ports/`)로 옮기고 주석을 각자의 줄로 돌렸다.

## 2026-10-10 — v1.29 계정 계층의 Port를 반영

계정·세션·토큰·제공자 Port 넷이 트리에 없었다. 도메인 타입 폴더와 정책 폴더는 다음 단계에서
내용이 차면 함께 적는다.

(이 항목이 실제로는 반영하지 못한 것을 위 v1.30에서 바로잡았다.)

## 2026-10-10 — v1.23 배포 환경 렌더러 위치 추가

선택 설정 유실을 방지하는 셸 렌더러의 책임과 위치를 등록했다.

## 2026-10-09 — v1.27 트리가 깨진 것을 고쳤다

자체 점검에서 드러났다. 내가 항목을 끼워 넣을 때 들여쓰기를 맞추지 않아 구현 계층의 네 파일이 트리
상에서 상위 폴더의 자식으로 그려졌고, 주석 하나는 다른 줄 끝에 붙어 두 설명이 한 줄에 겹쳤다.
새로 만든 파일 둘도 트리에 없었다. 경로 실재 검사는 인용된 경로만 보므로 트리 모양은 잡지 못한다.

## 2026-10-09 — v1.26 AI 계층 분리 결과 반영

작업 Port/능력 Port 구현과 단계 구성, 공급자 공통 전송이 트리에 없었다.

## 2026-10-09 — v1.25 기능 준비 상태 모듈 반영

`src/shared/config/readiness.py`(기능↔필요 값 선언)와 `scripts/check_env_readiness.py`(진입점),
AI 요청 골든(`tests/fixtures/ai_contract/`)이 트리에 없었다.

## 2026-10-09 — v1.22 검색 필드·중복 처리 범위 갱신

검색 필드 보완과 중복 그룹의 순수 도메인 모듈을 트리에 추가했다.
## 2026-10-08 — v1.21 sdk/tests/ 반영

SDK에 테스트 체계가 없어 배포 판정을 고정할 수 없었다. `node --test`로 도는 테스트를 들이면서
트리에 반영했다. 그 폴더가 **배포 판정만** 담는다는 것을 함께 적었다 — 백엔드 동작 테스트가
그쪽으로 흘러가면 두 군데에 테스트가 생겨 어느 쪽을 봐야 하는지 흐려진다.

## 2026-10-07 — v1.20 원격 main과 RAG 문서 통합

신규 수집기·관계형 저장소·비밀값 중앙 관리와 RAG 구현 문서를 함께 보존했다.

## 2026-10-07 — v1.17 검색 정제 제안 경로 추가

검색 필드 정제 파일럿의 CLI·계약·검증 모듈을 구조 문서에 등록했다.

## 2026-10-06 — v1.16 검색 변경 큐 구조

변경 outbox 계약·저장소·워커·도메인 조정 경로를 추가했다.

## 2026-10-05 — v1.15 GCP RAG Compose 추가

별도 파일럿 VM에 쓰는 Compose 파일의 위치와 역할을 추가했다.

## 2026-10-03 — v1.18 비밀값 저장소 연동 파일 넷 반영

`infisical.py`(로직), `export_infisical_env.py`·`check_infisical_parity.py`(진입점),
`checks/infisical_parity.py`(판정 규칙)가 트리에 없었다. 파일이 들어간 날 트리를 갱신하지 않으면
다음 세션이 "이 폴더에 무엇이 있는가"를 코드에서 다시 읽어야 한다.

## 2026-10-03 — v1.17 주택청약 수집 계층(`src/collectors/housing/`)을 트리에 반영

소스 둘이 들어오면서 `collectors/` 아래 다섯 번째 카테고리 폴더가 생겼다. 청약홈은 목록만 파싱해
단일 파일이고, LH는 목록·상세·중첩 표 파싱에 오케스트레이션까지 책임이 셋을 넘어
`client.py`/`parser.py`/`collector.py` 패키지로 나눴다 — 채용 두 소스와 같은 기준이다.

## 2026-10-01 — v1.14 AI 검색 로컬 구현 반영

AI 검색 구성과 책임·검증 경로를 현재 구현에 맞추었다.


## 2026-10-01 — v1.15 관계형 쓰기 경로의 새 파일 넷 반영

`opportunity_builder.py`(변환), `opportunity_repository.py`(계약), `opportunity_mapper.py`와
`opportunity_repository.py`(구현)가 트리에 없었다. 파일이 들어간 날 트리를 갱신하지 않으면 다음
세션이 "이 폴더에 무엇이 있는가"를 코드에서 다시 읽어야 한다.

## 2026-09-20 — v1.13 `cron/collect_all.sh` 트리 등재, `cron/` 역할 재정의

`cron/`의 역할을 "스케줄 정의"에서 "스케줄 정의 + 수집을 어떤 프로세스 경계에서 돌리는가"로
넓혔다. 새로 생긴 `collect_all.sh`가 후자를 소유한다 — 무엇을 어떻게 수집·저장하는지는 여전히
`scripts/` → `src/core/services/collection/`의 몫이라 경계는 그대로다.

## 2026-09-20 — v1.12 임포트 규칙 서술을 최상위 패키지 기준으로 정정

"항상 `src.` 접두사"가 아니라 "그 모듈이 사는 최상위 패키지 이름부터 적는다"가 실제 규칙이다.
`scripts.`·`tests.` 접두사 임포트가 저장소에 정상적으로 존재하므로 서술을 실제에 맞췄다.

## 2026-09-20 — v1.11 단독 실행 규약의 절 번호 인용 정정

임포트·단독 실행 규칙 절이 단독 실행 규약을 `collector-integration.md` §3으로 인용했으나 그
규약은 §1에 있다(§3은 MongoDB 적재 흐름이다). 저장소의 절 번호 인용을 전수 대조해 같은 유형을
함께 정리했다.

## 2026-09-20 — v1.10 `.claude/`와 신규 스크립트 2종을 트리에 반영

"최종 목표 디렉토리 트리"를 정의한다면서 `.claude/`가 트리에 없었다. 있는 폴더가 트리에 없으면
읽는 사람은 그것이 빠진 것인지 없어야 하는 것인지 알 수 없으므로, 한 줄 추가하되 이 문서 세트의
규칙 적용 범위 밖임을 함께 적었다(폴더별 역할 표에도 같은 근거로 한 행 추가).

`scripts/` 아래에 새로 만든 `check_env_access.py`(환경변수 직접 읽기 검사)와
`dump_fixture.py`(파싱 fixture 갱신용 원문 덤프)도 트리에 넣었다.

## 2026-09-20 — v1.9 collector 모듈 파일명 규칙 추가, `job/res/` 커밋 여부 단서 통일

네이밍 규칙표에 collector 모듈 파일명 규칙이 없어서, 같은 사이트에 두 번째 카테고리 수집기를
추가할 때 파일명을 문서만 보고 정할 수 없었다. 단일 파일 수집기는 파일명이 그 수집기의 `source`명과
같고(`linkareer_activity.py`), 패키지로 쪼갠 수집기는 `client.py`/`parser.py`/`collector.py`로
책임 이름이 고정돼 있다는 두 행을 추가했다. source 네이밍 규칙 자체는
`docs/collector-integration.md` §4가 소유하므로 링크만 건다.

트리의 `src/collectors/job/res/` 행에는 다른 `res/` 행에 있는 "(커밋 안 함)" 단서가 빠져 있어
clone한 사람이 빠진 폴더로 읽을 수 있었다 — 같은 단서를 붙였다. 사이트 폴더 구성 주석도
`{<site>.py, ...}`에서 `{<source>.py, ...}`로 실제와 맞췄다.

상대 임포트 금지 규칙에는 무엇이 그것을 막는지(ruff `TID252`)를 한 줄 덧붙였다.

## 2026-09-20 — v1.8 `res/` 위치·정적 검사기 목록·`generated/` 설명 정정

- 루트 항목 목록에 있던 `res/` 행을 지웠다. 같은 문서의 트리가 적은 대로 `res/`는 collector
  패키지 안(`<모듈 디렉터리>/res/`)에만 생긴다 — `src/collectors/base.py`가 서브클래스가 정의된
  파일의 디렉터리를 기준으로 경로를 만든다. 한 문서가 같은 사실을 두 위치로 적고 있었다.
- collector 트리의 `res/` 설명도 실제 동작(`COLLECTOR_SAVE_LOCAL_JSON=1`일 때만 남고 커밋하지
  않는 디버그 산출물)에 맞췄다.
- `scripts/` 트리에 `check_repo_paths.py`가 빠져 정적 검사기가 3종만 보였다. 한 줄을 채우고
  `checks/` 폴더 설명도 4종을 모두 적도록 고쳤다.
- 폴더 역할표의 `src/shared/generated/` 행이 "현재는 `RawSource` Enum"이라 적고 있었으나 같은
  문서 트리가 이미 두 파일을 나열한다 — `raw_item_schemas.py`를 함께 적었다.

## 2026-09-19 — v1.7 `src/core/services/` 책임표 갱신

- 폴더별 역할 표의 `src/core/services/` 칸이 `crawl_runner.py`/`normalize.py`를 평면 배치로
  적고 있어, `collection/`(수집 오케스트레이션·공통 스키마 매핑)과 `refinement/`(AI 정제
  파이프라인) 두 하위 패키지 구조로 고쳤다.

## 2026-09-19 — v1.6 services 하위 패키지 분리, `src/api/core/` 해체, 루트 `main.py` 삭제

트리에 반영한 구조 변경 셋.

- `src/core/services/`에 12개 파일이 평면으로 있었고 성격이 다른 두 갈래가 섞여 있었다.
  `collection/`(수집 오케스트레이션 — `crawl_runner.py`, `schema_mapping.py`)과
  `refinement/`(AI 정제 파이프라인 10개)로 나눴다. `normalize.py`/`normalization.py`는 한 글자
  차이인데 하는 일이 달라 각각 `collection/schema_mapping.py`,
  `refinement/value_normalization.py`로 개명했다.
- `src/api/core/`가 `src/core/`와 이름이 겹쳐 import 경로를 읽을 때 헷갈렸다. 해체해서
  `correlation.py`는 `src/api/middleware/`로, `logging.py`는 `src/api/logging_setup.py`로 옮겼다.
- 루트 `main.py`는 실행 경로 어디에서도 참조되지 않는 레거시라 삭제했다. `res/`는 collector의
  `COLLECTOR_SAVE_LOCAL_JSON` 디버그 출력 경로로 계속 쓰이므로 설명만 고쳐 남겼다. `sys.path`
  조작이 있는 곳도 `scripts/`뿐이 됐다.

## 2026-09-19 — v1.5 `/health`를 meta 라우터로 분리

`/health`는 `src/api/main.py` 안에 직접 선언돼 있었고 타입 없는 `dict`를 반환했다. 라우터 규칙
검사기는 `src/api/routers/*.py`만 보므로 이 경로는 검사 사각지대였다. 다른 엔드포인트와 같은
구성(`routers/meta.py` + `schemas/meta.py`의 `HealthResponse` + `presenters/meta_presenter.py`)으로
옮겨 규칙 적용 대상 안으로 들여왔고, 트리에 세 파일을 추가했다. `main.py`에는 라우터 등록만
남는다 — 파일 끝에 따로 등록돼 있던 metrics 라우터도 상단 import 블록으로 합쳤다.

## 2026-09-19 — v1.4 트리를 실제 구조와 재대조

최근 분해·추가된 것들이 트리에 반영되지 않아 전수 대조했다.

- `src/api/` 하위 6개 폴더가 dashboard·metrics·source_config 세 도메인을 통째로 빠뜨리고 있었다 —
  routers 3→6, presenters 1→6, responses 2→5, services 3→6, schemas 3→7로 채웠다(`schemas/errors.py`
  포함).
- `scripts/`에 `run_refinement.py`, `reindex_search.py`, `gen_raw_item_schemas.py`, `gcp_deploy.sh`,
  `verify_deployment.py` 5개가 빠져 있어 추가했다.
- `src/core/ports/` 하위 3개 항목의 트리 들여쓰기가 한 단계 어긋나 `src/` 직하로 보이던 것을 고치고,
  `NEW —` 표시를 지웠다.
- `src/shared/generated/`에 `raw_item_schemas.py`를, 루트에 `sdk/`와 `res/`를 추가했다.
- `.github/workflows/ci.yml` 한 줄이 "pytest + mypy"만 한다고 서술하던 것을, 워크플로 4종을 가리키는
  줄로 바꿨다(실제 검사 목록은 `docs/ci-cd.md`가 소유한다).
- 폴더별 역할 표에 `sdk/`·`cron/`·`tests/` 행을 추가했다.
- "예전에 있던 `sys.path.insert(...)` 줄은 전부 제거했다"는 변경 서사를, 지금 어디에 그 줄이
  있고 없는지를 서술하는 현재형 문장으로 바꿨다(`scripts/`와 루트 `main.py`에는 있다).
## 2026-09-18 — v1.3 DB 연결을 `src/infra/db.py`로 이동, 배치용 Port/어댑터 3쌍 추가

`src/api/core/db.py`를 `src/infra/db.py`로 옮겼다 — 배치 스크립트가 `src.api`를 import하지 않게
하기 위함이다. 트리와 폴더별 역할 표에 `core/ports/`의 `crawl_storage.py`·
`activity_refinement_repository.py`·`raw_document_reader.py`와 그 구현체(`src/infra/crawl_storage.py`,
`raw_document_reader.py`)를 추가했다. `src/core/` 행의 "예외: crawl_runner·refinement_runner" 문구도
삭제했다 — 이제 예외가 없다.

## 2026-09-18 — v1.2 `common_activities` repository 분해와 문서 계약 상수 파일 추가

`src/infra/repositories/activity_repository.py` 한 파일이 하던 일을 책임별 파일로 나누면서 트리에
`activity_query_builder.py`, `activity_search_repository.py`, `activity_dto_mapper.py`,
`activity_refinement_writer.py`, `activity_merge_repository.py` 다섯 항목을 추가했다(진입점
`activity_repository.py`는 "아래 모듈을 조합하는 유일한 진입점"으로 설명을 고쳤다).

`src/core/types/persistence/`에는 `schema_versions.py`(스키마/처리 버전)와
`keyword_search.py`(키워드 검색 대상 필드·가중치) 두 파일이 생겨 트리와 폴더 역할표에 반영했다 —
두 값 모두 저장 기술과 무관한 문서 계약이고, 키워드 필드는 텍스트 인덱스 정의
(`src/infra/db.py`)와 검색 쿼리가 함께 읽어야 하므로 infra 밖에 둬야 했다.

네이밍 규칙 표에는 "repository 부속 모듈은 `<domain>_<책임>.py`, 진입점은 `<domain>_repository.py`
그대로" 행을 추가했다. 분해 배경과 레이어 규칙은 [`layer-responsibilities.md`](./layer-responsibilities.md)
같은 날짜 항목 참고.

## 2026-09-18 — `src/api/presenters/`, `src/api/responses/`, `src/api/params/` 추가

`src/api/routers/activities.py`에서 응답 변환·에러 응답 문서화·쿼리 파라미터 선언을 분리하면서 세
폴더를 새로 만들었다(이유는 `logs/layer-responsibilities.md` 같은 날짜 항목). 트리에 세 폴더를
추가하고, 네이밍 규칙 표에 "라우터 부속 모듈은 대응 라우터와 같은 파일명"(`responses/activities.py`,
`params/activities.py`)과 "presenter는 `<domain>_presenter.py`, 함수는 `to_<응답 모델>()`" 두 행을
추가했다.

## 2026-09-18 — `src/shared/config/` 추가, `src/api/core/config.py` 삭제

설정 계층이 `src/api/core/config.py`에서 `src/shared/config/`로 옮겨져 트리와 폴더 역할표를
갱신했다 — `src/api/core/`에는 DB 연결·로깅·상관관계 ID만 남고, `src/shared/`에 `config/` 항목이
생겼다. 배경은 [`secrets-and-config.md`](./secrets-and-config.md) 같은 날짜 항목 참고.

## 2026-09-18 — 루트 도구 설정 파일과 정적 검사 패키지 반영

트리에 `pyproject.toml`(도구 설정 단일 파일), `requirements-dev.txt`, `.pre-commit-config.yaml`,
`scripts/checks/`와 새 검사 진입점 스크립트를 추가했다. `mypy.ini`는 설정이 `pyproject.toml`의
`[tool.mypy]`로 옮겨지면서 삭제돼 트리에서 뺐다.

## 2026-09-18 — v1.1 `src/shared/errors/`·`src/api/errors/`·`src/infra/crawl_runner.py` 반영

예외 계층을 `src/shared/errors/`로 분리하면서(상세는 `logs/exceptions.md`) 트리와 폴더 책임표를
갱신했다:

- `src/api/errors.py`(단일 파일) → `src/api/errors/`(`problem_details.py` + `handlers.py`)
- `src/shared/errors/` 행 신설 — 예외 "정의"는 여기, "HTTP 응답 변환"은 `src/api/errors/`
- `src/core/ports/crawl_runner.py`(CrawlRunnerPort)와 `src/infra/crawl_runner.py`(MongoCrawlRunner)
  추가 — `CrawlJobService`가 MongoDB 핸들을 직접 들고 있던 것을 port 뒤로 숨겼다. `src/infra/`가
  더 이상 `repositories/` 하나만 담지 않게 되어 책임표 행도 `src/infra/` 기준으로 넓혔다.

## 2026-09-18 — v1.2 collector 계층 트리 갱신, `sys.path` 규칙 교체

`src/collectors/`에 `http.py`(공통 헤더·요청 정책), `constants.py`(고정 상수), `factory.py`
(collector 조립), `cli.py`(단독 실행 공통 본문)가 생겼고, `job/saramin.py`·`job/jobkorea.py`가
소스별 패키지(client/parser/classification/collector)로 분해되면서 각 collector 폴더에
`__main__.py`가 추가됐다. 트리를 그에 맞게 갱신했다.

"`sys.path` 규칙" 절은 "임포트·단독 실행 규칙"으로 교체했다 — collector를 `python -m
src.collectors.<category>.<site>`로 실행하게 되면서 모듈 상단의 `sys.path.insert(...)`가 전부
제거됐기 때문이다. 절대 임포트(`src.` 접두사) 규칙 자체는 그대로다. 배경은
[`collector-integration.md`](./collector-integration.md) 같은 날짜 항목 참고.

## 2026-09-18 — v1.3 트리 루트 표기 수정

전체 트리의 최상단이 상위 경로를 포함한 표기였던 것을 `<저장소 루트>/`로 바꿨다 — clone하면 저장소 루트가 곧 그 자리다.

