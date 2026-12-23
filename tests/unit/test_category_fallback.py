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
        assert len(config["responseJsonSchema"]["properties"]["code"]["enum"]) == 52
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


def test_restore_original_quote_and_preserve_cache():
    from src.core.services.refinement.category_fallback import reuse_fallback

    doc = DOC | {"summary": "의료비\n  부담을 줄입니다"}
    result = {"main_category": "POLICY", "sub_categories": []}
    with Runner() as runner:
        ai = fallback(runner, VALID)
        assert ai.fill(doc, result)
        assert not ai.rejections
    assert result["_category_ai"]["evidence"] == doc["summary"]
    restored = {"main_category": "POLICY"}
    cached = result["_category_ai"] | {"evidence_source": "source_recheck"}
    assert reuse_fallback(doc, restored, cached)
    assert restored["_category_ai"] == cached


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        ({"code": "NONE"}, "abstained"),
        ({"code": "BAD"}, "invalid_code"),
        ({"confidence": 0.84}, "confidence"),
        ({"evidence": "의료비"}, "quote_length"),
        ({"evidence": "의료비 지원합니다"}, "quote_mismatch"),
        ({"code": "JOB_INTERN"}, "keyword_mismatch"),
    ],
)
def test_rejection_counts_exclude_document_content(fake_db, answer, reason):
    repo = ActivityRepository(fake_db)
    repo.upsert_one(DOC)
    with Runner() as runner:
        ai = fallback(runner, VALID | answer)
        stats = repo.backfill_categories(apply=False, limit=0, fallback=ai)
        assert ai.rejections == {reason: 1}
        assert stats["ai_rejected_" + reason] == stats["without_sub"] == 1


def test_event_staff_is_not_an_attendee():
    doc = DOC | {"title": "박람회 스태프 모집"}
    with Runner() as runner:
        ai = fallback(runner, VALID | {"code": "ACTIVITY_EVENT", "evidence": doc["title"]})
        assert not ai.fill(doc, {"main_category": "ACTIVITY"})
        assert ai.rejections == {"staff_recruitment": 1}


@pytest.mark.parametrize(
    ("code", "quote", "method"),
    [
        ("POLICY_FINANCE", "청년 융자 지원", "synonym"),
        ("POLICY_FINANCE", "청년의 목돈 마련을 돕습니다", "purpose"),
        ("STARTUP_SPACE", "창업기업에 사무실 제공", "purpose"),
        ("ACTIVITY_EVENT", "Korea EXPO 2027", "synonym"),
        ("POLICY_GENERAL", "저소득 가정 비용 지원", "purpose"),
    ],
)
def test_meaning_evidence_and_cache(code, quote, method):
    from src.core.services.refinement.category_fallback import reuse_fallback

    doc = DOC | {"summary": quote}
    parent = code.split("_", 1)[0]
    result = {"main_category": parent}
    with Runner() as runner:
        ai = fallback(runner, VALID | {"code": code, "evidence": quote})
        assert ai.fill(doc, result)
    assert result["_category_ai"]["match_method"] == method
    assert reuse_fallback(doc, {"main_category": parent}, result["_category_ai"])


@pytest.mark.parametrize(
    ("code", "quote", "score"),
    [
        ("POLICY_FINANCE", "청년 융자 지원", 0.89),
        ("POLICY_FINANCE", "청년 융자 지원 제외", 0.99),
        ("ACTIVITY_EVENT", "Korea EXPO 운영요원 모집", 1.0),
        ("ACTIVITY_LECTURE", "초청강좌 강사 모집", 0.9),
        ("EDUCATION_TECH", "채용 연계 Python 과정", 0.99),
        ("POLICY_GENERAL", "저소득 가정 대상", 0.99),
        ("POLICY_GENERAL", "저소득 가정 지원. 일반 참가자 비용 지원", 0.99),
    ],
)
def test_meaning_requires_purpose_and_high_confidence(code, quote, score):
    with Runner() as runner:
        ai = fallback(runner, {"code": code, "confidence": score, "evidence": quote})
        assert not ai.fill(DOC | {"summary": quote}, {"main_category": "POLICY"})
        assert ai.rejections == {("meaning_confidence" if score < 0.9 else "keyword_mismatch"): 1}


def test_synonym_cannot_replace_the_parent():
    doc = DOC | {"title": "산업기술 EXPO 참가 안내"}
    with Runner() as runner:
        ai = fallback(runner, VALID | {"code": "ACTIVITY_EVENT", "evidence": doc["title"]})
        assert not ai.fill(doc, {"main_category": "POLICY"})
        assert ai.rejections == {"meaning_parent": 1}
