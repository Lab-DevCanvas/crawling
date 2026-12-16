"""원본에서 규칙으로 확정되는 공통 필드의 내용과, 정제 결과를 덮어쓰지 않는 저장을 검증한다."""

from datetime import UTC, datetime

import mongomock
import pytest

from src.core.services.collection.schema_mapping import normalize_item
from src.core.services.refinement.value_normalization import normalize_regions, regions_in_texts
from src.core.services.search_policy import eligibility
from src.core.types.ai_search import SearchProfile
from src.infra.repositories.activity_repository import ActivityRepository

_POLICY = {
    "source": "youthcenter",
    "policy_id": "1",
    "title": "청년 월세 지원",
    "keyword": "보조금",
    "category_large": "주거",
    "support_content": "월 최대 20만원을 12개월 지원한다.",
    "supervising_org": "지역경제과",
    "registrant_org": "청년정책관",
    "registrant_top_org_code": "6440000",
    "target_min_age": "19",
    "target_max_age": "34",
    "region_codes": "44130,44150",
    "school_codes": "0049010",
    "job_codes": "0013003",
    "income_code": "0043002",
    "income_min": "0",
    "income_max": "5000",
    "apply_url": "https://example.test/apply",
    "apply_period_code": "0057001",
    "period_status": "ongoing",
    "period_start": "2026-12-01",
    "period_end": "2026-12-31",
    "raw_period_text": "20261201 ~ 20261231",
}


def _normalized(**changes) -> dict:
    document = normalize_item("youthcenter", {**_POLICY, **changes})
    assert document is not None
    return document


def test_policy_fields_come_from_the_source_codes():
    document = _normalized()

    assert document["organization"]["name"] == "충청남도 지역경제과"
    assert document["regions"] == ["CHUNGNAM"]
    assert document["tags"] == ["보조금", "주거"]
    assert document["application"] == {
        "start_date": "2026-12-01",
        "deadline": "2026-12-31",
        "url": "https://example.test/apply",
        "evidence": "20261201 ~ 20261231",
    }
    # 한 문장에 최대·월별 금액이 섞여 있어 숫자로 확정하지 않는다.
    assert document["benefits"][0]["amount"] == "월 최대 20만원을 12개월 지원한다."
    assert document["benefits"][0]["amount_krw"] is None
    assert document["eligibility_rule"]["manual_checks"] == [
        "취업상태: 미취업자",
        "소득: 연소득 5,000만원 이하",
    ]


@pytest.mark.parametrize(
    ("profile", "expected"),
    [
        (SearchProfile(age=40, region="CHUNGNAM"), "ineligible"),
        (SearchProfile(age=25, region="SEOUL"), "ineligible"),
        (SearchProfile(age=25, region="CHUNGNAM"), "unknown"),
    ],
)
def test_policy_rule_is_usable_by_the_eligibility_judge(profile, expected):
    assert eligibility(_normalized(), profile) == expected


def test_policy_without_remaining_conditions_is_eligible():
    document = _normalized(job_codes="0013010", income_code="0043001")
    profile = SearchProfile(age=25, region="CHUNGNAM")
    assert eligibility(document, profile) == "eligible"


def test_exceptions_in_the_description_stop_automatic_rejection():
    """군 복무 기간만큼 상한을 늘리거나 관내 대학 재학생을 받는 정책을 부적격으로 판정하지 않는다."""
    document = _normalized(
        additional_qualification="군 복무 기간만큼 연령 상한 연장, 도내 대학 재학생 포함"
    )
    assert document["eligibility_rule"]["groups"] == []
    assert "연령 19세 이상 34세 이하" in document["eligibility_rule"]["manual_checks"]
    assert eligibility(document, SearchProfile(age=36, region="SEOUL")) == "unknown"


def test_business_period_is_not_reported_as_an_application_deadline():
    application = _normalized(apply_period_code="0057002")["application"]
    assert application["deadline"] is None


def test_prize_amounts_are_numbers_only_when_the_source_separates_them():
    document = normalize_item(
        "campuspick",
        {"contest_id": "1", "title": "공모전", "prize_top": "3000000", "prize_total": "0"},
    )
    assert [(b["type"], b["amount_krw"]) for b in document["benefits"]] == [("최고 상금", 3000000)]


@pytest.mark.parametrize(
    ("title", "regions"),
    [("기초연금", ["NATIONWIDE"]), ("도서민 여객선 운임지원", []), ("제주 농어민 지원", [])],
)
def test_central_government_service_is_nationwide_unless_it_names_an_area(title, regions):
    assert normalize_item("bokjiro", {"service_id": "1", "title": title})["regions"] == regions


def test_region_text_uses_the_leading_province():
    assert normalize_regions(["경기 광주시"]) == ["GYEONGGI"]
    assert normalize_regions(["전남광주통합특별시"]) == ["GWANGJU", "JEONNAM"]
    assert regions_in_texts(["서울, 부산", "수도권 제외"]) == ["SEOUL", "BUSAN"]


def test_recollection_keeps_refined_fields_and_updates_the_rest():
    database = mongomock.MongoClient()["structured"]
    repository = ActivityRepository(database)
    repository.upsert_one(_normalized())
    now = datetime.now(UTC)
    database.common_activities.update_one(
        {},
        {
            "$set": {
                "refined_at": now,
                "organization": {"name": "정제 기관", "evidence": "근거"},
                "eligibility_classified_at": now,
                "eligibility_rule": {"groups": [], "manual_checks": ["정제 조건"]},
            }
        },
    )

    repository.upsert_one(_normalized(title="청년 월세 지원(변경)"))

    stored = database.common_activities.find_one()
    assert stored["title"] == "청년 월세 지원(변경)"
    assert stored["organization"]["name"] == "정제 기관"
    assert stored["eligibility_rule"]["manual_checks"] == ["정제 조건"]


def test_recollection_updates_fields_that_were_never_refined():
    database = mongomock.MongoClient()["structured_plain"]
    repository = ActivityRepository(database)
    repository.upsert_one(_normalized())
    repository.upsert_one(_normalized(region_codes="11110"))
    assert database.common_activities.find_one()["regions"] == ["SEOUL"]
