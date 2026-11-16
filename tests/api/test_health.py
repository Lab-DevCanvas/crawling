"""`/health`와 **설정 오류**의 관계.

health는 배포 판정의 입구다. 설정이 깨진 채로도 health를 통과하면 그 배포는 "성공"으로 남고
자동 복구가 작동하지 않는다 — 그래서 검색 조합을 조립할 수 없으면 health가 실패해야 한다.

**프로세스는 죽이지 않는다.** 그 값의 일부는 그 기계의 손으로 만든 설정 파일에서 오므로, 죽이면
재시작 정책이 무한히 다시 띄우고 **옛 이미지로 되돌려도 같은 설정을 읽어 똑같이 죽는다** —
검색 설정 오류가 그 기계의 전면 장애가 된다. 그 두 성질을 함께 고정한다.
"""

import pytest
from fastapi.testclient import TestClient

from src.api.main import app as production_app
from src.shared.config import get_settings


def test_health_answers_when_the_configuration_is_sound(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


@pytest.fixture
def broken_variant(monkeypatch):
    monkeypatch.setenv("SEARCH_VARIANT", "없는-조합")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_a_broken_variant_makes_health_fail(broken_variant):
    """배포의 health 관문이 작동해야 설정이 깨진 배포가 되돌아간다."""
    with TestClient(production_app) as client:
        response = client.get("/health")

    assert response.status_code == 503
    assert response.json()["code"] == "SEARCH_VARIANT_SETUP"


def test_a_broken_variant_does_not_kill_the_process(broken_variant):
    """죽이면 재시작 루프에 빠지고, 기계의 설정이 원인이면 되돌려도 살아나지 않는다."""
    with TestClient(production_app) as client:
        # 프로세스가 살아 있다는 것은 **다른 경로가 답한다**는 뜻이다. 앞단이 연결 거부 대신
        # 503을 돌려주는 상태가 되고, 재부팅만으로 그 기계가 사라지지 않는다.
        assert client.get("/openapi.json").status_code == 200
