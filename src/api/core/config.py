"""
API 서버 설정(Settings) — 환경변수를 pydantic-settings로 한 곳에서 읽어들인다.

역할/범위: FastAPI 앱 전역에서 쓰는 설정값(Mongo 접속 정보, DB명, CORS 등)을 여기서만 정의한다.
다른 모듈은 os.environ을 직접 읽지 않고 항상 `get_settings()`를 통해 값을 가져온다(단일 진입점 원칙 —
docs/secrets-and-config.md 참고).

값의 출처: 로컬 개발은 Project/crawling/.env(.env.example 템플릿 참고), 실제 배포/팀 공유는 Infisical이
주입하는 환경변수를 그대로 읽는다 — Settings 클래스 입장에서는 둘 다 "환경변수"로 동일하게 보이므로
코드 변경이 필요 없다.
"""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# Project/crawling 루트(.env 위치) — 이 파일 기준 4단계 상위(src/api/core/config.py -> crawling root)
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

    # 2단계(데이터 정제) — AI 구조화 추출/카테고리 분류/자격조건 변환/중복판정/품질게이트가
    # 전부 이 키로 Claude API를 직접 호출한다(logs/opportunity-collector.md 2단계 인터뷰 결정).
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-haiku-4-5-20251001"  # 실측 정확도/비용 보고 조정 가능(설정값)
    # 품질 게이트 임계값 — 처음엔 보수적으로(높게) 잡고 실제 데이터로 관찰하며 조정한다는 결정
    # (logs/opportunity-collector.md 2단계 인터뷰 #8) — 하드코딩 매직넘버가 아니라 설정값으로 둠.
    refinement_confidence_threshold: float = 0.75
    # REQ-F-012 교차 출처 중복 병합 — 제목 유사도(difflib) 임계값. 같은 "보수적으로 시작" 원칙을
    # 적용(잘못된 병합이 잘못된 미병합보다 되돌리기 번거로움) — src/common/refinement/dedup.py 참고.
    dedup_similarity_threshold: float = 0.85


@lru_cache
def get_settings() -> Settings:
    """FastAPI Depends()에서 재사용할 수 있도록 캐시된 Settings 싱글턴을 반환한다."""
    return Settings()
