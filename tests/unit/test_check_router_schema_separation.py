"""
`scripts/check_router_schema_separation.py` 자체 테스트.

역할/범위: docs/layer-responsibilities.md의 하드 규칙("라우터 파일에 pydantic 모델 인라인 정의
금지")을 강제하는 CI 정적 분석 스크립트가 (1) 위반 픽스처를 실제로 잡아내는지, (2) 현재
`src/api/routers/`(dashboard.py/metrics.py 수정 이후)에는 위반이 없는지를 검증한다.
"""

from pathlib import Path

from scripts.check_router_schema_separation import check_directory, check_file

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_detects_inline_basemodel_in_bad_fixture():
    fixture = REPO_ROOT / "tests" / "fixtures" / "bad_router_inline_model.py"
    violations = check_file(fixture)

    assert len(violations) == 1
    assert "InlineDefinedResponse" in violations[0]
    assert str(fixture) in violations[0]


def test_real_routers_directory_has_no_violations():
    routers_dir = REPO_ROOT / "src" / "api" / "routers"
    violations = check_directory(routers_dir)

    assert violations == [], (
        "src/api/routers/*.py에 인라인 pydantic 모델 정의가 있다 — "
        "src/api/schemas/<domain>.py로 옮길 것: " + "; ".join(violations)
    )


def test_clean_router_file_has_no_violations(tmp_path):
    clean_router = tmp_path / "clean_router.py"
    clean_router.write_text(
        "from fastapi import APIRouter\n"
        "from src.api.schemas.activity import ActivityRead\n\n"
        "router = APIRouter()\n\n"
        "@router.get('/x')\n"
        "def get_x() -> ActivityRead:\n"
        "    ...\n",
        encoding="utf-8",
    )

    assert check_file(clean_router) == []
