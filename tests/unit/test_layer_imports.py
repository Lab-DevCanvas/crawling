"""
`scripts/checks/layer_imports.py`(CLI 진입점: `scripts/check_layer_imports.py`) 자체 테스트.

역할/범위: 레이어 간 import 방향 규칙표(`LAYER_RULES`)를 강제하는 검사기가 금지된 import를
잡아내고 허용된 import에는 오탐을 내지 않는지, 그리고 저장소 자체가 그 규칙을 지키는지
검증한다.
"""

from pathlib import Path

from scripts.checks.layer_imports import (
    AI_PROVIDER_SDKS,
    LAYER_RULES,
    STORAGE_DRIVERS,
    UNRULED_FILES,
    check_file,
    check_repo,
    unruled_files,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES = REPO_ROOT / "tests" / "fixtures"


def _forbidden_for(layer: str) -> tuple[str, ...]:
    """규칙표에서 레이어 하나의 금지 목록을 꺼낸다 — 테스트가 목록을 따로 베껴 쓰지 않게."""
    return next(forbidden for name, forbidden, _ in LAYER_RULES if name == layer)


def test_detects_forbidden_imports_in_bad_fixture():
    violations = check_file(
        FIXTURES / "bad_layer_import.py", _forbidden_for("src/core"), "테스트 이유"
    )

    messages = " | ".join(violations)
    assert len(violations) == 3, violations
    assert "pymongo" in messages
    # 관계형 저장소를 함께 쓰기로 했으므로 그 드라이버도 도메인 계층에서 금지된다
    # (STORAGE_DRIVERS가 두 저장 기술의 단일 출처다).
    assert "sqlalchemy" in messages
    assert "src.infra.repositories.raw_repository" in messages
    assert "테스트 이유" in messages


def test_every_layer_but_infra_forbids_all_storage_drivers():
    """저장 기술 드라이버 목록이 늘었을 때 어느 계층이 조용히 빠지는 것을 막는다 — 구현체를 두는
    `src/infra`만 저장 기술을 알아도 된다."""
    for layer, forbidden, _ in LAYER_RULES:
        if layer == "src/infra":
            continue
        missing = [d for d in STORAGE_DRIVERS if d not in forbidden]
        assert missing == [], f"{layer}가 금지하지 않는 저장 드라이버: {missing}"


def test_allowed_imports_are_not_flagged():
    violations = check_file(
        FIXTURES / "good_layer_import.py", _forbidden_for("src/core"), "테스트 이유"
    )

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
        "src/api/streams",
        "src/api/schemas",
        "src/api/responses",
        "src/api/params",
        "src/api/auth",
        "src/api/errors",
        "src/api/middleware",
        "src/core",
        "src/infra",
        # 파일 하나만 좁혀 둔 예외 — `scripts/`의 알림 한 벌을 쓰는 유일한 자리다.
        "src/infra/alerting.py",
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


def test_responses_rule_detects_service_and_handler_imports():
    """`src/api/responses/`는 문서화 상수만 둔다 — 서비스·에러 핸들러 import를 잡아야 한다."""
    violations = check_file(
        FIXTURES / "bad_responses_layer_import.py",
        _forbidden_for("src/api/responses"),
        "테스트 이유",
    )

    messages = " | ".join(violations)
    assert len(violations) == 2, violations
    assert "src.api.services.activity_service" in messages
    assert "src.api.errors.problem_details" in messages
    assert "fastapi" not in messages, "상태코드 상수를 쓰는 fastapi import는 정당하다"


def test_responses_rule_allows_status_and_schema_imports(tmp_path):
    module = tmp_path / "module.py"
    module.write_text(
        "from fastapi import status\n"
        "from src.api.schemas.errors import ProblemDetail\n"
        "from src.api.responses.common import problem_response\n",
        encoding="utf-8",
    )

    assert check_file(module, _forbidden_for("src/api/responses"), "테스트 이유") == []


def test_params_rule_detects_repository_and_presenter_imports():
    violations = check_file(
        FIXTURES / "bad_params_layer_import.py", _forbidden_for("src/api/params"), "테스트 이유"
    )

    messages = " | ".join(violations)
    assert len(violations) == 2, violations
    assert "src.infra.repositories.activity_repository" in messages
    assert "src.api.presenters.activity_presenter" in messages
    assert "fastapi" not in messages, "별칭의 알맹이인 fastapi.Query import는 정당하다"


def test_params_rule_allows_query_alias_ingredients(tmp_path):
    module = tmp_path / "module.py"
    module.write_text(
        "from typing import Annotated\n"
        "from fastapi import Query\n"
        "from src.shared.generated.raw_source_enum import RawSource\n",
        encoding="utf-8",
    )

    assert check_file(module, _forbidden_for("src/api/params"), "테스트 이유") == []


def test_errors_rule_detects_storage_and_service_imports():
    violations = check_file(
        FIXTURES / "bad_errors_layer_import.py", _forbidden_for("src/api/errors"), "테스트 이유"
    )

    messages = " | ".join(violations)
    assert len(violations) == 2, violations
    assert "bson" in messages
    assert "src.api.services.raw_service" in messages


def test_errors_rule_allows_transport_and_exception_imports(tmp_path):
    """핸들러는 예외를 HTTP 응답으로 바꾸는 자리라 fastapi와 예외 정의는 정당하다."""
    module = tmp_path / "module.py"
    module.write_text(
        "from fastapi.responses import JSONResponse\n"
        "from src.api.middleware.correlation import get_correlation_id\n"
        "from src.shared.errors.base import AppError\n",
        encoding="utf-8",
    )

    assert check_file(module, _forbidden_for("src/api/errors"), "테스트 이유") == []


def test_middleware_rule_detects_api_layer_and_db_imports():
    violations = check_file(
        FIXTURES / "bad_middleware_layer_import.py",
        _forbidden_for("src/api/middleware"),
        "테스트 이유",
    )

    messages = " | ".join(violations)
    assert len(violations) == 2, violations
    assert "src.api.schemas.activity" in messages
    assert "src.infra.db" in messages


def test_middleware_rule_allows_asgi_primitives(tmp_path):
    module = tmp_path / "module.py"
    module.write_text(
        "import uuid\n"
        "from starlette.middleware.base import BaseHTTPMiddleware\n"
        "from starlette.requests import Request\n",
        encoding="utf-8",
    )

    assert check_file(module, _forbidden_for("src/api/middleware"), "테스트 이유") == []


def test_logging_setup_rule_detects_transport_and_db_imports():
    """로깅 구성은 공용 바닥에 있다 — 그 폴더의 규칙이 전달 방식과 저장 기술을 모두 막는다.

    파일 하나짜리 규칙을 두지 않는 이유: 로깅 구성이 `src/shared/observability/`로 옮겨지면서
    그 폴더의 규칙이 이미 `fastapi`와 저장 드라이버를 막는다. 같은 금지를 파일 규칙으로 한 번 더
    적으면 두 벌이 되고, 폴더 쪽을 고친 날 파일 쪽만 남는다.
    """
    violations = check_file(
        FIXTURES / "bad_logging_setup_layer_import.py",
        _forbidden_for("src/shared"),
        "테스트 이유",
    )

    messages = " | ".join(violations)
    assert len(violations) == 2, violations
    assert "fastapi" in messages
    assert "src.infra.db" in messages


def test_logging_setup_rule_allows_settings_type(tmp_path):
    """로깅 구성은 `Settings`를 인자로 받는다 — 설정 타입 import는 막지 않는다."""
    module = tmp_path / "module.py"
    module.write_text(
        "import logging\nfrom src.shared.config import Settings\n",
        encoding="utf-8",
    )

    assert check_file(module, _forbidden_for("src/shared"), "테스트 이유") == []


def test_rule_target_can_be_a_single_file():
    """규칙 대상은 디렉터리뿐 아니라 파일 하나일 수도 있다 — 실제 파일에 적용되는지 확인한다."""
    forbidden = _forbidden_for("src/infra/alerting.py")
    alerting = REPO_ROOT / "src" / "infra" / "alerting.py"

    assert check_file(alerting, forbidden, "테스트 이유") == []


def test_file_under_src_without_rule_is_reported(tmp_path):
    """`src/` 아래에 규칙도 등록도 없는 파일이 생기면 위반으로 보고한다."""
    (tmp_path / "src" / "newlayer").mkdir(parents=True)
    (tmp_path / "src" / "newlayer" / "thing.py").write_text("x = 1\n", encoding="utf-8")

    violations = unruled_files(tmp_path)

    assert len(violations) == 1, violations
    assert "newlayer/thing.py" in violations[0]
    assert "UNRULED_FILES" in violations[0]


def test_unruled_files_entries_exist_and_have_reasons():
    """비대상 목록이 낡지 않게 — 적힌 파일이 실재하고 이유가 붙어 있어야 한다."""
    for relative, reason in UNRULED_FILES.items():
        assert (REPO_ROOT / relative).is_file(), relative
        assert reason, relative


# ---------------------------------------------------------------------------
# AI 공급자 SDK — 도메인은 어느 AI를 쓰는지 모른다
# ---------------------------------------------------------------------------
def test_domain_cannot_import_an_ai_provider_sdk(tmp_path):
    """정제 모듈이 벤더 SDK를 직접 import하고 있었고, 그래서 어느 모델이 도는지 코드만 보고는
    알 수 없었다. 같은 일이 다시 생기면 검사가 막는다.

    import 형태를 네 가지로 확인한다 — 한 형태만 막으면 다른 형태로 빠져나간다.
    """
    for statement in (
        "import anthropic",
        "from anthropic import Anthropic",
        "import openai",
        "from google.auth import default",
    ):
        source = tmp_path / "leaky.py"
        source.write_text(f"{statement}\n", encoding="utf-8")

        violations = check_file(source, AI_PROVIDER_SDKS, "도메인은 어느 AI 공급자인지 모른다")

        assert violations, f"`{statement}`를 잡지 못한다"


def test_the_domain_rule_actually_lists_the_provider_sdks():
    """규칙에 목록이 빠져 있으면 위의 테스트가 통과해도 **실제 검사는 꺼져 있다.**"""
    domain_rule = next(rule for rule in LAYER_RULES if rule[0] == "src/core")

    for sdk in AI_PROVIDER_SDKS:
        assert sdk in domain_rule[1], f"도메인 규칙에 `{sdk}`가 없다"


def test_the_infra_layer_may_use_provider_sdks():
    """구현 계층이 SDK를 못 쓰면 어디서도 쓸 수 없다 — 규칙이 일을 막아서는 안 된다."""
    infra_rule = next(rule for rule in LAYER_RULES if rule[0] == "src/infra")

    for sdk in AI_PROVIDER_SDKS:
        assert sdk not in infra_rule[1]


def test_stream_layer_rejects_storage_and_provider_dependencies(tmp_path):
    path = tmp_path / "bad_stream.py"
    path.write_text("import psycopg\nfrom src.infra import db\nfrom openai import OpenAI\n")
    assert len(check_file(path, _forbidden_for("src/api/streams"), "stream")) == 3
