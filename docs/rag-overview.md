> 버전: 1.6 · 최종 갱신: 2026-12-25
> 역할/범위: RAG 작업 전체를 읽기 위한 통합 안내서다. **지금 어떤 조합이 돌고 있고 모듈을 어떻게
> 갈아끼우며, 품질을 무엇으로 재고 그 정답집이 어디에 쌓이는지**를 여기서 출발해 찾는다. 세부 동작은
> 소유 문서에 연결하고, 실행 이력은 [누적 작업 기록](../logs/rag-delivery.md), 향후 작업은
> [후속 계획](./rag-roadmap.md)에 둔다.

# RAG 구현·운영 문서 안내

## 제품 범위

사용자가 상황과 조건을 말하면 공고를 추천하고, 선택한 공고를 비교하며 지원 준비 행동을 제안한다.
검색 결과에는 공고 카드, 설명, 근거와 출처, 확인 시각이 함께 제공된다. 지원 가능 여부가 불명확하면
확정하지 않는다. 현재 구현 계약과 오류 동작의 단일 기준은 [AI 검색](./ai-search.md)이다.

## 전체 흐름

```mermaid
flowchart TD
  Crawl[수집·원장 변경] --> Mongo[MongoDB 공고·원문]
  Crawl --> Queue[트랜잭션 변경 큐]
  Queue --> Round[증분 색인 회차 · 수집 회차에 매달려 돈다]
  Mongo --> Round
  Round --> Embedding[Gemini 임베딩]
  Embedding --> Vector[PostgreSQL pgvector]
  Client[검색 화면 / 서버 프록시] --> API[AI 검색 API]
  API --> Keyword[키워드 검색]
  Keyword --> Mongo
  API --> Vector
  API --> Check[원장 재조회·필터·중복 처리·관련성 검사]
  Check --> Generate[Gemini 설명·비교·계획]
  Generate --> Verify[인용·대상·최신성·날짜 검증]
  Verify --> Client
```

검색 원장과 벡터 저장소는 역할이 다르다. 원장이 공고의 최신 상태를 소유하고 벡터는 검색 후보를
찾는다. 크롤러는 저장과 변경 큐 기록을 마친 뒤 종료하며, 외부 임베딩 호출은 **색인 회차**가
수행한다 — 상시 워커는 없고, 수집 회차에 매달린 오케스트레이터 회차가 그 일을 깨운다
([Airflow 운영](./airflow-operations.md)).
구체적 트랜잭션·재시도·잠금·사용량 예약은 [AI 검색의 색인 절](./ai-search.md#크롤링-연동-증분-색인)에 있다.

## 모듈 현황 — 지금 무엇이 돌고 있나

검색은 **축 일곱 개 + 색인 축 둘**로 쪼개져 있고, 그 조합에 이름을 붙여 선언에 적는다. 선언의
단일 출처는 `pipelines/variants.toml`이고, 축별 선택지의 전체 표는
[조합 레퍼런스](./rag-variants-reference.md)가 **자동 생성**으로 들고 있다.

운영이 쓰는 조합은 **`scoped`** 하나다(선언의 `default`). 축별로:

| 축 | `scoped`의 값 | 바꿀 수 있나 |
|---|---|---|
| 질의 해석 `query_interpreter` | `google` | 예 — `decision_raw`·`decision_llm` 선택지 있음 |
| 키워드 검색 `keyword_retriever` | `catalog` | 예 — `activity`·`activity_substring`. `catalog`만 벡터 검색의 범위까지 함께 좁힌다 |
| 임베딩 `embedding` | `google` | 예 — `none`(키워드만 쓰는 조합) |
| 벡터 검색 `vector_retriever` | `search_index` | 예 — `none` |
| 적합성 판정 `relevance` | `grounded` | 예 — `decision_fragment`·`decision_binary`·`decision_then_grounded` |
| 재순위 `reranker` | `google` | 예 — `decision_ranked`·`none` |
| 생성 `generator` | `google` | — |
| 색인 모델·차원 | `gemini-embedding-001` / 768 | 예 — 바꾸면 **세대를 새로 만들어야** 한다 |
| 자르기 `chunker` | `char-v1` | 예 — `fields-v1`·`context-v1` |

선언에 이름이 붙어 있는 조합은 여럿이다(`scoped`, `baseline`, `keyword-only`, `fields-chunking`,
`substring-keyword`, `decision-ranked`, `decision-fragment`, `decision-binary`, `decision-then-grounded`,
`decision-interpreter`, `decision-interpreter-llm`, `context-chunking`, `split-chunking`). **이 목록과 축별 값의
소유자는 선언 파일이다** — 위 표는 길잡이이고, 정확한 값은 선언과 자동 생성 레퍼런스를 본다.

## 모듈을 갈아끼우는 법 — 세 갈래

절차의 소유 문서는 [조합 가이드](./rag-variants-guide.md)다. 여기서는 **어느 갈래인지 고르는
것**만 돕는다.

| 하려는 일 | 갈래 | 요점 |
|---|---|---|
| 이미 선언에 있는 조합으로 바꾸기 | 설정만 바꾸는 사람 | 환경값 하나(`SEARCH_VARIANT`)를 바꾸고 기계를 다시 띄운다. **자르기나 차원이 다른 조합이면 세대부터 만들어야** 한다 — 옛 세대의 벡터와 새 조합을 섞으면 결과가 조용히 틀린다 |
| 두 조합을 **재서** 고르기 | 오케스트레이터 회차 | `evaluate_variants` DAG를 한 회차 돌린다. 한 회차에 한 조합이고, 결과가 나오는 곳은 셋이다(회차 문서·원장·알림) |
| 축에 **새 선택지**를 더하기 | 저장소를 다루는 사람 / 에이전트 | 어댑터를 더하고 선언에 이름을 적는다. 층마다 거절되는 자리가 달라, 그 표를 가이드가 들고 있다 |

되돌리는 방법도 같은 문서가 소유한다 — 환경값을 되돌리고 기계를 다시 띄우면 끝이고, 세대를
바꿨다면 옛 세대를 가리키게 되돌린다.

## 품질을 무엇으로 재나 — 그리고 정답집은 어디 있나

재는 방식의 설계는 [평가 설계](./evaluation-design.md), 지표 선언은
`pipelines/evaluation_metrics.toml`(표는 [평가 레퍼런스](./evaluation-reference.md)가 자동
생성으로 들고 있다), 사람이 정답을 매기는 화면은 [작업대 안내](./workbench-guide.md)가 소유한다.

**정답집(골든셋)이 쌓이는 자리 — MongoDB 컬렉션 넷**

| 컬렉션 | 무엇이 들어가나 | 누가 넣나 |
|---|---|---|
| `evaluation_questions` | 평가 질문과 그 상태(초안·승인·폐기) | 사람(작업대) |
| `evaluation_candidates` | 질문마다 판정 대상이 될 후보 공고 | 기계(`build_golden_set` 회차) |
| `evaluation_item_labels` | 후보에 붙은 **기계 라벨** | 기계 |
| `evaluation_judgements` | **사람의 적합/부적합 판정** — 지표가 실제로 읽는 유일한 입력 | 사람(작업대) |

**후보와 기계 라벨은 지표의 입력이 아니다.** 사람의 판정만 읽는다 — 기계가 매긴 라벨로 기계를
재면 그 지표는 "모델이 자기 자신과 얼마나 닮았나"를 말할 뿐이다.

**현재 현황 (2026-12-08 측정)**

| 항목 | 수 |
|---|---|
| 질문 | 61건 — 승인 52 · 초안 4 · 폐기 5 |
| 후보 | 710건 |
| 기계 라벨 | 596건 |
| **사람의 판정** | **4건 — 그 넷은 전부 기능 검증 때 남은 시험 데이터다**(`judged_by`가 `deploy-check`·`ui-check-2`·`verify-a`·`verify-b`) |
| 지표 회차 | 0회 |
| 조합 비교 회차 | 0회 |

즉 **질문·후보·라벨까지는 섰고, 실제로 지표를 세울 판정이 비어 있다.** 관문이 서지 않는 것은
고장이 아니라 **표본 요구가 미달인 상태를 정직하게 말하는 것**이다 — 지표마다 최소 표본이
선언에 적혀 있고(대개 20~100), 그 수를 채우기 전에는 판정을 내리지 않는다. 다음 할 일은 코드가
아니라 **작업대에서 판정을 쌓는 일**이고, 시험 판정 4건은 첫 실제 회차의 숫자를 흐리므로 지우는
것이 낫다.

## Airflow로 돌려 보는 법

RAG 관련 DAG는 넷이고 **전부 멈춤 상태로 둔다** — 돈이 드는 회차라 사람이 눌러서 돌린다.
일정·메모리·멈춤 상태의 소유 문서는 [Airflow 운영](./airflow-operations.md)이다.

| DAG | 무엇을 하나 |
|---|---|
| `build_golden_set` | 질문마다 후보를 모아 원장에 쌓는다(사람이 판정할 거리를 만든다) |
| `gather_rag_evidence` | 지표가 읽을 증거를 모은다 |
| `evaluate_rag_suite` | 위 둘을 이어 돌리고 판정까지 간다 |
| `evaluate_variants` | **두 조합을 재서 견준다** — 한 회차에 한 조합 |

각 회차가 쓰는 조합·세대·예산을 어떻게 넘기고, 비밀값을 넘기지 않는 이유는
[Airflow 운영](./airflow-operations.md)의 "한 회차만 다른 조합으로" 절이 소유한다.

## 주제별 확인 위치

| 주제 | 소유 문서 |
|---|---|
| 최초 목표·설계 선택·API 의도 | [RAG 설계](./rag-design-plan.md) — 미확정 제안과 현재 구현을 구별 |
| 추천·비교·계획, 후속 대상 해석, 최신성·인용 검사 | [현재 구현](./ai-search.md) |
| 원문 필드 보완·연령 처리·추천 중복 그룹 | [검색 필드와 중복 처리](./ai-search.md#원문-필드-보완과-추천-중복-제거) |
| **조합을 갈아끼우는 절차** — 지금 어떤 조합이 있고 어떻게 바꾸고 되돌리는가, 어느 층에서 거절되는가 | [조합 가이드](./rag-variants-guide.md) |
| 그 구조를 **왜 그렇게** 지었는가, 축을 하나 더하는 절차, 남은 단계 | [조합 설계](./rag-variants-plan.md) |
| 실제 90건의 키워드·벡터·혼합 비교 | [검색 비교 보고서](./rag-search-comparison.md) |
| 운영 공고 30문항 품질 진단 | [품질 평가](./rag-quality-evaluation.md) |
| 서버 호출 구조·통합 판단·디스크 보존 정책·자동 정리·배포 | [GCP 배포](./deployment-gcp.md) |
| 환경변수와 비밀값 | [설정 관리](./secrets-and-config.md) |
| 공개 API 요청·응답 | [자동 생성 API 문서](./api-reference.md) |
| SDK 생성·배포 | [SDK](./sdk.md) |
| 현재 부족한 기능과 운영 제약 | [제약 목록](./limitations.md) |
| 지원 계획·Sentry·비용·인증·외부 공개 순서 | [후속 개발 계획](./rag-roadmap.md) |
| 디스크 부족 원인·단계별 해결 결과·자동 정리 설치 검증 | [배포 이력](../logs/deployment-gcp.md) |
| 구현부터 배포·실제 화면 검증까지 작업 기록 | [누적 작업 기록](../logs/rag-delivery.md) |

## 읽을 때 구분할 상태

- 합성 예제, 실제 API 표본, 운영 원장 직접 색인은 서로 다른 데이터 단계다. 과거 표본 수나
  전수 색인 수는 검증 당시 기록이며 현재 실시간 공고 수를 뜻하지 않는다.
- 코드·모킹 테스트 통과, 실제 공급자 호출 성공, 화면 검증, 서버 배포는 서로 다른 검증이다.
  테스트 통과를 모든 질문에 대한 검색 품질 보장으로 해석하지 않는다.
- 키워드+벡터 혼합 검색과 선택적 Ranking API는 별개다. Ranking 인증 없이도 혼합 검색은 동작한다.
- 모델이 제안한 준비 행동과 공식 신청 절차를 구분한다. 개인 일정 저장·외부 캘린더 동기화는
  후속 계획의 범위이며 현재 완료 기능이 아니다.
- 백엔드 정식 배포와 프론트 외부 공개는 별개다. 사용자 도메인·로그인·호스팅·Sentry 조직은
  미정이며 현재 후속 계획은 이 결정을 요구하는 지점을 표시한다.
