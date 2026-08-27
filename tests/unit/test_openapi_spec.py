"""
`openapi.json`(저장소 루트) ↔ 실제 코드가 생성하는 OpenAPI 스펙 정합성 테스트.

역할/범위: 라우터/스키마를 고치고 `scripts/gen_openapi_spec.py` 재생성을 깜빡하면 이 테스트가
실패한다 — "코드가 바뀔 때 API 문서가 어긋나면 바로 알 수 있게" 하려는 요구사항의 핵심 검증
지점이다(`RawSource` Enum ↔ `SOURCE_REGISTRY` 정합성을 검증하는
`tests/unit/test_generated_source_enum.py`와 같은 목적의 드리프트 테스트).

어긋나면: `python scripts/gen_openapi_spec.py`를 실행해 `openapi.json`을 재생성하고, 사람이 읽는
문서도 함께 최신화하려면 `python scripts/gen_api_docs.py`까지 실행한 뒤 커밋한다.
"""

import json
from pathlib import Path

from src.api.main import app

CRAWLING_ROOT = Path(__file__).resolve().parents[2]
OPENAPI_SPEC_PATH = CRAWLING_ROOT / "openapi.json"


def test_openapi_spec_file_matches_current_app_schema():
    assert OPENAPI_SPEC_PATH.exists(), (
        f"{OPENAPI_SPEC_PATH}가 없다 — `python scripts/gen_openapi_spec.py`를 실행해 생성 후 커밋하라."
    )
    committed_spec = json.loads(OPENAPI_SPEC_PATH.read_text(encoding="utf-8"))

    app.openapi_schema = None  # 캐시된 스키마가 있으면 무시하고 지금 코드 기준으로 다시 계산
    current_spec = app.openapi()

    assert current_spec == committed_spec, (
        "openapi.json이 현재 코드가 생성하는 스펙과 어긋난다 — "
        "`python scripts/gen_openapi_spec.py`로 재생성한 뒤 커밋하라."
    )
