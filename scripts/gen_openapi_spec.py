"""
FastAPI 앱의 OpenAPI 스펙을 `openapi.json`(저장소 루트)에 재생성한다.

역할/범위: `src/api/main.py`의 `app.openapi()`가 만드는 스펙을 파일로 저장해 git에 커밋해둔다.
`tests/unit/test_openapi_spec.py`가 이 파일과 실제 코드가 생성하는 스펙을 비교해, 라우터/스키마를
고치고 이 파일 재생성을 깜빡하면 테스트가 실패하게 한다(요구사항: "코드가 바뀔 때 API 문서가
어긋나면 바로 알 수 있게"). 브라우저에서 보는 Swagger/Redoc(`/docs`, `/redoc`)은 FastAPI가 이미
기본 제공하므로 이 스크립트와 무관하다 — 이 파일은 "저장소에 커밋해두고 드리프트를 감지하는 용도"다.

실행법:
    cd <저장소 루트>
    python scripts/gen_openapi_spec.py

라우터/요청/응답 스키마를 바꿨다면 커밋 전에 반드시 이 스크립트를 다시 실행해 `openapi.json`을
최신 상태로 갱신한다. 갱신 후에는 `python scripts/gen_api_docs.py`로 사람이 읽는 마크다운 문서
(`docs/api-reference.md`)도 함께 재생성한다.

출력: <repo root>/openapi.json (MongoDB 연결 불필요 — app.openapi()는 스키마 정의만으로 계산된다)
"""

import json
import sys
from pathlib import Path

# Windows 기본 콘솔 코드페이지(cp949/gbk 등)에서 한글 print가 UnicodeEncodeError로 죽는 것을 방지
for _stream in (sys.stdout, sys.stderr):
    _reconfigure = getattr(_stream, "reconfigure", None)
    if _reconfigure is not None:
        _reconfigure(encoding="utf-8")

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from src.api.main import app  # noqa: E402

OPENAPI_SPEC_PATH = CRAWLING_ROOT / "openapi.json"


def generate_spec() -> dict:
    app.openapi_schema = None  # lru_cache 유사 캐시를 무시하고 항상 새로 계산
    return app.openapi()


def main() -> None:
    spec = generate_spec()
    OPENAPI_SPEC_PATH.write_text(
        json.dumps(spec, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(
        f"[gen_openapi_spec] {OPENAPI_SPEC_PATH} 재생성 완료 ({len(spec.get('paths', {}))}개 경로)"
    )


if __name__ == "__main__":
    main()
