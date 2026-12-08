> 버전: 1.0 · 최종 갱신: 2026-12-08
> 역할/범위: **자동 마케팅의 현재 형태**를 소유한다 — 지금 지원하는 플랫폼과 상태, 플랫폼별
> 틀과 바꾸는 방법, 소재를 고르는 로직, 회차가 도는 경로, n8n이 무엇이고 무엇이 아닌지,
> 그리고 늘리거나 되돌리는 절차. 왜 그렇게 설계했는지와 선언의 세부는
> [`../marketing/README.md`](../marketing/README.md)가, DAG가 도는 일정과 메모리 예산은
> [Airflow 운영](./airflow-operations.md)이, 기계와 포트 사실은
> [배포 구성](./deployment-gcp.md)이 소유한다.

# 자동 마케팅 (Airflow + n8n)

## 이 문서를 기계가 읽을 때

| 알고 싶은 것 | 어디를 보나 | 누가 그 값을 소유하나 |
|---|---|---|
| 지금 어느 플랫폼에 올릴 수 있나 | 아래 [플랫폼 현황](#플랫폼-현황) 표 | `marketing/platforms.toml` — 표와의 일치를 `tests/unit/test_marketing_docs.py`가 지킨다 |
| 글 끝에 붙는 꼬리말 | `marketing/hashtags.toml` | 같은 파일. 분야 누락은 `scripts/check_registration.py`가 막는다 |
| 그날 무엇을 쓰나 | `marketing/selection.toml` | 같은 파일 |
| 플랫폼별 글 틀 | `marketing/templates/<플랫폼>.md` | 같은 파일. 자리표시자 목록은 `src/core/services/marketing/composing.py`의 `PLACEHOLDERS` |
| 회차 진입점 | `scripts/marketing/run_round.py` | 같은 파일 |
| 올리는 구현 | `src/infra/marketing/publishers.py` | 같은 파일 |
| 회차를 깨우는 자리 | `dags/publish_marketing.py` | 일정은 [Airflow 운영](./airflow-operations.md) |

**선언이 코드 밖에 있는 이유**: 사람이 가장 자주 바꾸는 것이 문구다. 코드 안에 두면 문구 한 줄을
고치는 일이 코드 수정이 된다. 단, 아래 [틀을 바꾸는 방법](#틀을-바꾸는-방법)에 적힌 대로 **배포는
여전히 필요하다** — 틀은 이미지에 실려 기계로 간다.

## 누가 회차를 돌리나 — n8n은 돌리지 않는다

| | 하는 일 |
|---|---|
| **Airflow** `publish_marketing` | **회차를 돈다.** 수집 회차(`collection_round_recorded` 자산)가 끝나면 깨어나, 수집 기계에서 컨테이너 하나를 띄워 `scripts/marketing/run_round.py`를 실행한다 |
| **n8n** (`taco-n8n`) | **사람의 작업대다.** 회차를 돌리지 않는다 — 플랫폼 연결 시험, 손으로 한 건 올려 보기, 워크플로 실험에 쓴다. 지금 이 저장소에 커밋된 워크플로는 없다(워크플로는 그 기계의 `/opt/taco-n8n` 볼륨에 남는다) |

n8n 화면은 **평문 HTTP로 바깥에 열려 있고 울타리가 자기 로그인뿐**이다. 포트와 그 대가, 그리고
**소유자 계정을 먼저 만들어야 하는 이유**는 [배포 구성](./deployment-gcp.md)의 `같은 기계의 n8n`
절이 소유한다.

## 플랫폼 현황

<!-- 이 표는 marketing/platforms.toml을 따라간다. 선언을 고치면 이 표도 고쳐야 하고,
     어긋나면 tests/unit/test_marketing_docs.py가 막는다. -->

| 플랫폼 | 지금 올리나 | 막는 것 | 글자 상한 | 회차당 | 선호 분야 | 월 상한 |
|---|---|---|---|---|---|---|
| Threads | 아니오 | 앱 심사 대기 | 500 | 1 | contest, activity | 없음 |
| Instagram | 아니오 | 전문 계정 전환 + 앱 심사 대기 | 2200 | 1 | contest, activity | 없음 |
| LinkedIn | 아니오 | 표준 등급 승인 대기 | 3000 | 1 | job, youth-policy, government-policy | 없음 |
| X | **예** | — | 280 | 1 | contest, activity, job | 30건 |

`publish_ready`가 거짓이면 **글은 만들고 올리지는 않는다** — 만든 글은 알림으로 나간다. 심사가
끝나는 날 할 일은 선언의 그 값을 참으로 바꾸는 것 하나다.

X만 미리 켜 둔 이유: X는 심사가 아니라 **비용** 문제라, 키가 비밀값 저장소에 들어오는 순간 올릴 수
있다. 키가 없으면 회차가 그 플랫폼을 건너뛰고 알리므로 켜 두어도 키 없이 돈이 나가지 않고, 비용은
월 상한이 막는다. **이번 달 게시 수를 세지 못하면 올리지 않는다** — 모르는 채로 올리는 쪽이 비싸다.

## 플랫폼별 틀

틀이 쓸 수 있는 자리는 여섯뿐이다 — `slot_title` · `title` · `summary_line` · `deadline` · `link` ·
`hashtags`. 그 밖의 이름을 쓰면 **채우지 않고 거절한다**: 조용히 빈칸으로 두면 `{{ }}`가 그대로
올라간다.

| 틀 | 모양의 근거 |
|---|---|
| `templates/threads.md` | 짧고 말을 거는 투. 각 조각을 한 줄씩 띄운다 |
| `templates/instagram.md` | **첫 두 줄만 펼쳐 보인다** — `slot_title · title`을 한 줄로 붙여 맨 앞에 둔다. 해시태그는 끝에 모은다. 이미지는 만들지 않는다(별도 호출이라 비용이 붙는다) |
| `templates/linkedin.md` | 독자가 긴 글을 읽는다 — 맥락을 한 줄 더 준다. "지원 마감:" / "자세히 보기:" 존댓말 라벨, 반말·과한 이모지 금지 |
| `templates/x.md` | 280자가 빠듯해 **요약 한 줄과 마감만** 싣고, `link`와 `hashtags`를 한 줄에 붙인다 |

### 글자 상한을 지키는 방식

상한을 넘으면 **뒤에서 자르지 않는다** — 뒤에는 링크와 마감이 있어 자르면 정작 필요한 것이
사라진다. 넘친 만큼에 말줄임표 한 자를 더해 **요약 줄부터** 한 번에 줄인다. 요약을 지워도 넘치면
그 글을 거절하고 회차 보고에 적는다(틀의 고정 문구가 길다는 뜻이라, 사람이 틀을 고칠 일이다).

### 틀을 바꾸는 방법

1. `marketing/templates/<플랫폼>.md`를 고친다. **자리표시자는 위 여섯 개 안에서만** 쓴다.
2. `python -m pytest tests/unit/test_marketing_round.py tests/unit/test_marketing_docs.py -q`
3. 시험 실행으로 눈으로 확인한다: `python scripts/marketing/run_round.py --dry-run --platform <플랫폼>`
   (원장에 닿는 비밀값이 있는 기계에서 돌린다. 올리지 않고 글만 만들어 화면에 적는다.)
4. **머지하고 배포한다.** 틀은 컨테이너에 마운트되지 않고 **이미지에 실려** 기계로 간다
   (`dags/publish_marketing.py`의 `ContainerSpec`에 마운트가 없다). 배포 판정 경로에 `marketing/`이
   들어 있어, 이 폴더만 고친 변경도 배포가 돈다.

꼬리말만 바꾸는 경우도 같다 — `marketing/hashtags.toml`을 고치고 배포한다. 분야 이름을 빠뜨리면
검사기가 막는다(빠진 분야는 조용히 기본 꼬리말로 떨어지므로 아무것도 실패하지 않기 때문이다).

## 그날 무엇을 쓰나 — 자리 셋

| 자리 | 고르는 기준 | 누가 고르나 |
|---|---|---|
| 오늘 새로 들어온 것 | 이번 회차에 처음 수집된 것 중 마감이 **가장 늦게** 남은 것 | 기계 |
| 마감이 다가오는 것 | 마감이 **3~14일** 안인 것 중 가장 가까운 것 | 기계 |
| 에이전트가 고른 것 | 앞 두 자리가 쓰지 않은 풀(최대 25건)에서 **글로 적힌 기준 넷을 위에서부터** 적용 | 모델 |

자리가 셋인 이유: 한 자리만 두면 매일 같은 종류의 글이 나가고, 그러면 읽는 사람이 금세 지나친다.
기계가 고르는 두 자리도 **그 플랫폼의 `prefers` 안에서** 먼저 걸러진다 — 거치지 않으면 "마감이
가장 가까운 것"이 곧 "그 채널과 상관 없는 것"이 된다.

**가중치를 숫자로 적지 않은 이유**: 조회수도 반응도 원장에 없어 맞춰 볼 대상이 없다. 그래서 세
번째 자리는 모델에게 **글로 쓰인 기준**을 주고 고르게 한다. 바꾸고 싶으면
`marketing/selection.toml`의 그 글을 고친다.

## 한 회차가 하는 일

1. **선언을 먼저 거절한다** — 선언에 없는 플랫폼이나 올리는 구현이 없는 플랫폼이면 원장을 읽기
   전에 종료 코드 2로 끝낸다. 원장을 먼저 읽으면 공고가 빈 날 선언 오류가 "쓸 공고가 없다"로 덮여
   손댈 곳이 엉뚱하게 가리켜진다.
2. 원장에서 **최근 사흘 창**(`MARKETING_LOOKBACK_DAYS`)의 공고를 읽는다. 비면 **왜 비었는지**
   적는다 — 마지막 수집 시각을 함께 적어, 수집이 멈춘 것인지 창이 좁은 것인지 구별한다.
3. 플랫폼마다: 자리 셋으로 소재를 고르고 → 요약 한 줄을 모델에게 맡기고(모델이 없거나 실패하면
   **원문 요약을 그대로** 쓴다. 비우면 글에 구멍이 생긴 채 올라간다) → 틀을 채우고 → 올릴 수 있는
   상태인지 보고 → 월 상한을 보고 → 올린다.
4. 올라간 글을 원장에 남긴다. **남기지 못해도 회차를 깨뜨리지 않는다**(글은 이미 바깥에 있고, 거기서
   죽으면 나머지 플랫폼이 돌지 못하고 알림도 가지 않는다) — 대신 "상한 계수가 늦는다"고 적는다.
5. 회차 보고를 마케팅 전용 Discord 채널로 보낸다(`MARKETING_DISCORD_WEBHOOK_URL`이 비면 조용히
   넘어간다 — 로컬과 CI가 그 상태다).

### 종료 코드 — 올리지 못한 것은 실패가 아니다

| 코드 | 뜻 | 손댈 곳 |
|---|---|---|
| 0 | 글을 한 편 이상 만들었다(올리지 못한 플랫폼이 있어도 0) | 없음 |
| 1 | 쓸 공고가 없거나 글을 한 편도 만들지 못했다 | 수집이 멈췄는지, 창이 좁은지, 틀이 깨졌는지 |
| 2 | **선언이 틀렸다** — 선언에 없는 플랫폼을 불렀다 | `marketing/platforms.toml` 또는 회차에 넘긴 값 |

넷 중 하나만 올라가는 것이 **지금의 정상**이다. 그것을 실패로 끝내면 회차가 매일 빨간불이 되고, 그
빨간불은 한 달 안에 아무도 보지 않게 된다.

## 값을 바꾸기 — 환경 변수

회차를 깨우는 쪽(`dags/publish_marketing.py`)이 읽는 값. 비우면 괄호 안의 바탕값이 쓰인다.

| 이름 | 바탕값 | 뜻 |
|---|---|---|
| `MARKETING_DRY_RUN` | `true` | **참이면 올리지 않는다.** 실제 발행을 켜는 마지막 스위치 |
| `MARKETING_LOOKBACK_DAYS` | `3` | 원장에서 볼 창(일). 수집이 밀린 날 기계를 고치지 않고 창만 넓힐 수 있어야 한다 |
| `MARKETING_IMAGE` | `taco-infocroll-api` | 회차를 담는 이미지 — **수집과 같은 이미지** |
| `MARKETING_MEMORY_LIMIT` | `500m` | 컨테이너 메모리 상한 |
| `MARKETING_TIMEOUT_MINUTES` | `20` | 회차 시간 제한 |
| `MARKETING_KEPT_OUTPUT` | `4000` | 알림에 싣는 출력 길이 상한 |
| `MARKETING_VM_NAME` / `_GCP_PROJECT` / `_GCP_ZONE` / `_ENV_FILE` | 수집 쪽 값을 물려받음 | 회차를 돌릴 기계. **물려받는 이유**는 기계를 옮기는 날 한쪽만 고쳐지는 사고를 막기 위함이다 |

플랫폼 자격증명은 전부 `MARKETING_` 접두사를 쓴다 — `..._THREADS_ACCESS_TOKEN`,
`..._THREADS_USER_ID`, `..._INSTAGRAM_ACCESS_TOKEN`, `..._INSTAGRAM_ACCOUNT_ID`,
`..._LINKEDIN_ACCESS_TOKEN`, `..._LINKEDIN_AUTHOR_URN`, `..._X_API_KEY`, `..._X_API_SECRET`,
`..._X_ACCESS_TOKEN`, `..._X_ACCESS_SECRET`, 그리고 `..._GOOGLE_AI_API_KEY`(요약·선택용 모델),
`..._DISCORD_WEBHOOK_URL`. 값을 어디에 넣는지는
[비밀값과 설정](./secrets-and-config.md)이 소유한다.

## 실제 발행을 켜는 순서

1. 플랫폼 심사·승인을 받는다(사람의 일). Threads·Instagram·LinkedIn 셋이 여기 걸려 있다.
2. 그 플랫폼의 자격증명을 비밀값 저장소에 넣는다.
3. `marketing/platforms.toml`에서 그 플랫폼의 `publish_ready`를 참으로 바꾼다 → 머지·배포.
4. 시험 실행으로 글을 확인한 뒤, **마지막에** `MARKETING_DRY_RUN=false`로 바꾼다.

순서를 뒤집지 않는다 — 발행을 먼저 켜면 확인되지 않은 글이 바깥으로 나간다.

## 플랫폼을 하나 더 붙이려면

1. `marketing/platforms.toml`에 표를 하나 더 적는다(`publish_ready=false`로 시작한다).
2. `marketing/templates/<이름>.md`를 만든다 — 파일 이름이 플랫폼 이름이다(회차가 그 이름으로 찾는다).
3. `src/infra/marketing/publishers.py`에 올리는 구현을 더하고, `scripts/marketing/run_round.py`의
   `_publishers()`에 짝지어 둔다. **짝이 없으면 회차가 종료 코드 2로 거절한다** — 선언만 늘고 구현이
   없는 상태로 돌지 않는다.
4. 위 [플랫폼 현황](#플랫폼-현황) 표에 줄을 더한다(어긋나면 시험이 막는다).
5. `python -m pytest tests/unit/test_marketing_round.py tests/unit/test_registration_check.py -q`

## 되돌리기

- **발행만 멈추기**: `MARKETING_DRY_RUN=true`. 글은 계속 만들어 알림으로 온다.
- **한 플랫폼만 멈추기**: 그 플랫폼의 `publish_ready`를 거짓으로.
- **회차 자체를 멈추기**: Airflow 화면에서 `publish_marketing` DAG를 멈춘다(수집·색인은 계속 돈다).

## 이 문서가 소유하지 않는 것

| 무엇 | 어디 |
|---|---|
| 선언 파일의 세부와 그 설계 근거 | [`../marketing/README.md`](../marketing/README.md) |
| DAG 일정·메모리 예산·멈춘 회차 정리 | [Airflow 운영](./airflow-operations.md) |
| n8n 기계·포트·울타리 사실 | [배포 구성](./deployment-gcp.md) |
| 비밀값을 어디에 넣는가 | [비밀값과 설정](./secrets-and-config.md) |
| 공고 데이터의 모양 | [MongoDB 스키마](./mongodb-schema.md) |
