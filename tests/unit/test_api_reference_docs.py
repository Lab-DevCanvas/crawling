"""
`docs/api-reference.md`(자동 생성 문서) ↔ `openapi.json` 정합성 테스트.

역할/범위: 스펙을 고치고 `scripts/gen_api_docs.py` 재생성을 깜빡하면 이 테스트가 실패한다.
`openapi.json` 자신이 코드와 어긋나는지는 `tests/unit/test_openapi_spec.py`가 보므로, 여기서는
"커밋된 스펙 파일 → 사람이 읽는 문서" 한 구간만 본다(생성 스크립트가 보는 입력과 같다).

어긋나면: `python scripts/gen_api_docs.py`를 실행해 문서를 재생성한 뒤 커밋한다.
"""

import json

from scripts.gen_api_docs import API_DOCS_PATH, OPENAPI_SPEC_PATH, render_markdown


def test_api_reference_matches_the_committed_openapi_spec():
    assert API_DOCS_PATH.exists(), (
        f"{API_DOCS_PATH}가 없다 — `python scripts/gen_api_docs.py`를 실행해 생성 후 커밋하라."
    )
    spec = json.loads(OPENAPI_SPEC_PATH.read_text(encoding="utf-8"))

    assert API_DOCS_PATH.read_text(encoding="utf-8") == render_markdown(spec), (
        "docs/api-reference.md가 openapi.json과 어긋난다 — "
        "`python scripts/gen_api_docs.py`로 재생성한 뒤 커밋하라."
    )
