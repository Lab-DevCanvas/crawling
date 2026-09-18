"""설정 계층의 공개 진입점 — 모든 계층이 `from src.shared.config import get_settings`로 쓴다.

구현은 `settings.py` 하나에 있고, 이 모듈은 그 공개 이름만 다시 내보낸다.
"""

from src.shared.config.settings import CRAWLING_ROOT, Settings, get_settings

__all__ = ["CRAWLING_ROOT", "Settings", "get_settings"]
