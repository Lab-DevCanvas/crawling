"""수집 원문이 정제 여부와 관계없이 조회 모델까지 보존되는지 검증한다."""

from src.collectors.registry import SOURCE_REGISTRY
from src.core.services.collection.collected_content import SOURCE_CONTENT_FIELDS, collected_content
from src.core.services.collection.schema_mapping import normalize_item
from src.infra.repositories.activity_dto_mapper import to_dto


def test_all_registered_sources_have_explicit_content_mapping():
    assert set(SOURCE_CONTENT_FIELDS) == set(SOURCE_REGISTRY)


def test_job_conditions_remain_separate_from_ai_eligibility():
    result = normalize_item(
        "jobkorea",
        {
            "source_job_id": "123",
            "location": "서울 용산구",
            "experience": "신입·경력",
            "positions": [{"title": "팀장", "experience": "경력 8년 이상"}],
            "position_count": 2,
        },
    )
    assert result is not None
    dto = to_dto(result)
    assert dto.collected_content is not None
    assert dto.collected_content.facts[0].value == "서울 용산구"
    assert dto.collected_content.facts[-1].value == "전체 2개 · 상세 1개 수집"
    assert dto.eligibility_rule is None
    assert dto.regions == []


def test_public_fields_only_and_empty_content_backward_compatible():
    assert collected_content(
        "linkareer_activity", {"manager_phone": "private", "detail_text": "본문"}
    ) == {"description": "본문", "facts": []}
    assert collected_content("jobkorea", {}) is None
    assert to_dto({}).collected_content is None


def test_list_and_invalid_values_do_not_leak_raw_objects():
    content = collected_content(
        "bokjiro",
        {
            "apply_methods": ["온라인", " 방문 ", {"secret": "value"}],
            "target_detail": {"unexpected": "object"},
        },
    )
    assert content == {
        "description": None,
        "facts": [{"key": "apply_methods", "label": "신청방법", "value": "온라인 · 방문"}],
    }


def test_activity_fields_survive_dto_and_api():
    from src.api.schemas.activity import CollectedContent

    result = normalize_item(
        "linkareer_activity",
        {
            "activity_id": "1",
            "title": "교육",
            "regions": ["지역 제한없음"],
            "detail_text": "📍 교육 장소 : 서울특별시 강남구\n• 수업방식 : 오프라인",
        },
    )
    assert result is not None
    content = result["collected_content"]
    dto = to_dto(result).collected_content
    assert dto and dto.activity_regions == ["SEOUL"] and dto.activity_mode == "OFFLINE"
    parsed = CollectedContent.model_validate(content)
    assert (
        parsed.activity_mode == dto.activity_mode
        and parsed.activity_regions == dto.activity_regions
    )


def test_activity_fields_accept_only_explicit_evidence():
    from src.core.services.collection.activity_fields import activity_fields

    def parse(text):
        return activity_fields({"description": text})

    assert parse("교육은 100% 비대면") == {"activity_mode": "ONLINE"}
    assert parse("활동 형태: 온라인 + 오프라인\n활동 지역: 서울 · 경기") == {
        "activity_mode": "HYBRID",
        "activity_regions": ["SEOUL", "GYEONGGI"],
    }
    assert parse("진행 방식: 온·오프라인 병행") == {"activity_mode": "HYBRID"}
    assert parse("활동 지역: 전국") == {"activity_regions": ["NATIONWIDE"]}
    for text in (
        "온라인 접수\n기관 주소: 서울",
        "방식: 온라인",
        "활동 방식: 온라인 또는 오프라인 선택",
        "근무지: 수도권 제외",
        "장소: 면접 부산",
        "근무형태: 정규직",
        "활동 지역: 서울\n활동 지역: 부산",
        "활동방식: 대면\n수업방식: 재택",
    ):
        assert parse(text) == {}


def test_recollection_removes_obsolete_activity_fields(fake_db):
    from src.infra.repositories.activity_repository import ActivityRepository

    repo = ActivityRepository(fake_db)
    raw = {
        "source_job_id": "123",
        "title": "공고",
        "location": "서울전체",
        "detail_text": "근무 형태: 재택",
    }
    repo.upsert_one(normalize_item("jobkorea", raw))
    assert fake_db.common_activities.find_one()["collected_content"]["activity_mode"] == "ONLINE"
    repo.upsert_one(
        normalize_item("jobkorea", raw | {"location": "부산", "detail_text": "새 본문"})
    )
    updated = fake_db.common_activities.find_one()["collected_content"]
    assert updated["activity_regions"] == ["BUSAN"] and "activity_mode" not in updated


def test_activity_mode_from_participation_context():
    from src.core.services.collection.activity_fields import activity_fields

    for text, expected in (
        ("교육은 비대면으로 진행합니다.", "ONLINE"),
        ("수업은 비 대면으로 진행됩니다", "ONLINE"),
        ("진행 방식: 구글 미트", "ONLINE"),
        ("정기 오프라인 모임 필수", "OFFLINE"),
        ("활동 장소: 서울 본관 2층 강의실", "OFFLINE"),
        ("온·오프라인 병행", "HYBRID"),
        ("근무 형태: 재택근무 + 출근 필수", "HYBRID"),
        ("온라인으로 진행되는 면접", None),
        ("지원 방법: 온라인으로 진행", None),
        ("온라인 교육 신청", None),
        ("모든 지원은 온라인으로 진행되며 참가비는 없습니다.", None),
        ("본선 참가를 위한 온라인 교육을 진행합니다.", None),
        ("창업 기초를 다지는 사전 온라인 교육", None),
        ("격주 대면 / 비대면 병행", "HYBRID"),
        ("오프라인 활동 가능자 우대", None),
        ("오프라인 모임 없음", None),
        ("교육 장소: 서울", None),
        ("교육 장소: 온라인 강의실", "ONLINE"),
        ("교육 장소: 추후 협의", None),
        ("온라인 교육\n오프라인 활동", None),
        ("온라인 교육 콘텐츠 제작", None),
        ("활동 방식: 비대면 또는 대면", None),
    ):
        assert activity_fields({"description": text}).get("activity_mode") == expected, text
    fact = {"key": "location", "label": "근무지", "value": "재택근무"}
    assert activity_fields({"facts": [fact]}) == {"activity_mode": "ONLINE"}


def test_physical_sites_require_venue_context():
    from src.core.services.collection.activity_fields import activity_fields

    for text in (
        "교육 장소 서울 강남구 테헤란로 123",
        "활동 장소\n서울 본교 캠퍼스",
        "수업 주소: 서울 교육센터",
    ):
        assert activity_fields({"description": text}) == {
            "activity_mode": "OFFLINE",
            "activity_regions": ["SEOUL"],
        }
    for text in (
        "주최: 서울 대학교",
        "교육 장소: 서울",
        "면접 장소: 부산 캠퍼스",
        "교육 장소: 가상 캠퍼스",
    ):
        assert "activity_mode" not in activity_fields({"description": text})
