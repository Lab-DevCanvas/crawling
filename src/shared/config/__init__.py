"""설정 계층의 공개 진입점 — 모든 계층이 `from src.shared.config import get_settings`로 쓴다.

구현은 `settings.py` 하나에 있고, 이 모듈은 그 공개 이름만 다시 내보낸다.
"""

from src.shared.config.settings import CRAWLING_ROOT, Settings, get_settings
from src.shared.config.variants import (
    NONE_IMPLEMENTATION,
    STAGE_NAMES,
    SearchVariant,
    VariantCatalog,
    VariantDeclarationError,
    load_catalog,
)

__all__ = [
    "CRAWLING_ROOT",
    "NONE_IMPLEMENTATION",
    "STAGE_NAMES",
    "SearchVariant",
    "Settings",
    "VariantCatalog",
    "VariantDeclarationError",
    "get_settings",
    "load_catalog",
]
