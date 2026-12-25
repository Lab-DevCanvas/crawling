# 검색 조합 명세 — 지금 무엇이 있는가

> 버전: 1.0 · 최종 갱신: 2026-12-25
> 역할/범위: **자동 생성 문서다**(`python scripts/gen_variants_reference.py`). 손으로 고치지
> 않는다 — 조합과 그 설명은 [`pipelines/variants.toml`](../pipelines/variants.toml)이, 질문
> 묶음은 [`pipelines/evaluation_datasets.toml`](../pipelines/evaluation_datasets.toml)이
> 소유한다. 갈아끼우는 **절차**는 [조합 가이드](./rag-variants-guide.md)가 갖는다.

검색은 단계들의 조립이고, 각 단계에 어떤 구현을 쓸지 적은 것이 **조합**이다. 아래 표의 지문은
`<이름>:<해시>` 꼴이며, 이름이 같아도 해시가 다르면 **다른 것이 돈다**(기능 스위치가 끈 단계도
지문을 바꾼다).

## 단계별로 무엇이 다른가

| 단계 | baseline | context-chunking | decision-binary | decision-fragment | decision-interpreter | decision-interpreter-llm | decision-ranked | decision-then-grounded | fields-chunking | keyword-only | scoped | split-chunking | substring-keyword |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 질문 해석 | google | google | google | google | decision_raw | decision_llm | decision_raw | google | google | google | google | google | google |
| 낱말 검색 | activity | activity | activity | activity | activity | activity | catalog | activity | activity | activity | catalog | activity | activity_substring |
| 질문 임베딩 | google | google | google | google | google | google | google | google | google | — | google | google | google |
| 벡터 검색 | search_index | search_index | search_index | search_index | search_index | search_index | search_index | search_index | search_index | — | search_index | search_index | search_index |
| 재정렬 | google | google | google | google | google | google | decision_ranked | google | google | — | google | google | google |
| 관련성 판정 | grounded | grounded | decision_binary | decision_fragment | grounded | grounded | — | decision_then_grounded | grounded | grounded | grounded | grounded | grounded |
| 답 생성 | google | google | google | google | google | google | google | google | google | google | google | google | google |

## 조합마다 무엇을 포기하고 무엇을 얻는가

### baseline

`baseline:9e8f04302ba0`

처음 운영하던 조합. 상위 40건을 먼저 뽑고 조건은 나중에 적용한다. 지난 공고가 자리를 차지해 맞는
공고가 있어도 결과가 비는 일이 잦다. `scoped`와 견줄 기준으로 남긴다.

- 색인: `gemini-embedding-001` 768차원 · 자르는 방식 `char-v1`


### context-chunking

`context-chunking:92d4d037e6da`

조각마다 **그 공고가 무엇인지**(제목·기관·유형)를 앞에 붙여 자른 조합. 조각 하나만 읽으면
어느 공고의 조건인지 알 수 없고, "지원 대상: 만 19~34세" 같은 조각은 수백 공고에서 거의 같은
글이라 벡터 공간에서 서로 가까워진다. 맥락은 **원장에서** 가져오므로 추가 비용이 0이고 청크
ID가 안정된다 — 모델이 맥락을 쓰면 ID가 매번 흔들려 캐시가 통째로 미스가 된다(계획 문서의
열린 항목). 이 조합도 새 세대로 전수 재색인이 필요하다.

- 색인: `gemini-embedding-001` 768차원 · 자르는 방식 `context-v1`


### decision-binary

`decision-binary:be1a7e024e10`

가장 싼 판정 — 후보마다 적합/부적합만 받는다. **원문 대조가 사라진다**: 모델이 고른 구절이
실제로 근거에 있는지 확인할 수 없고, 그래서 환각 방어가 한 겹 적다. 비용·지연의 바닥선을 재는
용도이며, 이 조합이 품질에서 이기더라도 그 대가를 함께 적어야 한다.

- 색인: `gemini-embedding-001` 768차원 · 자르는 방식 `char-v1`


### decision-fragment

`decision-fragment:1fe74f385eae`

관련성 판정을 **분류 모델**이 하는 조합 — 글을 쓰지 않는 모델에게 후보마다 "이 공고를 입증하는
구절 하나"를 고르게 하고, 서버가 그 ID로 원문과 근거를 복원한다. 원문 대조는 그대로 유지되므로
환각 방어가 줄지 않는다. 포기하는 것은 사람에게 보일 **이유 문장**이고, 그것은 생성 단계가 맡는다.
후보 전체를 한 번의 호출로 묻는다 — 비용과 지연의 이득이 거기서 나온다.
`DECISION_ENABLED`와 키가 없으면 **이 조합으로는 `/health`가 실패한다** — 기동 시 조립을
확인하기 때문이다(그래서 그 배포는 되돌아간다). 프로세스는 죽지 않는다.

- 색인: `gemini-embedding-001` 768차원 · 자르는 방식 `char-v1`


### decision-interpreter

`decision-interpreter:71658106992f`

질문 해석을 **분류 모델**이 하는 조합 — 지역·정렬·기간·자격 요구를 고르게 하고,
벡터 질의는 **사용자 문장을 그대로** 쓴다. 생성 모델 호출이 완전히 사라진다(그래서 비용·지연의
이득을 기대하지만 **재 보기 전까지는 기대다**). 포기하는 것은 분명하다: 되묻기, 마감일·금액 같은 수치 조건, 이전 결과 번호,
질의 문장 다듬기. 낱말은 **룰 기반 추출**이 뽑고 모델이 주제어만 남긴다 — 낱말이 비면 검색이
"최신 목록"이 되므로 그 추출이 이 조합의 전제다.

- 색인: `gemini-embedding-001` 768차원 · 자르는 방식 `char-v1`


### decision-interpreter-llm

`decision-interpreter-llm:cf66795ab4fd`

섞은 조합 — 필터는 분류 모델이 고르고, 질의 문장과 낱말은 생성 모델이 만든다. 호출이 둘로
남으므로 비용 이득은 없다. 바꾸는 것은 "열거형을 누가 고르는가"뿐이고, 생성 모델이 유형을
잘못 고르는 일이 있는지를 재는 용도다. 포기하는 것이 없어 정확도 위험이 가장 작을 것으로 **기대한다**(측정 전이다).

- 색인: `gemini-embedding-001` 768차원 · 자르는 방식 `char-v1`


### decision-ranked

`decision-ranked:3cebdb1f88a5`

분류 모델이 **질문을 해석하고 후보를 줄 세우는** 조합. 지역과 주제어를 골라 `scoped`와 같은 방식으로
찾고, 벡터 질의는 사용자 문장을 그대로 쓴다. 찾은 후보 전부(최대 80건)에 "찾는 공고인가"의 확률을
매겨 그 순서로 보여 준다. 생성 모델은 답변 문장에만 쓰이므로, 생성·임베딩 공급자가 멈춰도 낱말로
찾은 후보를 같은 방식으로 줄 세워 보여 준다. 포기하는 것은 되묻기, 마감일·금액 같은 수치 조건,
이전 결과 참조, 공고마다의 원문 구절 대조다. `DECISION_ENABLED`와 키가 있어야 조립된다.

- 색인: `gemini-embedding-001` 768차원 · 자르는 방식 `char-v1`
- 쓰지 않는 단계: 관련성 판정


### decision-then-grounded

`decision-then-grounded:854cb814be60`

두 겹 판정 — 분류 모델이 후보를 걸러내고, 통과한 것만 기존 판정기가 구절·이유를 달아 확인한다.
기존 계약을 그대로 지키면서 생성 모델이 보는 입력량을 줄인다. 대가는 호출이 둘이라는 것이고,
지연이 나빠질 수 있다. 그 맞바꿈이 이득인지는 재 봐야 한다.

- 색인: `gemini-embedding-001` 768차원 · 자르는 방식 `char-v1`


### fields-chunking

`fields-chunking:dc675727e900`

자르는 방식만 바꾼 조합 — 글자 수 대신 **필드·단락 경계**로 자른다. 단계 구현은 `baseline`과 같다.
이 조합으로 색인하려면 **새 세대 이름**이 필요하다(같은 세대로 돌리면 옛 청크가 지워지고,
전략이 다른 벡터는 세대 대조에서 거절된다). 그래서 이 선언은 비교용이다.

- 색인: `gemini-embedding-001` 768차원 · 자르는 방식 `fields-v1`


### keyword-only

`keyword-only:11b0cc9d0cdb`

벡터 검색과 재정렬을 쓰지 않는 조합. 비교의 바닥선으로 둔다 — 벡터·재정렬을 더해서
실제로 나아지는지 확인할 기준이 없으면 "좋아졌다"를 말할 수 없다.

- 쓰지 않는 단계: 질문 임베딩, 벡터 검색, 재정렬


### scoped (운영 기본값)

`scoped:ccd25ddafa39`

지금 운영에서 도는 조합. **조건을 먼저 적용하고 그 안에서 찾는다** — 모집 중인 공고의 목차에서
조건에 맞는 것을 추린 뒤, 낱말 순위(두 글자 조각)와 벡터 순위를 그 안에서만 매긴다. 색인 세대는
`baseline`과 같아 다시 임베딩하지 않는다. 대가는 새 공고가 목차에 최대 10분 늦게 보이는 것이다.

- 색인: `gemini-embedding-001` 768차원 · 자르는 방식 `char-v1`


### split-chunking

`split-chunking:73538d23053c`

구조화 필드와 원문의 명시적 지원 조건을 본문과 분리해 조건만 바뀌면 본문 벡터를 재사용한다.
별도 색인 세대가 필요하다. 본문 문장 안에 섞인 조건은 본문으로 유지한다.

- 색인: `gemini-embedding-001` 768차원 · 자르는 방식 `split-v1`


### substring-keyword

`substring-keyword:f1426b3e2001`

낱말을 맞추는 방식만 바꾼 조합 — 전문 색인 대신 **부분 일치**로 찾는다. 한국어는 조사가 붙어
전문 색인의 토큰과 어긋나는 일이 있다(원문의 "장학금을"과 질의 "장학금"). 대가가 둘이다:
관련도 순위가 없어 최신순이 되므로 순위 합성에 들어가는 신호가 달라지고, 대소문자를 무시하는
정규식은 색인을 타지 못해 질의마다 전체를 훑는다. 그래서 비교용이고 운영 기본값이 아니다.

- 색인: `gemini-embedding-001` 768차원 · 자르는 방식 `char-v1`


## 세대를 새로 만들어야 재는 조합

자르는 방식이 운영 기본값과 다르면 **벡터가 다르다** — 지금 세대에 섞으면 저장된 벡터와
질의 벡터가 같은 공간에 있지 않다. 아래 조합은 먼저 전수 재색인으로 그 세대를 만든 뒤에
재야 한다(절차는 [조합 가이드](./rag-variants-guide.md) §2.5).

- `context-chunking`
- `fields-chunking`
- `split-chunking`


## 무엇으로 재는가 — 질문 묶음

조합을 재는 회차는 질문 묶음을 받는다. 기대 답이 붙은 질문이 없으면 지표를 재지 않고
나란히 놓기만 한다 — **지표 없음은 0점이 아니라 잴 기준이 없었다는 뜻이다.**

| 묶음 | 읽는 방식 | 설명 |
|---|---|---|
| `golden-db` (기본값) | `golden-db` | 작업대에서 사람이 품질로 올린 질문. 초안은 쓰지 않는다 — 아직 아무도 보지 않은 것이다. |
| `sample-labelled` | `jsonl` | 라벨이 붙은 **모양 보기용** 묶음. 외부 데이터셋을 붙일 때 어떤 꼴이어야 하는지를 |
| `search-graded-2026-12` | `jsonl` | 질문 127개와 공고별 등급(0~3). 조합의 순위를 견줄 때 쓴다. 등급은 기계가 매겼고 |

