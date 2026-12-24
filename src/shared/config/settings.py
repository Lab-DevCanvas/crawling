"""
`Settings` — 이 저장소의 모든 환경변수를 pydantic-settings로 한 곳에서 읽어들인다.

역할/범위: API 서버(`src/api`)·수집기(`src/collectors`)·도메인 서비스(`src/core`)가 쓰는 설정값
(Mongo 접속 정보, collector API 키, AI 정제 파라미터 등)을 이 클래스 하나에서만 정의한다.
다른 모듈은 `os.environ`을 직접 읽지 않고 항상 `get_settings()`로 값을 가져온다 — 환경변수 이름과
기본값이 코드 여러 곳에 흩어지지 않게 하는 단일 진입점 원칙(docs/secrets-and-config.md 참고).

`src/api`가 아니라 `src/shared`에 두는 이유: 설정은 API 서버만의 관심사가 아니다. `src/core`와
`src/collectors`도 설정값이 필요한데, 이들이 `src/api`를 import하면 api → core/collectors 방향인
계층 의존이 역전된다. `src/shared`는 모든 계층이 import해도 되는 최하위 계층이므로 여기에 둔다.

값의 출처: 로컬 개발은 저장소 루트의 .env(.env.example 템플릿 참고), 배포 서버는 **비밀값
저장소에서 받은 값**이 배포 워크플로를 거쳐 컨테이너 환경변수로 들어온다.
컨테이너에 넘기는 키 집합은 `.env.example`에서 파생되므로 이 클래스에 필드를 더하고 그 파일에
키를 적으면 서버까지 도달한다. 비밀값이 어디에 살고 어느 값이 이기는지는
`docs/secrets-and-config.md`가 소유한다.

이 클래스는 **값이 어디서 왔는지 구분하지 않는다** — 환경변수만 읽는다. 그래서 주입 경로가
바뀌어도 이 파일은 바뀌지 않는다.

새 환경변수를 추가할 때는 이 클래스의 필드와 `.env.example`의 키를 함께 갱신한다
(docs/secrets-and-config.md "새 환경변수를 추가할 때 체크리스트").
"""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# 저장소 루트(.env 위치) — 이 파일 기준 4단계 상위(src/shared/config/settings.py -> 루트)
CRAWLING_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(CRAWLING_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # AI 검색 — 키 값은 모델/로그/응답에 노출하지 않는다.
    google_ai_studio_api_key: str = ""
    ai_search_enabled: bool = False
    ai_query_model: str = "gemini-2.5-flash"
    ai_generation_model: str = "gemini-2.5-flash"
    # 임베딩 모델과 차원은 여기 두지 않는다 — **변형 선언이 소유한다**
    # (`pipelines/variants.toml`의 `[variants.<이름>.index]`).
    #
    # 왜 옮겼는가: 저장된 벡터와 질의 벡터가 같은 모델에서 나와야 하고, 저장소가 세대마다
    # `(모델, 차원)`을 적어 두고 어긋나면 검색을 거절한다. 그 검사가 비교하던 값이 여기
    # 있었기 때문에, 비교 대상은 "환경이 말하는 모델"이었다 — 실제로 임베딩한 구현의 모델이
    # 아니다. 임베딩 구현이 하나뿐일 때는 둘이 같았고, 구현을 둘로 늘리는 순간 갈린다.
    ai_search_timeout_seconds: float = Field(default=30.0, gt=0, le=120)
    ai_provider_timeout_seconds: float = Field(default=12.0, gt=0, le=60)
    ai_search_per_minute: int = Field(default=10, ge=1, le=1000)
    ai_search_per_day: int = Field(default=100, ge=1, le=100000)
    ai_search_concurrency: int = Field(default=2, ge=1, le=100)
    # 지금 쓸 검색 변형의 이름. 비우면 `pipelines/variants.toml`의 기본값을 쓴다.
    # 개발 환경만 다른 조합으로 띄우는 수단이다 — 선언 파일을 고치지 않고 환경에서 고른다.
    search_variant: str = ""
    # 검색 한 건의 실행 기록을 담을지. **끄는 쪽이 설정이고 기본은 켜짐**이다 — 되짚을 수 없는
    # 검색이 기본값이면 장애가 났을 때 가장 필요한 것이 없다. 끄면 담는 자리를 만들지 않고
    # (`get_search_trace_repository()`가 None을 돌려준다) 검색은 그대로 돈다. 무엇을 어떻게
    # 남기는지는 src/core/services/search_trace.py와 그 저장소 구현이 소유한다.
    ai_trace_enabled: bool = True
    ai_vector_enabled: bool = False
    ai_postgres_dsn: str = ""
    search_index_generation: str = "local-v1"

    #: 실패를 보낼 웹훅 주소. 비면 알림이 꺼진다.
    #:
    #: 기본값을 비워 두는 이유: 주소를 넣지 않은 환경(로컬·CI)에서 알림을 시도하면 매번 실패가
    #: 쌓인다. 꺼진 것과 보낸 것의 구별은 보내는 쪽이 값으로 돌려준다.
    failure_webhook_url: str = ""

    # --- 오류 추적(Sentry) ---
    #
    # 주소(DSN)가 스위치다. 비면 SDK를 불러오지도 않는다. 환경 이름은 `api_env`를 그대로 쓴다 —
    # 같은 사실을 두 값이 가지면 한쪽만 바뀐다.
    #: 프로젝트의 수신 주소.
    sentry_dsn: str = ""
    #: 조직의 주소 이름. 알림에 싣는 사건 링크를 만드는 데만 쓴다. 비면 링크 없이 식별자만 싣는다.
    sentry_org_slug: str = ""
    #: 오류 가운데 보내는 비율(0~1). 한도가 모자랄 때 낮춘다. 보내지 않은 오류의 알림에는 링크가 없다.
    sentry_sample_rate: float = Field(default=1.0, ge=0, le=1)
    #: 요청의 걸린 시간을 남기는 비율(0~1). 성공한 요청까지 표본으로 남겨 느려지는 경로를 찾는다.
    #: 무료 한도(한 달 스팬 수)를 넘지 않도록 운영에서는 낮게 둔다.
    sentry_traces_sample_rate: float = Field(default=0.1, ge=0, le=1)
    #: 이 프로세스가 도는 커밋. 사람이 넣지 않는다 — 이미지를 만들 때 `Dockerfile`이 넣는다.
    build_revision: str = ""

    # --- 제품 분석(PostHog) ---
    #
    # 키가 스위치다. 무엇을 보내는지는 여기가 아니라 선언(`pipelines/product_events.toml`)이 정한다.
    #: 프로젝트 키(`phc_`로 시작). 관리용 개인 키가 아니다.
    posthog_api_key: str = ""
    #: 수신 주소. 프로젝트를 만든 지역을 따른다(미국·유럽이 다르다).
    posthog_host: str = "https://us.i.posthog.com"
    #: 프로젝트 번호(화면 주소 `project/` 다음의 숫자). 알림에 그 사람의 화면 링크를 싣는 데만 쓴다.
    #: 비면 링크 없이 보낸다.
    posthog_project_id: str = ""

    #: **자동화 내역이 전부 가는 한 자리.** 비면 위 실패 주소를 쓴다.
    #:
    #: 자리를 하나로 둔 이유: 종류별로 채널을 나누면 "어디를 봐야 하는가"가 늘어나고, 늘어난
    #: 자리 가운데 하나는 결국 아무도 보지 않는다. 대신 **소리의 양**으로 가른다 — 매일 도는
    #: 일은 하루 한 줄로 묶고, 실제로 글이 올라갔거나 수정안이 만들어진 때만 건건이 보낸다.
    #:
    #: 기존 이름을 되돌림 자리로 남기는 이유: 그 키는 이미 비밀값 저장소에 값이 들어 있다.
    #: 새 이름을 요구하면 키를 넣기 전까지 알림이 꺼지고, 그 침묵은 고장과 구별되지 않는다.
    automation_webhook_url: str = ""

    # --- 자동화 내역에 실을 찾아갈 자리 ------------------------------------
    #
    # 알림만 보고 파악한다는 목표는 **찾아갈 손잡이**가 함께 와야 성립한다. 주소를 설정으로
    # 받는 이유: 기계의 공인 주소는 환경마다 다르고, 코드에 적으면 환경이 바뀔 때 조용히
    # 엉뚱한 곳을 가리킨다. 비어 있으면 알림이 "주소 설정이 빠졌다"고 **말한다**(지우지 않는다).
    #: Airflow 화면의 뿌리 주소. 회차 실행 기록으로 가는 링크를 여기서 만든다.
    airflow_base_url: str = ""
    #: n8n 화면의 뿌리 주소. 발행을 돌린 실행 기록으로 가는 링크를 여기서 만든다.
    n8n_base_url: str = ""
    #: 저장소 뿌리 주소. 돌아간 코드와 문서로 가는 링크를 여기서 만든다.
    repo_base_url: str = ""

    # --- 마케팅 자동화 ------------------------------------------------------
    #
    # 이름이 전부 `marketing_`으로 시작한다. 그래야 **값만 보고도 무엇에 쓰는지** 알 수 있고,
    # 검색이 쓰는 키(`google_ai_studio_api_key`)와 섞이지 않는다. 섞이면 한도가 같이 깎이고,
    # 어느 쪽이 깎았는지 알 수 없다.
    #
    # 비어 있으면 그 플랫폼을 **건너뛰고 알린다.** 기동을 막지 않는 이유: 키는 사람이 플랫폼
    # 콘솔에서 하나씩 받아 오는 것이라 넷이 한꺼번에 채워지지 않는다. 하나가 없다고 나머지
    # 셋이 멈추면, 받아 온 순서대로 켜 나갈 수가 없다.

    # --- 장애 자동 수정 루프 -------------------------------------------------
    #
    # 키가 비면 **수정안을 만들지 않는다.** 분석(역추적에서 손댈 파일·돌릴 시험 고르기)은 모델을
    # 쓰지 않으므로 키 없이도 그대로 돈다 — 꺼지는 것은 "고치는 글을 쓰는 일"뿐이다.
    #
    # 검색이 쓰는 키와 **다른 자리**에 두는 이유: 장애가 난 순간에 분석 질의가 몰리면 두 한도가
    # 함께 깎이고, 어느 쪽이 깎았는지 알 수 없다. 서비스 응답이 장애 상황에서 같이 흔들리는 것이
    # 그 섞음의 대가다.

    #: 수정안을 쓰는 모델의 키. 비면 그 단계가 꺼진다(분석은 계속 돈다).
    selfheal_model_api_key: str = ""
    #: 1차로 쓰는 값싼 모델. 단순한 고장(필드 이름 변경, 선택자 변화)은 여기서 끝난다.
    selfheal_model: str = "gemini-2.5-flash"
    #: 한 번의 요청에 쓰는 제한 시간(초). 길게 매달려 있으면 루프가 다음 반복으로 못 간다.
    selfheal_timeout_seconds: float = 90.0

    #: **전체 브레이크.** 참이면 글만 만들고 올리지 않는다. 기본이 참인 이유: 꺼 둔 쪽이
    #: 틀렸을 때 싸다 — 켜 둔 채 틀리면 잘못된 글이 바깥에 올라가 되돌릴 수 없다.
    #:
    #: 이 값을 **컨테이너가 자기 환경에서 읽는** 이유: 오케스트레이터 환경에서 읽으면 브레이크를
    #: 푸는 일이 오케스트레이터 재시작을 요구한다. 회차 컨테이너는 회차마다 새로 뜨므로, 여기서
    #: 읽으면 비밀값 저장소의 값이 **다음 회차부터** 그대로 듣는다.
    marketing_dry_run: bool = True

    #: 게시물마다 싣는 **우리 서비스 주소.** 글(Threads·Instagram 등)과 카드뉴스 마무리 장,
    #: 공고 장의 바닥에 들어간다. 게시물이 읽는 사람을 서비스로 데려가는 유일한 길이라, 비거나
    #: 틀이 이 자리를 빠뜨리면 글을 만들지 않고 그 사실을 회차 보고에 적는다.
    marketing_site_url: str = "https://integrated-information-portal.vercel.app"

    #: 올린 글을 바깥 일지(Notion)에 남기는 토큰. 비면 **일지만** 꺼지고 발행은 그대로 돈다.
    #:
    #: 표의 식별자를 여기 두지 않는 이유: 그것은 비밀이 아니라 선언이다
    #: (`marketing/journal.toml`). 비밀이 아닌 것을 비밀값 저장소에 두면 표를 옮길 때마다
    #: 배포가 아니라 비밀값 갱신을 해야 한다.
    notion_token: str = ""

    #: 마케팅 글을 쓰는 모델의 키. **검색이 쓰는 키와 다른 것**이라 한도가 나뉜다.

    marketing_google_ai_api_key: str = ""

    marketing_instagram_access_token: str = ""
    marketing_instagram_account_id: str = ""
    marketing_threads_access_token: str = ""
    marketing_threads_user_id: str = ""
    marketing_linkedin_access_token: str = ""
    #: LinkedIn은 글쓴이를 식별자로 받는다(사람 또는 조직).
    marketing_linkedin_author_urn: str = ""
    marketing_x_api_key: str = ""
    marketing_x_api_secret: str = ""
    marketing_x_access_token: str = ""
    marketing_x_access_secret: str = ""

    #: 이 프로세스가 물려받은 **사건 식별자**. 오케스트레이터가 컨테이너를 띄울 때 넣는다.
    #:
    #: 왜 설정에 있는가: 환경변수 이름을 정하는 곳이 하나여야 한다는 규칙 때문이다
    #: (`scripts/checks/env_access.py`가 강제한다). 이름이 두 곳에 생기면 한쪽만 고쳐지고,
    #: 그러면 값이 조용히 비어 알림의 식별자와 기계 안의 식별자가 어긋난다 — 그 어긋남은
    #: 아무것도 실패시키지 않으므로 찾을 때가 되어서야 드러난다.
    #:
    #: 비어 있으면 그 프로세스가 사건의 시작점이라는 뜻이다(요청을 받는 서버가 그렇다).
    trace_id: str = ""

    #: 이 프로세스가 도는 기계의 **역할 이름**. 감사 기록이 세 기계의 것을 한 곳에 모으므로,
    #: 이것이 없으면 섞인다. 값은 `src/shared/config/containers.py`의 `machine`과 같은 글자를
    #: 쓴다 — 다른 글자를 쓰면 같은 기계가 둘로 보인다.
    machine_role: str = ""
    # 분류·결정 전용 모델(글을 쓰지 않고 선택지와 확률만 답한다). **끄는 쪽이 설정이다** —
    # 꺼져 있는데 조합이 그 모델을 쓰겠다고 적혀 있으면 조립이 거절한다(조용히 다른 조합으로
    # 떨어지지 않는다). 키가 비어 있는 것도 같다.
    #
    # 주소는 **공급자 문서에서 확인한 값**이다(System One API, `POST /v1/systemone`). 기본값을
    # 여기 두는 이유는 이 저장소의 규칙 그대로다 — 주소를 코드에 흩지 않고 설정 한 곳이 갖는다.
    # 빈 값으로 덮으면 조립이 거절한다(그건 "사내 프록시를 적다 지웠다"는 뜻이므로).
    decision_enabled: bool = False
    decision_api_key: str = ""
    decision_model: str = "jev-latest"
    decision_base_url: str = "https://api.typesafe.ai/v1"
    ai_rerank_enabled: bool = False
    google_cloud_project: str = ""
    rerank_model: str = "semantic-ranker-default-004"

    # AI 공급자 주소. 코드가 아니라 설정이 갖는 이유: 공급자를 바꾸거나 사내 프록시를 끼울 때
    # 코드를 고치지 않아도 되고, 고칠 자리를 찾아다니다 하나를 빠뜨리는 일이 없다. 공개 주소라
    # 비밀값이 아니므로 기본값을 둔다 — 없으면 설정을 넣지 않은 환경에서 "주소가 없다"는 실패가
    # 먼저 나 원인 파악이 늦어진다.
    #
    # 두 주소는 **서로 다른 서비스**다. 생성·임베딩과 재정렬은 호스트도 인증 방식도 다르다.
    google_generative_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    google_vision_api_key: str = ""
    poster_ocr_monthly_limit: int = 0
    google_vision_base_url: str = "https://vision.googleapis.com/v1"
    google_ranking_base_url: str = "https://discoveryengine.googleapis.com/v1"

    # 앱 메타
    app_name: str = "taco-infocroll-api"
    api_env: str = "local"  # local | dev | prod — 로그/에러 응답 상세도 조절에 사용
    # 배포된 서버의 베이스 URL — 외부 검증 스크립트(scripts/verify_deployment.py)가 이 주소로
    # /health를 호출한다. 기본값은 지금 배포돼 있는 서버 주소다(docs/deployment-gcp.md).
    api_base_url: str = "https://integrated-info.kro.kr"

    # MongoDB
    ai_index_events_enabled: bool = False

    mongodb_uri: str = "mongodb://localhost:27017"
    # 오케스트레이터의 상태 조회 주소. 외부 검증만 쓴다. 비면 그 점검을 건너뛴다.
    airflow_health_url: str = ""
    activity_redis_url: str = ""
    mongodb_db_name: str = "taco_infocroll"
    # 원장 계정이 읽기 전용이면 별도 쓰기 저장소를 지정한다. 비면 기존 MongoDB를 사용한다.
    search_trace_mongodb_uri: str = ""
    # API 요청 경로의 서버 선택 제한. 응답이 오래 멈춘 것처럼 보이지 않게 드라이버 기본값보다 짧다.
    mongodb_server_selection_timeout_ms: int = 5000
    # 배치 경로의 서버 선택 제한. 기다릴 사용자가 없고, 짧으면 일시적인 지연에도 회차를 잃는다.
    mongodb_batch_server_selection_timeout_ms: int = 30000
    # 배치 저장의 앱 단 재시도(src/infra/retry.py). 총 시도 횟수와 지수 백오프의 첫 대기(초).
    mongodb_batch_retry_attempts: int = 3
    mongodb_batch_retry_backoff_seconds: float = 5.0
    # 수집 실패 기록(collection_failures)을 자동으로 지우기까지의 일수.
    collection_record_retention_days: int = 30

    # 작업대가 평가 회차를 깨울 오케스트레이터. **셋이 다 있어야 그 기능이 선다** — 하나라도
    # 비면 조립이 거절하고, 화면은 "깨울 수 없다"를 그대로 보인다(조용히 성공을 돌려주면
    # 사람은 돌렸다고 믿는데 아무 회차도 돌지 않는다).
    #
    # 주소는 **사설망의 내부 주소**를 넣는다. 바깥 주소는 고정이 아니라고 적혀 있고
    # (docs/deployment-gcp.md), 고정이 아닌 값을 설정에 박으면 기계를 다시 만드는 날 조용히
    # 엉뚱한 곳을 가리킨다.
    orchestrator_api_url: str = ""
    orchestrator_api_user: str = ""
    orchestrator_api_password: str = ""

    # PostgreSQL — 구조화된 Opportunity를 담는다(원본은 계속 MongoDB에 남는다).
    # 비어 있으면 그 경로 전체가 꺼진 것으로 본다: 앱은 기존대로 뜨고, 관계형 저장소를 쓰는
    # 테스트와 CI 단계는 실패가 아니라 **건너뛴다**. 값을 주입하면 그대로 동작한다.
    # 비워 둘 수 있게 한 것은 "설정이 없으면 조용히 틀린 결과"를 허용한다는 뜻이 아니다 —
    # 이 값을 요구하는 코드는 값이 없을 때 명확히 실패한다(src/infra/postgres/engine.py).
    database_url: str = ""

    # Infisical — 나머지 비밀값을 중앙에서 받아오기 위한 **부트스트랩 자격증명**이다.
    #
    # 다른 비밀값과 성격이 다르다: 이 셋 자체는 Infisical에서 받을 수 없다(그걸 받으려면 이 셋이
    # 필요하므로). 그래서 환경변수나 .env로 직접 주입되는 유일한 비밀값으로 남는다 — 비밀값이
    # 0개가 되는 것이 아니라 **여러 개가 하나로 줄어드는** 것이다.
    #
    # 비어 있으면 Infisical 경로가 꺼진 것으로 본다 — 그때는 환경변수와 .env의 값이 그대로 쓰인다.
    # 켜고 끄는 조건과 두 경로가 공존하는 이유는 docs/secrets-and-config.md가 소유한다.
    infisical_project_id: str = ""
    infisical_client_id: str = ""
    infisical_client_secret: str = ""

    # --- 계정·인증·인가 ---
    #
    # 토큰 서명 비밀값. 비어 있으면 로그인·갱신 경로 전체가 꺼진 것으로 본다(readiness.py) —
    # 비밀값 없이 서명하면 누구나 토큰을 만들 수 있으므로 기본값을 둘 수 없다.
    jwt_secret: str = ""

    # 운영자 엔드포인트를 **보호할지**. 기본이 꺼짐인 이유: 켜는 순간 팀원의 기존 호출과 생성된
    # 클라이언트 호출이 함께 깨진다. 지금은 개발 단계라 끈 채로 둔다.
    #
    # 이 스위치는 **기존 엔드포인트의 보호**만 켜고 끈다. 새로 생긴 계정·프로필 엔드포인트는
    # 스위치와 무관하게 항상 인증을 요구한다 — 그쪽은 "누구의 프로필인가"가 없으면 애초에
    # 동작할 수 없다. 둘을 한 스위치로 묶으면 끈 상태에서 프로필이 익명으로 저장된다.
    auth_enforcement_enabled: bool = False

    # 제공자 앱 식별자(ID 토큰의 `aud`). 비어 있으면 그 제공자 로그인만 꺼진다.
    # 비밀값이 아니지만(브라우저에 노출된다) 환경마다 다르므로 설정이 갖는다.
    google_oauth_client_id: str = ""
    apple_oauth_client_id: str = ""

    # 제공자 공개 키 주소. AI 공급자 주소와 같은 이유로 **설정이 갖는다** — 구현에 기본값을 두면
    # 설정을 갈아도 기본값을 쓰는 경로가 남는다. 공개 주소라 비밀값은 아니다.
    google_oauth_jwks_url: str = "https://www.googleapis.com/oauth2/v3/certs"
    apple_oauth_jwks_url: str = "https://appleid.apple.com/auth/keys"

    # --- 브라우저를 상대하는 로그인(코드 흐름)에만 쓰는 값들 ---
    #
    # 왜 필요해졌는가: 프런트가 아직 로그인을 다루지 않으므로, 사용자를 제공자로 보내고 돌아오는
    # 것을 받는 일을 **이 서버가 한다**. ID 토큰만 받던 경로는 그대로 남는다 — 프런트가 나중에
    # 그 길을 고르면 이 값들이 쓰이지 않는다.

    # 코드를 토큰으로 바꿀 때 쓰는 **비밀값**. ID 토큰만 받을 때는 필요 없었다 —
    # 교환을 하지 않았기 때문이다. 비면 코드 흐름만 꺼지고 ID 토큰 경로는 그대로 돈다.
    google_oauth_client_secret: str = ""

    # 제공자에게 등록한 **이 서버의 콜백 주소**. 제공자가 등록된 값과 한 글자라도 다르면 교환을
    # 거절하므로, 코드가 조립하지 않고 설정이 그대로 갖는다 — 조립하면 배포 환경마다 달라지는
    # 호스트·포트·프로토콜을 추측해야 하고, 틀리면 "등록되지 않은 주소"로만 실패한다.
    google_oauth_redirect_uri: str = ""

    # 제공자 인가 화면과 토큰 교환 주소. 공개 주소이며, 공개 키 주소와 같은 이유로 설정이 갖는다.
    google_oauth_authorize_url: str = "https://accounts.google.com/o/oauth2/v2/auth"
    google_oauth_token_url: str = "https://oauth2.googleapis.com/token"

    # 로그인을 마친 사용자를 돌려보낼 **한 곳**.
    #
    # 요청이 주는 값을 쓰지 않는 이유: 돌아갈 주소를 요청에서 받으면 공격자가 그 값을 바꿔
    # 사용자를 자기 화면으로 보낼 수 있다(열린 리다이렉트). 사용자가 보기에는 우리 주소에서
    # 시작해 진짜 로그인을 거쳤으므로 **의심할 이유가 없고**, 그 화면이 "다시 로그인하세요"를
    # 띄우면 믿는다. 허용 목록으로 막을 수도 있지만 목록이 느슨해지면 다시 구멍이 되므로,
    # 한 곳으로 고정한다. 비면 코드 흐름이 꺼진다.
    oauth_success_redirect: str = ""

    # 토큰을 담는 쿠키를 다른 출처의 화면에도 보낼 것인가.
    #
    # 다른 출처에 보내려면 `SameSite=None`이 필요하고, 그것은 `Secure`를 **함께** 요구한다 —
    # 즉 HTTPS가 아니면 브라우저가 그 쿠키를 아예 저장하지 않는다. 그래서 이 스위치를 켜는 것은
    # "이 서버가 HTTPS로 서비스된다"는 선언이다. 로컬(평문)에서는 꺼 두어야 로그인이 된다.
    oauth_cookie_cross_site: bool = False

    # 첫 운영자가 될 이메일 — **쉼표로 구분**한다. 이 주소가 처음 로그인할 때 운영자 역할을 받아
    # 저장되고, 그 뒤로는 저장소의 역할이 진실이다.
    #
    # `cors_allow_origins`처럼 `list[str]`로 두지 않은 이유: 그 형식은 `.env` 한 줄에 JSON을
    # 적어야 해서(`["a@b.com"]`) 손으로 고치는 값에는 함정이다. 쉼표 목록은 사람이 보고 바로
    # 고칠 수 있고, 빈 값은 "운영자 없음"으로 읽힌다. 공백 제거와 소문자화는 이 값을 받는
    # 도메인 서비스가 이미 한다 — 여기서 또 하면 두 곳이 된다.
    operator_emails: str = ""

    # CORS (데모 단계에서는 느슨하게, 운영 전환 시 명시 목록으로 좁힐 것)
    cors_allow_origins: list[str] = ["*"]

    # collector API 키 — 비어 있으면 해당 collector를 수집 대상에서 제외한다
    # (src/collectors/factory.py의 build_collectors()).
    data_go_kr_service_key_decoding: str = ""  # data.go.kr 계열 OpenAPI 공용(복지로 등)
    youthcenter_api_key: str = ""  # 온통청년 오픈API
    # collector 원본 응답을 res/results_YYYY-MM-DD.json으로도 남길지(디버깅용). "1"/"true"(대소문자
    # 무시)일 때만 켜지고, 그 외 값과 미설정은 모두 꺼짐이다(src/collectors/base.py의 run()).
    collector_save_local_json: str = ""

    # collector 실행 정책 — 운영 중 조정할 수 있어야 하는 값만 여기 둔다(고정 상수는
    # src/collectors/constants.py). 실제로 읽는 쪽은 src/collectors/base.py(수집 전체 재시도)와
    # src/collectors/http.py(요청 단위 정책)다.
    collector_run_retry_count: int = 3  # 수집 1회 전체가 실패했을 때 다시 시도할 횟수
    collector_run_retry_delay_seconds: int = 180  # 위 재시도 사이 대기(초)
    collector_http_timeout_seconds: float = 15.0  # HTTP 요청 1건 타임아웃(초)
    collector_request_retry_count: int = 1  # 요청 1건이 실패했을 때 그 요청만 다시 시도할 횟수
    collector_request_retry_delay_seconds: float = 2.0  # 위 재시도 사이 대기(초)
    collector_request_interval_seconds: float = 0.2  # 연속 요청 사이 대기(초) — 레이트리밋 회피용
    # 항목 하나의 상세 요청 정책(src/collectors/http.py의 get_detail).
    collector_detail_max_attempts: int = 3  # 일시 오류 시 총 시도 횟수
    collector_detail_backoff_seconds: float = 2.0  # 지수 백오프의 첫 대기(초)
    collector_retry_after_max_seconds: float = 120.0  # 이보다 긴 Retry-After는 한도 소진으로 본다
    # 위 요청 단위 값들의 **소스별 예외**. 소스마다 실제로 필요한 값이 달라 하나로 뭉갤 수 없는
    # 부분만 여기에 적는다(키는 위 필드명에서 `collector_` 접두어를 뺀 이름).
    collector_source_overrides: dict[str, dict[str, float]] = {
        # 응답이 느려 기본 타임아웃으로는 ReadTimeout이 나고, 페이지를 연속 호출하면 간헐적으로
        # 400을 반환한다 — 간격을 넓히고 페이지 단위 재시도를 2회로 늘린다.
        "youthcenter": {
            "http_timeout_seconds": 30.0,
            "request_interval_seconds": 0.5,
            "request_retry_count": 2.0,
            "request_retry_delay_seconds": 3.0,
        },
        # 짧은 간격으로 수백 건을 이어서 받으면 그 주소의 상세 요청을 한동안 전부 500으로 거절한다.
        "linkareer": {"request_interval_seconds": 1.0},
        "linkareer_activity": {"request_interval_seconds": 1.0},
        # 달력/상세 페이지가 무거워 기본 타임아웃으로는 간헐적으로 끊긴다.
        "jobkorea": {"http_timeout_seconds": 20.0},
        "saramin": {"http_timeout_seconds": 20.0},
    }

    # 2단계(데이터 정제) — AI 구조화 추출/카테고리 분류/자격조건 변환/중복판정/품질게이트가
    # 전부 이 키로 Claude API를 직접 호출한다.
    anthropic_api_key: str = ""
    # 자동 수정 고리가 쓰는 구독 자격증명(`claude setup-token`). 위의 종량 과금 키와
    # **다른 값**이어야 한다 — 같으면 둘의 비용을 영원히 가릴 수 없다. 그리고 고리 환경에서는
    # 위의 키가 비어 있어야 한다(있으면 그것이 우선해 구독으로 돌 줄 알았던 고리가 종량으로
    # 돈다). 그 검사는 `src/core/services/repair/budget.py`가 소유한다.
    claude_code_oauth_token: str = ""
    # 자동 수정 고리가 가지를 밀고 PR을 만들고 병합하는 데 쓰는 GitHub 토큰. `gh`와 git이 읽는다.
    gh_token: str = ""
    anthropic_model: str = "claude-haiku-4-5-20251001"  # 실측 정확도/비용 보고 조정 가능(설정값)
    # 품질 게이트 임계값 — 보수적으로(높게) 잡고 실제 데이터를 관찰하며 조정한다.
    # 하드코딩 매직넘버가 아니라 설정값으로 둔다.
    refinement_confidence_threshold: float = 0.75
    # 교차 출처 중복 병합 시 제목 유사도(difflib) 임계값. 잘못된 병합이 잘못된 미병합보다 되돌리기
    # 번거로우므로 같은 "보수적으로 시작" 원칙을 적용한다 — src/core/services/refinement/dedup.py 참고.
    dedup_similarity_threshold: float = 0.85


@lru_cache
def get_settings() -> Settings:
    """FastAPI Depends()에서 재사용할 수 있도록 캐시된 Settings 싱글턴을 반환한다.

    캐시 때문에 프로세스 안에서 환경변수를 바꿔도 이미 만들어진 인스턴스에는 반영되지 않는다 —
    환경변수를 바꿔가며 검증하는 테스트는 `get_settings.cache_clear()`를 호출한다.
    """
    return Settings()
