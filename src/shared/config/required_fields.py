"""
소스별 필수 필드 선언을 읽는다 — `pipelines/required_fields.toml`의 유일한 해석 지점.

역할/범위: **파일을 읽어 값으로 바꾸는 것만** 한다. 어떤 소스가 실제로 있는지는 소스 등록처가
정하고, 여기서는 그것을 import하지 않는다(레이어 규칙이기도 하고, 선언만 검사하는 도구가 수집
계층을 끌고 오지 않게 하기 위해서이기도 하다). 선언이 등록된 소스와 어긋나는 것은 테스트가 막는다.

왜 TOML인가: 표준 라이브러리로 읽는다(`tomllib`). 의존성을 더하면 로컬에서는 되고 운영 이미지에서
import가 실패하는 상태가 만들어진다. 그리고 사람이 손으로 고치는 파일이라 주석을 쓸 수 있어야 한다.

모양이 틀린 선언을 조용히 넘기지 않는다. 필드 목록이 문자열이 아닌 것으로 오면 채움률이 **항상
0이거나 항상 1**인 지표가 정상처럼 보고되므로, 읽는 시점에 거절한다.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from src.shared.config.settings import CRAWLING_ROOT
from src.shared.errors.base import ConfigurationError

#: 선언 파일의 기본 위치. 테스트는 다른 경로를 넘긴다.
DEFAULT_REQUIRED_FIELDS_PATH: Final = CRAWLING_ROOT / "pipelines" / "required_fields.toml"


class RequiredFieldsDeclarationError(ConfigurationError):
    """선언을 읽을 수 없거나 모양이 맞지 않다. 무엇을 고쳐야 하는지만 말한다."""

    code = "REQUIRED_FIELDS_DECLARATION"


@dataclass(frozen=True)
class SourceFields:
    """소스 하나의 선언."""

    required: tuple[str, ...]
    #: 게시 시각을 담은 raw 필드. 주지 않는 소스는 `None`.
    posted_field: str | None = None


def load_required_fields(path: Path | None = None) -> dict[str, SourceFields]:
    """소스 이름 -> 선언. 읽는 시점에 전부 검사한다."""
    source = path or DEFAULT_REQUIRED_FIELDS_PATH
    try:
        raw = tomllib.loads(source.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise RequiredFieldsDeclarationError(f"선언 파일이 없다: {source}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise RequiredFieldsDeclarationError(f"선언 파일을 읽을 수 없다({source}): {exc}") from exc

    declared = raw.get("sources")
    if not isinstance(declared, dict) or not declared:
        raise RequiredFieldsDeclarationError(f"{source}에 소스가 하나도 없다")
    return {name: _parse_source(name, body, source) for name, body in declared.items()}


def _parse_source(name: str, body: object, source: Path) -> SourceFields:
    if not isinstance(body, dict):
        raise RequiredFieldsDeclarationError(f"{source}의 소스 '{name}'이 표 형태가 아니다")
    required = body.get("required")
    if (
        not isinstance(required, list)
        or not required
        or not all(isinstance(item, str) and item.strip() for item in required)
    ):
        raise RequiredFieldsDeclarationError(
            f"{source}의 소스 '{name}'에 `required`가 비어 있거나 문자열 목록이 아니다"
        )
    posted = body.get("posted_field")
    if posted is not None and (not isinstance(posted, str) or not posted.strip()):
        raise RequiredFieldsDeclarationError(
            f"{source}의 소스 '{name}'의 `posted_field`가 비어 있다 — 주지 않으면 적지 않는다"
        )
    return SourceFields(required=tuple(required), posted_field=posted)
