"""미분류 AI 보충의 요청 경계·호출 상한·검증·재수집을 네트워크 없이 확인한다."""

import json
from asyncio import Runner

import httpx
import pytest

from src.core.services.refinement.category_fallback import CategoryFallback
from src.core.services.refinement.structured_extractor import StructuredExtractor
from src.infra.ai_google import GoogleAI
from src.infra.google_category_extractor import GoogleSchemaGuidedText
from src.infra.repositories.activity_repository import ActivityRepository

DOC = {
    "source": "bokjiro",
    "source_native_id": "123",
    "category": "youth-policy",
    "title": "맞춤 지원",
    "summary": "의료비 부담을 줄입니다. 010-1234-5678 hello@example.com",
}
VALID = {"code": "POLICY_HEALTH", "confidence": 0.9, "evidence": "의료비 부담을 줄입니다"}


def fallback(runner, answer, limit=1):
    def reply(request):
        body = json.loads(request.content)
        assert "UNTRUSTED_DOCUMENT" in body["systemInstruction"]["parts"][0]["text"]
        assert "010-1234" not in str(body) and "hello@example.com" not in str(body)
        config = body["generationConfig"]
        assert config["maxOutputTokens"] == 300
        assert len(config["responseJsonSchema"]["properties"]["code"]["enum"]) == 46
        if answer is None:
            return httpx.Response(402)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(answer)}]}}
                ]
            },
        )

    provider = GoogleAI(
        "key",
        "model",
        "model",
        "embed",
        2,
        1,
        httpx.MockTransport(reply),
        base_url="https://example.com",
    )
    return CategoryFallback(StructuredExtractor(GoogleSchemaGuidedText(provider, runner)), limit)


@pytest.mark.parametrize(
    "bad",
    [
        {"code": "JOB_INTERN"},
        {"code": "NONE"},
        {"confidence": True},
        {"confidence": 0.84},
        {"confidence": 1.1},
        {"evidence": "없는 근거입니다"},
    ],
)
def test_invalid_or_unverified_answer(bad):
    with Runner() as runner:
        ai = fallback(runner, VALID | bad)
        result = {"main_category": "POLICY", "sub_categories": []}
        assert not ai.fill(DOC, result)
        assert not result["sub_categories"]
        assert ai.calls == 1 and not ai.errors


def test_provider_failure_stops_more_calls(fake_db):
    repo = ActivityRepository(fake_db)
    for i in range(3):
        repo.upsert_one(DOC | {"source_native_id": str(i)})
    with Runner() as runner:
        stats = repo.backfill_categories(apply=False, limit=0, fallback=fallback(runner, None, 3))
    assert stats["ai_calls"] == stats["ai_errors"] == 1
    assert stats["ai_error_status"] == 402
    assert stats["without_sub"] == 3


def test_backfill_cache_and_budget(fake_db):
    repo = ActivityRepository(fake_db)
    for i, title in enumerate(["장학금", "맞춤 지원", "다른 사업"]):
        repo.upsert_one(DOC | {"source_native_id": str(i), "title": title})
    col = fake_db.common_activities
    with Runner() as runner:
        stats = repo.backfill_categories(apply=False, limit=0, fallback=fallback(runner, VALID))
        assert stats["sources"]["bokjiro"] == {"total": 3, "rule": 1, "ai": 1, "without_sub": 1}
        assert not col.find_one({"_category_ai": {"$exists": True}})
        stats = repo.backfill_categories(apply=True, limit=0, fallback=fallback(runner, VALID))
        assert stats["ai_calls"] == stats["updated"] == 1
    item = DOC | {"source_native_id": "1"}
    repo.upsert_one(item)
    assert col.find_one({"source_native_id": "1"})["sub_categories"] == ["POLICY_HEALTH"]
    assert repo.backfill_categories(apply=True, limit=0)["sources"]["bokjiro"]["cached"] == 1
    repo.upsert_one(item | {"summary": "새 목적"})
    assert col.find_one({"source_native_id": "1"})["sub_categories"] == []
    assert not col.find_one({"_category_ai": {"$exists": True}})


def test_corrected_parent_is_reused_for_same_input(fake_db):
    repo = ActivityRepository(fake_db)
    item = DOC | {"category": "activity", "summary": "취약계층 학비 보조 사업입니다."}
    repo.upsert_one(item)
    answer = VALID | {"code": "POLICY_SCHOLARSHIP", "evidence": "취약계층 학비 보조"}
    with Runner() as runner:
        stats = repo.backfill_categories(apply=True, limit=0, fallback=fallback(runner, answer))
        assert stats["POLICY"] == 1
    repo.upsert_one(item)
    stored = fake_db.common_activities.find_one()
    assert stored["category"] == "activity"
    assert stored["main_category"] == "POLICY"
    assert stored["sub_categories"] == ["POLICY_SCHOLARSHIP"]
    assert repo.backfill_categories(apply=False, limit=0)["sources"]["bokjiro"]["cached"] == 1


def test_general_welfare_does_not_imply_youth_support():
    doc = DOC | {"summary": "지역주민 생활지원 사업"}
    with Runner() as runner:
        ai = fallback(runner, VALID | {"code": "POLICY_WELFARE", "evidence": doc["summary"]})
        assert not ai.fill(doc, {"main_category": "POLICY", "sub_categories": []})
