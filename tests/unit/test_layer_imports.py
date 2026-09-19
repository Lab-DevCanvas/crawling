"""
`scripts/checks/layer_imports.py`(CLI 진입점: `scripts/check_layer_imports.py`) 자체 테스트.

역할/범위: 레이어 간 import 방향 규칙표(`LAYER_RULES`)를 강제하는 검사기가 금지된 import를
잡아내고 허용된 import에는 오탐을 내지 않는지, 그리고 저장소 자체가 그 규칙을 지키는지
검증한다.
"""

from pathlib import Path

from scripts.checks.layer_imports import LAYER_RULES, check_file, check_repo

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES = REPO_ROOT / "tests" / "fixtures"
_CORE_FORBIDDEN = ("fastapi", "pymongo", "bson", "src.api", "src.infra")


def _forbidden_for(layer: str) -> tuple[str, ...]:
    """규칙표에서 레이어 하나의 금지 목록을 꺼낸다 — 테스트가 목록을 따로 베껴 쓰지 않게."""
    return next(forbidden for name, forbidden, _ in LAYER_RULES if name == layer)


def test_detects_forbidden_imports_in_bad_fixture():
    violations = check_file(FIXTURES / "bad_layer_import.py", _CORE_FORBIDDEN, "테스트 이유")

    messages = " | ".join(violations)
    assert len(violations) == 2, violations
    assert "pymongo" in messages
    assert "src.infra.repositories.raw_repository" in messages
    assert "테스트 이유" in messages


def test_allowed_imports_are_not_flagged():
    violations = check_file(FIXTURES / "good_layer_import.py", _CORE_FORBIDDEN, "테스트 이유")

    assert violations == []


def test_prefix_match_does_not_flag_unrelated_module(tmp_path):
    """`src.api`를 금지해도 `src.apiary` 같은 다른 이름은 걸리지 않아야 한다."""
    module = tmp_path / "module.py"
    module.write_text("from src.apiary import Thing\nimport pymongolite\n", encoding="utf-8")

    assert check_file(module, ("src.api", "pymongo"), "테스트 이유") == []


def test_repository_has_no_layer_violations():
    """저장소 전체가 규칙표를 지킨다 — CI와 동일한 검사를 테스트에서도 한 번 돌린다."""
    assert check_repo(REPO_ROOT) == []


def test_layer_rules_cover_expected_layers():
    layers = {layer for layer, _, _ in LAYER_RULES}

    assert layers == {
        "src/api/routers",
        "src/api/services",
        "src/api/presenters",
        "src/api/schemas",
        "src/core",
        "src/infra",
        "src/collectors",
        "src/shared",
    }
    for _layer, forbidden, reason in LAYER_RULES:
        assert forbidden, "금지 목록이 빈 규칙은 의미가 없다"
        assert reason, "규칙에는 이유가 붙어 있어야 한다"


def test_shared_rule_detects_other_layer_imports():
    """`src/shared/`는 다른 계층을 하나도 모른다 — 픽스처의 두 import를 모두 잡아야 한다."""
    violations = check_file(
        FIXTURES / "bad_shared_layer_import.py", _forbidden_for("src/shared"), "테스트 이유"
    )

    messages = " | ".join(violations)
    assert len(violations) == 2, violations
    assert "fastapi" in messages
    assert "src.core.types.persistence.source_config" in messages


def test_shared_rule_allows_intra_layer_and_third_party_imports(tmp_path):
    """shared 자신·표준 라이브러리·pydantic은 막지 않는다(오탐 방지)."""
    module = tmp_path / "module.py"
    module.write_text(
        "from enum import Enum\n"
        "from pydantic import BaseModel\n"
        "from src.shared.errors.base import AppError\n",
        encoding="utf-8",
    )

    assert check_file(module, _forbidden_for("src/shared"), "테스트 이유") == []


def test_presenter_rule_detects_transport_and_service_imports():
    violations = check_file(
        FIXTURES / "bad_presenter_layer_import.py",
        _forbidden_for("src/api/presenters"),
        "테스트 이유",
    )

    messages = " | ".join(violations)
    assert len(violations) == 2, violations
    assert "fastapi" in messages
    assert "src.api.services.activity_service" in messages


def test_presenter_rule_allows_schema_and_domain_type_imports(tmp_path):
    module = tmp_path / "module.py"
    module.write_text(
        "from src.api.schemas.activity import ActivityRead\n"
        "from src.core.types.persistence.source_config import COLLECTION_TYPES\n",
        encoding="utf-8",
    )

    assert check_file(module, _forbidden_for("src/api/presenters"), "테스트 이유") == []


def test_schema_rule_detects_storage_imports():
    violations = check_file(
        FIXTURES / "bad_schema_layer_import.py", _forbidden_for("src/api/schemas"), "테스트 이유"
    )

    messages = " | ".join(violations)
    assert len(violations) == 2, violations
    assert "bson" in messages
    assert "src.infra.repositories.raw_repository" in messages


def test_schema_rule_allows_pydantic_and_generated_models(tmp_path):
    module = tmp_path / "module.py"
    module.write_text(
        "from pydantic import BaseModel, Field\n"
        "from src.shared.generated.raw_item_schemas import RAW_ITEM_MODELS\n",
        encoding="utf-8",
    )

    assert check_file(module, _forbidden_for("src/api/schemas"), "테스트 이유") == []
