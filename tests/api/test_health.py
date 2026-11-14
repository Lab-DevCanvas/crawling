"""`/health`와 **기동 거절**의 관계.

health는 배포 판정의 입구다. 설정이 깨진 채로도 서버가 떠서 health를 통과하면 그 배포는
"성공"으로 남고, 자동 복구가 작동하지 않는다 — 그래서 기동 시 조립 검증이 실패하면 health까지
가지 못해야 한다.
"""

import pytest
from fastapi.testclient import TestClient

from src.api.main import app as production_app
from src.shared.config import get_settings
from src.shared.errors.ai_search import SearchVariantSetupError


def test_health_answers_when_the_configuration_is_sound(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_a_broken_variant_keeps_the_server_from_starting(monkeypatch):
    """**health가 통과하지 못해야** 배포의 자동 복구가 작동한다.

    지금까지는 선언이 깨진 채로도 서버가 떠서 health를 통과했고 검색만 전부 거절됐다 — 그
    배포는 "성공"으로 남았다. 기동이 거절되면 그 리비전은 옛 이미지로 되돌아간다.
    """
    monkeypatch.setenv("SEARCH_VARIANT", "없는-조합")
    get_settings.cache_clear()
    try:
        with pytest.raises(SearchVariantSetupError), TestClient(production_app):
            pass
    finally:
        get_settings.cache_clear()
