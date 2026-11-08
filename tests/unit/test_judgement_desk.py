"""판정 화면(`/judge`)의 쓰기 거절·진행 개수·기존 판정 노출·페이지가 척도 선언을 따르는지 고정한다.

mongomock과 주입한 질문·후보만 쓴다. `TestClient`를 컨텍스트로 열지 않는 이유: 열면 기동 시
인덱스 생성이 진짜 데이터베이스를 향한다.
"""

from __future__ import annotations

import mongomock
import pytest
from fastapi.testclient import TestClient

from src.api import deps
from src.api.main import app
from src.api.services.judgement_desk_service import JudgementDeskService
from src.infra.repositories.judgement_repository import JudgementRepository
from src.shared.config.golden_candidates import Candidate, CandidateQuestion
from src.shared.config.golden_set import GoldenQuestion
from src.shared.config.judgement_scales import active_scale

SCALE = active_scale()
POSITIVE = next(iter(sorted(SCALE.positive)))
NEGATIVE = next(value for value in SCALE.values if value not in SCALE.positive)

QUESTION = "q1"
ITEMS = ("a", "b", "c")


@pytest.fixture
def db():
    return mongomock.MongoClient()["test"]


@pytest.fixture
def client(db):
    candidates = (
        CandidateQuestion(
            id=QUESTION,
            text="질문 하나",
            candidates=tuple(Candidate(id=i, source="s", title=f"제목 {i}") for i in ITEMS),
        ),
    )
    golden = (
        GoldenQuestion(
            id=QUESTION,
            text="질문 하나",
            expects_empty=False,
            gating=True,
            relevant=frozenset(),
            irrelevant=frozenset(),
            unjudged=frozenset(),
        ),
    )
    app.dependency_overrides[deps.get_judgement_desk_service] = lambda: JudgementDeskService(
        JudgementRepository(db),
        scale=SCALE,
        golden=lambda: golden,
        candidates=lambda: candidates,
    )
    yield TestClient(app)
    app.dependency_overrides.clear()


def _post(client, **overrides):
    body = {
        "question_id": QUESTION,
        "item_id": "a",
        "value": POSITIVE,
        "rationale": "본문이 질문을 직접 답한다",
        "judged_by": "kim",
    }
    return client.post("/judge/api/judgements", json={**body, **overrides})


def test_a_posted_judgement_is_persisted(client, db):
    response = _post(client)

    assert response.status_code == 201
    assert response.json()["state"] == "settled"
    stored = db["evaluation_judgements"].find_one({"item_id": "a"})
    assert stored["value"] == POSITIVE
    assert stored["judged_by"] == "kim"


def test_a_value_outside_the_scale_is_rejected_and_not_stored(client, db):
    response = _post(client, value="not-in-scale")

    assert 400 <= response.status_code < 500
    assert db["evaluation_judgements"].count_documents({}) == 0


@pytest.mark.parametrize("field", ["rationale", "judged_by"])
def test_an_empty_rationale_or_marker_is_rejected(client, db, field):
    response = _post(client, **{field: "   "})

    assert 400 <= response.status_code < 500
    assert db["evaluation_judgements"].count_documents({}) == 0


def test_an_item_outside_the_question_is_rejected(client, db):
    assert _post(client, item_id="zzz").status_code == 422
    assert db["evaluation_judgements"].count_documents({}) == 0


def test_the_list_counts_settled_conflicted_and_unmarked(client):
    _post(client, item_id="a", judged_by="kim")
    _post(client, item_id="b", judged_by="kim", value=POSITIVE)
    _post(client, item_id="b", judged_by="lee", value=NEGATIVE)

    listed = client.get("/judge/api/questions").json()

    (question,) = listed["questions"]
    assert (question["settled"], question["conflicted"], question["unmarked"]) == (1, 1, 1)
    assert listed["scale"]["values"] == list(SCALE.values)


def test_a_question_shows_who_judged_an_item_and_why(client):
    _post(client, item_id="a", judged_by="kim", rationale="근거는 이렇다")

    detail = client.get(f"/judge/api/questions/{QUESTION}").json()

    first = next(c for c in detail["candidates"] if c["item_id"] == "a")
    assert first["state"] == "settled"
    assert first["judgements"][0]["judged_by"] == "kim"
    assert first["judgements"][0]["rationale"] == "근거는 이렇다"
    assert next(c for c in detail["candidates"] if c["item_id"] == "c")["state"] == "unmarked"


def test_an_unknown_question_is_404(client):
    assert client.get("/judge/api/questions/nope").status_code == 404


def test_the_page_is_served_and_carries_every_declared_value(client):
    response = client.get("/judge")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    for value in SCALE.values:
        assert f'"{value}"' in response.text


def test_the_page_is_open_and_hidden_from_the_public_spec():
    assert not any(path.startswith("/judge") for path in app.openapi()["paths"])
