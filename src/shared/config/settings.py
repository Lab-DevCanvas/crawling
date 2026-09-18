"""
`Settings` — 이 저장소의 모든 환경변수를 pydantic-settings로 한 곳에서 읽어들인다.

역할/범위: API 서버(`src/api`)·수집기(`src/collectors`)·도메인 서비스(`src/core`)가 쓰는 설정값
(Mongo 접속 정보, collector API 키, AI 정제 파라미터 등)을 이 클래스 하나에서만 정의한다.
다른 모듈은 `os.environ`을 직접 읽지 않고 항상 `get_settings()`로 값을 가져온다 — 환경변수 이름과
기본값이 코드 여러 곳에 흩어지지 않게 하는 단일 진입점 원칙(docs/secrets-and-config.md 참고).

`src/api`가 아니라 `src/shared`에 두는 이유: 설정은 API 서버만의 관심사가 아니다. `src/core`와
`src/collectors`도 설정값이 필요한데, 이들이 `src/api`를 import하면 api → core/collectors 방향인
계층 의존이 역전된다. `src/shared`는 모든 계층이 import해도 되는 최하위 계층이므로 여기에 둔다.

값의 출처: 로컬 개발은 Project/crawling/.env(.env.example 템플릿 참고), 실제 배포/팀 공유는 Infisical이
주입하는 환경변수를 그대로 읽는다 — Settings 클래스 입장에서는 둘 다 "환경변수"로 동일하게 보이므로
코드 변경이 필요 없다.

새 환경변수를 추가할 때는 이 클래스의 필드와 `.env.example`의 키를 함께 갱신한다
(docs/secrets-and-config.md "새 환경변수를 추가할 때 체크리스트").
"""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# Project/crawling 루트(.env 위치) — 이 파일 기준 4단계 상위(src/shared/config/settings.py -> crawling root)
CRAWLING_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(CRAWLING_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # 앱 메타
    app_name: str = "taco-infocroll-api"
    api_env: str = "local"  # local | dev | prod — 로그/에러 응답 상세도 조절에 사용

    # MongoDB
    mongodb_uri: str = "mongodb://localhost:27017"
    mongodb_db_name: str = "taco_infocroll"
    mongodb_server_selection_timeout_ms: int = 5000  # 기본 pymongo 30000ms보다 짧게(src/api/core/db.py)

    # CORS (데모 단계에서는 느슨하게, 운영 전환 시 명시 목록으로 좁힐 것)
    cors_allow_origins: list[str] = ["*"]

    # collector API 키 — 비어 있으면 해당 collector를 수집 대상에서 제외한다
    # (src/core/services/crawl_runner.py의 build_collectors()).
    data_go_kr_service_key_decoding: str = ""  # data.go.kr 계열 OpenAPI 공용(복지로 등)
    youthcenter_api_key: str = ""  # 온통청년 오픈API
    # collector 원본 응답을 res/results_YYYY-MM-DD.json으로도 남길지(디버깅용). "1"/"true"(대소문자
    # 무시)일 때만 켜지고, 그 외 값과 미설정은 모두 꺼짐이다(src/collectors/base.py의 run()).
    collector_save_local_json: str = ""

    # 2단계(데이터 정제) — AI 구조화 추출/카테고리 분류/자격조건 변환/중복판정/품질게이트가
    # 전부 이 키로 Claude API를 직접 호출한다.
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-haiku-4-5-20251001"  # 실측 정확도/비용 보고 조정 가능(설정값)
    # 품질 게이트 임계값 — 보수적으로(높게) 잡고 실제 데이터를 관찰하며 조정한다.
    # 하드코딩 매직넘버가 아니라 설정값으로 둔다.
    refinement_confidence_threshold: float = 0.75
    # 교차 출처 중복 병합 시 제목 유사도(difflib) 임계값. 잘못된 병합이 잘못된 미병합보다 되돌리기
    # 번거로우므로 같은 "보수적으로 시작" 원칙을 적용한다 — src/core/services/dedup.py 참고.
    dedup_similarity_threshold: float = 0.85


@lru_cache
def get_settings() -> Settings:
    """FastAPI Depends()에서 재사용할 수 있도록 캐시된 Settings 싱글턴을 반환한다.

    캐시 때문에 프로세스 안에서 환경변수를 바꿔도 이미 만들어진 인스턴스에는 반영되지 않는다 —
    환경변수를 바꿔가며 검증하는 테스트는 `get_settings.cache_clear()`를 호출한다.
    """
    return Settings()
