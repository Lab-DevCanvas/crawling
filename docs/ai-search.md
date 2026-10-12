> 버전: 1.15 · 최종 갱신: 2026-10-11
> 역할/범위: AI 추천·공고 비교·지원 계획 API의 현재 구현, 로컬 실행, 설정과 검증 방법을 소유한다. 목표 설계는 [rag-design-plan.md](./rag-design-plan.md), 미완료 사항은 [limitations.md](./limitations.md)가 소유한다.

# AI 검색 파일럿

## 현재 동작

`POST /ai/search`는 질문·최근 대화·직전 카드 ID·선택 프로필을 받아 추천(`recommend`), 비교
(`compare`), 지원 계획(`plan`)을 반환한다. Gemini는 질문을 구조화하고 확보된 근거로 설명한다.
공개 여부·명시 조건·자격의 3값 판정·ID 및 인용 관계·계획 날짜 검사는 코드에서 수행한다.
생성 요청은 공고별 고정 슬롯과 짧은 근거 별칭을 사용한다. 각 슬롯의 인용 enum에는 해당
공고 근거만 포함하며, 반환된 별칭은 원래 ID로 복원하기 전에 소유 관계를 검증한다.
긴 ID를 여러 배열 제약에 반복하는 대신 공고별 응답으로 제한해 공급자의 스키마 복잡도를 줄인다.
근거 없는 인사말·도입문은 생성 claims에서 제외하며 공고별 설명은 최대 1문장,
지원 계획은 공고당 최대 2단계다. 비교의 장점·주의점은 각 공고 자체의 근거로 설명한다.
공급자 응답 시간 초과는 일반 통신 실패와 구분해 기록한다. 생성 스키마와 별개로 서버는 인용 ID,
공고별 인용 소유 관계와 계획 날짜를 다시 검증하며 실패한 설명을 임의로 보정하지 않는다.
프로필 없이도 검색할 수 있다. 자격 미상은 충족으로 바꾸지 않는다.

복수 공고 유형 요청은 질문 해석 지침에서 단일 유형 필터를 비워 OR 의미로 검색하도록 한다.
취업 희망은 목적이며 채용 공고만으로 좁히지 않는다. 명시된 분야 키워드가 있으면 공모전·정책·취업
같은 독립적인 일반 키워드를 제거해 분야와 무관한 후보가 순위를 차지하지 않게 한다.
복합 유형 자체는 확인 질문 사유가 아니며, 관련성 검사도 각 유형의 대안을 허용한다.
이 해석은 모델에 의존하므로 모든 문장의 동일한 결과를 보장하지 않는다.

MongoDB 키워드 후보와 선택적인 pgvector 후보를 RRF로 합친다. 각 검색기의 최대 40건을 합쳐
최대 80건을 최신 원장·명시 조건으로 검증한다. 이 검증 전에 전체를 30건으로 줄이지 않는다.
관련성 검사는 중복 제거 후 상위 10건으로 제한된다. 단계별 후보 수를 request_id와 함께 기록하며
질문 본문과 공고 원문은 이 진단 로그에 기록하지 않는다. 선택적인 Google Ranking API는
공고 단위 순서를 다시 매긴다. 원장 내용과 원본 해시를 검색 직후/응답 직전에 확인하고,
변경·비공개·병합·삭제된 후보의 설명은 버린다. 비교 대상이 두 개 미만이면 확인 질문을 한다.
계획은 공식 신청 절차가 아닌 사용자 행동 제안이다. 제안 날짜는 서버가 KST 오늘부터 하루 간격으로
배치하되 미래 마감일의 전날까지로 제한한다. 마감이 오늘이면 오늘로, 마감이 지났거나
미상이면 날짜 없이 제안한다. 사용자가 지정한 개인 일정은 아직 배치에 반영하지 않는다.

카드는 서버 응답에 포함된다. `claims`, `comparisons`, `plan`, `citations`가 별도 구조로 제공된다.
`structured_field`는 구조화 공고 데이터, `source_text`는 원문에서 추출한 텍스트다. 원문이 없는
공고의 요약을 원문 인용으로 표시하지 않는다. 전체 매칭 건수와 합격 확률은 제공하지 않는다.

오류 계약: 입력 오류 422, 파일럿 호출 제한 429, 기능 비활성·검색 불가·전체 시간 초과 503.
생성·인용 검증 실패 시 `degraded`와 확보된 카드만 반환한다. 벡터/재정렬 장애 시 사용할 수 있는
검색 경로로 대체한다. 키워드 전체 장애는 503이다.

## 로컬 시작

저장소 루트에서 실행한다. 키 값은 `.env`의 `GOOGLE_AI_STUDIO_API_KEY`로만 관리한다.
다음 합성 예제는 실제 모집 공고가 아니며 전용 DB만 사용한다.

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
docker compose -f docker-compose.rag.yml -p crawling-rag up -d

export MONGODB_URI=mongodb://127.0.0.1:27018
export MONGODB_DB_NAME=taco_rag_demo
export AI_POSTGRES_DSN=postgresql://rag:rag_local_only@127.0.0.1:5433/rag
export AI_SEARCH_ENABLED=true
export AI_VECTOR_ENABLED=true
export SEARCH_INDEX_GENERATION=local-v1

.venv/bin/python scripts/seed_ai_demo.py
.venv/bin/python scripts/index_ai_search.py --limit 3
.venv/bin/python -m uvicorn src.api.main:app --host 127.0.0.1 --port 8000
```

브라우저에서 `http://127.0.0.1:8000/docs`의 AI 검색 API를 호출한다.
벡터 없이 호출하려면 `AI_VECTOR_ENABLED=false`로 기동한다. 컨테이너 정지는 다음과 같다.
볼륨은 삭제하지 않으므로 다음 실행에도 테스트 데이터를 재사용한다.

```bash
docker compose -f docker-compose.rag.yml -p crawling-rag stop
```

화면을 연결하는 클라이언트의 서버 측 API 주소는 로컬 백엔드를 가리켜야 한다. 프록시는
POST 본문과 요청 취소를 전달하고 타임아웃을 백엔드보다 길게 둔다. API 키는 브라우저로 보내지 않는다.

```json
{"message":"데이터 분석 공모전을 추천해줘","history":[],"previous_result_ids":[],"limit":5}
```

다음 질문은 응답 카드의 `detail_id`를 순서대로 `previous_result_ids`에 넣고 최근 메시지를
`history`에 전달한다. 예: “방금 추천한 공고를 비교해줘”, “그 공고의 지원 계획을 만들어줘”.

## 실제 공고 로컬 표본

실제 공고를 시험할 때는 공개 조회 API의 모집 중인 공고를 로컬 `taco_rag_real` DB로 복사한다.
합성 예제 DB와 분리하며 원격 데이터는 변경하지 않는다. API의 `id`는 MongoDB `_id`로 변환하고
나머지 공개 필드를 보존한다. 공개 API에는 수집 원본이 포함되지 않으므로 이 표본의 근거는
구조화 필드다. 누락된 자격·혜택·신청 절차를 채워진 값으로 취급하지 않는다.
복사본은 자동 갱신되지 않으므로 실제 지원 전 원문 링크에서 최신 공고를 확인한다.

표본을 준비한 뒤 API를 다음 설정으로 시작한다. 합성 예제 대화의 카드 ID는 이 DB에 없으므로
화면에서는 새 대화를 시작한다.

```bash
export MONGODB_URI=mongodb://127.0.0.1:27018
export MONGODB_DB_NAME=taco_rag_real
export AI_POSTGRES_DSN=postgresql://rag:rag_local_only@127.0.0.1:5433/rag
export SEARCH_INDEX_GENERATION=real-local-v1
export AI_SEARCH_ENABLED=true
export AI_VECTOR_ENABLED=true
.venv/bin/python -m uvicorn src.api.main:app --host 127.0.0.1 --port 8000
```

로컬 표본 90건의 벡터 색인은 `real-local-v1`에 준비되어 있다(104개 청크, 768차원).
동일 공고의 재색인은 `.venv/bin/python scripts/index_ai_search.py --limit 90`으로 수행하며
변경되지 않은 청크의 벡터를 재사용한다. 새 환경에서는 색인이 성공한 뒤 벡터 검색을 켠다.

## 공급자 설정

| 설정 | 용도/기본값 |
|---|---|
| `GOOGLE_AI_STUDIO_API_KEY` | Gemini 질문 해석·생성·임베딩. 현재 로컬 경로는 AI Studio REST |
| `AI_SEARCH_ENABLED` | 기본 false, 명시적으로 켜야 호출 가능 |
| `AI_QUERY_MODEL`, `AI_GENERATION_MODEL` | 기본 `gemini-2.5-flash`, 2.5 Flash는 thinking budget 0 |
| `EMBEDDING_MODEL`, `EMBEDDING_DIMENSION` | 기본 `gemini-embedding-001`, 768; 벡터 정규화 수행 |
| `AI_SEARCH_TIMEOUT_SECONDS`, `AI_PROVIDER_TIMEOUT_SECONDS` | 전체 30초·공급자 12초, 전체 한도 내 생성 별도 제한 |
| `AI_SEARCH_PER_MINUTE`, `AI_SEARCH_PER_DAY`, `AI_SEARCH_CONCURRENCY` | 10·100·2, 단일 프로세스 로컬 한도 |
| `AI_VECTOR_ENABLED`, `AI_POSTGRES_DSN` | 선택적 벡터 검색 활성화와 접속 문자열 |
| `SEARCH_INDEX_GENERATION` | 활성 세대, 기본 `local-v1` |
| `AI_RERANK_ENABLED`, `GOOGLE_CLOUD_PROJECT`, `RERANK_MODEL` | 선택적 재정렬, 기본 비활성 / 모델 `semantic-ranker-default-004` |

Google Ranking API는 AI Studio 키와 별개다. GCP 프로젝트, 결제 연결, Discovery Engine API
활성화, `discoveryengine.rankingConfigs.rank` 권한을 가진 주체의 ADC 인증이 필요하다.
로컬에서는 해당 계정으로 `gcloud auth application-default login`을 수행하고 프로젝트를
설정한다. 권한/결제가 준비되지 않으면 `AI_RERANK_ENABLED=false`를 유지한다.
이 명령은 사용자가 계정을 선택하는 인증 절차다. 서비스 계정 키 파일을 저장소에 커밋하지 않는다.

## 색인과 책임

`src/infra/repositories/search_index_repository.py`가 PostgreSQL의 `rag_generations`와
`rag_chunks`를 관리한다. 세대 PK와 `(generation, chunk_id)` PK, 공고 ID 보조 인덱스가 있고
벡터 조회는 정확 cosine 검색이다. HNSW는 사용하지 않는다. 세대는 모델/차원을 검사하며
같은 세대의 동일 텍스트 벡터를 재사용하고 완성된 배치만 트랜잭션으로 교체한다. 실패 시 기존 색인을 보존한다. 모델/차원 변경은 새 세대를 쓴다.
완료한 청크는 `rag_embedding_cache`에 세대·모델·차원·청크 ID를 키로 즉시 저장한다. 중단 후
동일 명령을 재실행하면 완료 청크를 재사용한다. 미완성 배치는 검색에 노출하지 않는다.
배치는 기본 6초 간격으로 호출하고, HTTP 429/502/503/504는 최대 3회(30초, 60초, 60초 간격)
재시도한다. 그 이후에는 실패로 종료하며 체크포인트를 보존한다. 영구 오류는 재시도하지 않는다.
`--interval-seconds`(0~60), `--max-retries`(0~5)로 조절한다. 체크포인트 자동 청소·동시 배치 조정과
전수 배치 간 동시 실행 조정은 아직 없다. 변경 공고의 증분 동기화는 아래 워커가 담당한다. 같은 검색 세대에 대한 배치는 한 번에 하나만 실행한다.

GCP 테스트 환경 구성과 접속 방식은 [배포 가이드](./deployment-gcp.md)의 RAG 파일럿 절을 따른다.

`src/core/services/search_policy.py`는 날짜·필터·자격·RRF·인용 검증,
`src/api/services/ai_search_service.py`는 요청 조정,
`src/infra/ai_google.py`·`src/infra/ai_ranking.py`는 Google 호출,
`src/infra/ai_retrieval.py`는 기존 저장소 Port를 후보·근거로 변환한다.
조립은 `src/api/deps.py`와 배치 스크립트에서 수행한다.

## 검증 방법

기본 pytest는 외부 API 비용 없이 합성 자료와 모킹으로 필터·인용·대화 참조·오류 계약을 검증한다.
실제 Gemini·PostgreSQL 호출은 로컬 파일럿에서 별도로 확인한다. 모델/검색 품질을 모킹 성공으로
판정하지 않는다. 실제 공고 평가셋과 운영 준비 조건은 [limitations.md](./limitations.md)를 따른다.

로컬 서버를 띄운 뒤 다음 명령으로 추천→비교→계획의 실제 HTTP 경로를 검증한다. 최대 3턴의
Gemini 호출 비용과 한도가 사용된다. 429 또는 실패 시 중단하며 자동 재시도하지 않는다.

```bash
.venv/bin/python scripts/verify_ai_local.py
```

## 운영 원장 직접 색인

`scripts/index_ai_search.py --all`은 Settings의 MongoDB 원장을 직접 읽는다. 공개·미병합
공고를 기존 저장소의 `_id` 커서로 끝까지 순회하며 MongoDB 쓰기나 인덱스 생성은 하지 않는다.
원문 조회와 근거 구성은 온라인 검색과 같은 어댑터를 사용한다. 원문 읽기 어댑터는
인덱스를 생성하지 않아 MongoDB `read` 역할로 동작한다. 전수 조회와 온라인 후보 조회·재조회는 최대 8개씩
원격 읽기를 처리하며 전체 페이지가 성공해야 색인 단계로 진행한다. 마감 공고도 색인에 포함하고
온라인 검색의 기간 정책으로 노출 여부를 결정한다.

```bash
python scripts/index_ai_search.py --all --dry-run
python scripts/index_ai_search.py --all --max-new-chunks 10000 --interval-seconds 1
```

실행 환경의 `MONGODB_URI`·`MONGODB_DB_NAME`은 원장, `AI_POSTGRES_DSN`은 검색 DB를 가리켜야
한다. 표본과 섞이지 않도록 별도 `SEARCH_INDEX_GENERATION`을 사용한다. 위 명령은 실행 예시이며
운영 데이터 연결·실행 상태는 [배포 문서](./deployment-gcp.md)가 소유한다.

사전 점검은 문서·청크·신규/재사용 청크 수·신규 텍스트 UTF-8 바이트를 출력한다. Gemini를
호출하지 않지만 PostgreSQL 색인 테이블은 준비한다. 바이트 수는 정확한 토큰 수나 청구액이 아니다.
`--max-new-chunks`는 새 임베딩 청크 수 상한이며 초과하면 호출 전에 중단한다. 재시도로 인한
추가 요청과 비용까지 제한하는 금액 상한은 아니다.

매 실행마다 원장을 전수 조회하되 같은 세대·모델·차원의 동일 청크 벡터를 재사용한다. 전체
임베딩 성공 후 세대를 원자적으로 교체하므로 삭제·비공개·병합으로 대상에서 빠진 공고의 이전
청크도 제거된다. 중간 조회/임베딩 실패 시 이전 검색 색인을 유지하고 완료 청크는 재개에 쓴다.
대상이 0건이면 오접속으로 인한 전체 삭제를 방지하기 위해 이전 색인을 보존하고 실패한다.
배치는 하나씩 실행해야 한다. 원장 순회는 시점 고정 트랜잭션이 아니므로 실행 중 변경은 다음
실행에서 수렴하며 온라인 응답 전 최신 상태 재검사를 유지한다.

## 크롤링 연동 증분 색인

원장 저장 프로세스에서 `AI_INDEX_EVENTS_ENABLED=true`를 설정하면 공고 저장·정제·공개 상태
변경·삭제·병합/원복과 변경 작업을 같은 MongoDB 트랜잭션으로 커밋한다. 복제 세트가 필요하다.
원장 저장이 실패하면 작업도 남지 않고, 작업 기록이 실패하면 해당 공고 저장도 롤백된다.
이것은 DB 저장 장애이며 Gemini 장애와는 분리된다. 원본 raw 적재는 별도 단계이고 재수집으로
재개한다. 원장을 직접 수정하거나 raw만 삭제하는 경로는 자동 알림 범위 밖이다.

작업의 스키마는 [MongoDB 스키마](./mongodb-schema.md)가 소유한다. 공고 내용과 원문 해시가
같으면 작업 순번을 올리지 않는다. `last_seen_at`만 달라지는 재수집도 동일하게 취급한다.
기능을 처음 켠 뒤 처음 재수집하는 기존 공고는 작업을 한 번 기록하지만 이미 있는 청크는 재사용한다.

RAG 서버의 `scripts/run_search_sync.py`는 원장을 읽기 전용으로 사용한다. PostgreSQL의
`rag_sync_cursor`에 수신 순번, `rag_sync_jobs`에 최신 공고 작업과 상태, `rag_sync_budget`에
KST 날짜별 요청 예약 수를 기록한다. 원장에서는 전역 순번이 커밋 순서를 직렬화하므로 커서가
아직 커밋되지 않은 변경을 건너뛰지 않는다. 여러 변경은 공고별 최신 작업 하나로 합친다.

```bash
python scripts/run_search_sync.py --once
python scripts/run_search_sync.py --poll-seconds 10 --max-new-per-day 500
```

상시 워커는 변경 큐를 10초마다 확인한다. 정해진 시각의 전체 재색인이 아니며 새 작업이 없으면
원문 조회·임베딩을 하지 않는다. 같은 세대의 워커 하나만 PostgreSQL advisory lock으로 실행한다.
기존 세대를 먼저 전체 색인한 다음 워커를 시작해야 하며 수동 전체 색인 시 워커를 중지한다.

공고별로 변경 청크만 임베딩하고 완료 벡터를 체크포인트에 보존한다. 원장을 다시 확인한 뒤
청크 교체/삭제와 작업 완료를 한 PostgreSQL 트랜잭션으로 처리한다. 도중 내용이 바뀌면 이전
색인을 유지하고 재시도한다. 다른 공고의 청크는 건드리지 않는다. 없는 공고·비공개·병합된 공고는
해당 공고의 청크를 제거한다. 응답 시 원장 최신 상태 재검사도 유지한다.

오류는 60초부터 지수 backoff로 재시도하고 5회 실패하면 `dead`로 남긴다. 새 변경 작업이 오면
재활성화된다. 상태·오류는 PostgreSQL 작업 테이블에서 확인하며 오류 본문이나 키는 저장하지 않는다.
일일 한도는 신규 임베딩 요청 수(실패 요청 포함)의 상한이며 정확한 금액 상한은 아니다.
한도 도달 작업은 실패 횟수를 늘리지 않고 1시간 뒤로 미룬다. 공급자 응답 직후 저장이 실패한 경우
재요청 과금 가능성이 있으므로 비용의 exactly-once 처리를 보장하지 않는다.

### 명확한 후속 대상 처리

추가 조건 없는 “1번과 2번 공고를 비교해줘”, “이 공고들로 지원 계획을 짜줘”는 서버가
직전 결과의 순서로 대상을 해석한다. 모델의 불필요한 확인 질문을 우회하며 범위 밖 번호나
이전 결과가 없는 경우는 확인을 요청한다. 추가 조건·제외 조건은 기존 모델 해석을 유지한다.
명시된 공고는 마감되었어도 검토 대상에 포함하며 기존 근거·계획 날짜 검증을 적용한다.

생성된 지원 계획의 제안 날짜가 과거·마감 이후이거나 마감일을 확인할 수 없으면 그 날짜만
제거하고 경고를 반환한다. 대상 공고와 인용 검증은 계속 수행하며 실패 시 카드만 반환한다.

### 검색 후보의 관련성과 조건 보완

새 검색에서는 최신 원장 필터를 통과한 상위 10개 후보를 대상으로 질문의 직접 관련성을
추가 판정한다. 판정은 기존 Google 질의 모델을 사용하며, 선택한 공고마다 실제 인용 ID와
이유를 반환해야 한다. 서버는 ID·근거 소유 관계를 검증하고 원래 검색 순서를 유지한다.
직접 관련된 후보가 없으면 빈 결과로 반환하며, 판정 오류 시 경고와 함께 후보를 반환하지 않는다.
직전 결과의 명시적 비교·계획은 이 추가 판정을 거치지 않는다. 모델 판단의 의미적 정확도는
여전히 평가 대상이며, 신규 검색의 모델 호출 1회와 입력량·지연이 추가된다.

`internship` 필터는 인턴 전용 분류뿐 아니라 job/activity 분류에서 제목에 인턴 또는 영문
intern/internship이 명시된 공고를 포함한다. 후보 수집은 분류를 미리 제한하지 않고 최신 후보
필터에서 공고 유형을 확인한다. 제목에 없는 인턴 표기는 누락될 수 있다.

구조화 regions가 비어 있으면 온라인 원문 근거의 줄 시작 `region`, 지역, 활동지역, 근무지역,
근무지, 개최장소 항목에 명시된 지역만 기존 정규화 규칙으로 해석한다. 제목·기관명에서 지역을
추측하지 않고 원장 필드나 벡터를 수정하지 않는다. 구조화 지역이 있으면 이를 우선한다.
원문 앞 6000자 밖의 항목, 다른 형식의 표현, 거주·근무 등 역할 구분은 지원하지 않는다.
따라서 원문까지 지역 근거가 없으면 해당 지역 조건에서 제외된다. 영구적인 필드 정제는 별도다.

### 원문 필드 보완과 추천 중복 제거

`src/core/services/search_enrichment.py`는 수집처 DTO에 명시된 기관·혜택·지원 대상·지역을
검색 후보의 읽기 전용 뷰에 보완한다. 정제된 공통 값이 있으면 우선하며 원장은 수정하지 않는다.
보완 값은 구조화 근거와 해당 공고 원문 근거에 함께 표시된다. 원장·원문 버전은 기존 방식으로
검사하므로 과거 벡터 후보도 응답 전에 최신 필드로 다시 확인된다.

온통청년의 유효한 최소·최대 연령을 벗어나면 자격 불충족이며, 범위 안이라는 이유만으로 전체
자격 충족으로 판단하지 않는다. 추가 자격 서술이 있으면 예외·군복무 연장 가능성을 자동 해석하지 않고 연령 자동 판정을 보류한다.
새 추천에서 질문에 명시된 나이와 불일치하는 공고를 제외한다. 복합 자격의 AND/OR·예외 해석은
자동 규칙으로 변환하지 않는다. 총상금·팀당·불명확한 금액은 원문으로 표시하고 개인 금액
필터에는 사용하지 않는다. 역할이 불명확한 지역의 거주/근무 조건 해석 제한은 유지한다.

`src/core/services/search_duplicates.py`는 제목의 홍보용 총상금 접두사·참가자 모집 접미사와
공백·문장부호만 정규화한다. 긴 제목·카테고리·마감일이 같고 기관 충돌이 없는 다른 출처만
추천 후보에서 묶는다. 연도·차수·지역 이름은 삭제하지 않는다. 처음 검색된 공고를 대표로
유지하고 `duplicate_sources`로 다른 출처를 표시한다. 서로 다른 원문의 근거를 섞거나 원장
문서를 병합하지 않는다. 이미 선택한 카드의 비교·계획은 번호와 대상을 그대로 유지한다.

카드는 `regions`, `eligibility_description`, `duplicate_sources`를 추가로 반환한다.

기관명이 다르더라도 동일한 구체적 공식 공고 URL(기관 홈페이지 루트 제외)이 확인되면
동일 제목·마감일 조건 아래 묶는다. 등록 대행사와 주최기관 표기 차이를 이 방식으로 처리한다.
