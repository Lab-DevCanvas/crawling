"""
src/core/services/collection/schema_mapping.py 최소 테스트 — 대외활동(공모전 제외) 3개 소스 +
job(사람인/잡코리아) 2개 소스 + 주택청약(청약홈/LH) 2개 소스의 정규화 매핑이 common_activities
고정 필드(title/source/source_native_id/category/detail_url/summary/period_*)를 빠짐없이 채우는지
확인한다. 공모전·정부정책 소스의 매핑은 이미 API 레이어 테스트(tests/api/test_activities.py)에서
간접 검증되므로 여기서는 다루지 않는다.
"""

from datetime import date, datetime, timedelta

import pytest

from src.collectors.constants import KST
from src.core.services.collection.schema_mapping import normalize_item

# 기간 판정은 "오늘"에 달렸으므로 **오늘을 기준으로** 날짜를 만든다. 고정 날짜를 쓰면 그 날이
# 지나는 순간 판정이 뒤집혀 테스트가 깨진다(실제로 마감일이 지나 깨졌다). 오늘의 기준은 KST다 —
# 수집기가 그 기준으로 판정하므로 테스트도 같은 기준을 써야 한다.
_TODAY = datetime.now(KST).date()
_YESTERDAY = _TODAY - timedelta(days=1)
_NEXT_MONTH = _TODAY + timedelta(days=30)


def _iso(day: date) -> str:
    return day.isoformat()


def test_linkareer_activity_maps_to_activity_category():
    raw = {
        "source": "linkareer_activity",
        "sub_category": "activity",
        "activity_id": "345069",
        "title": "서포터즈 모집",
        "organization": "LG전자",
        "detail_text": "서포터즈 활동 안내 본문입니다.",
        "detail_url": "https://linkareer.com/activity/345069",
        "period_status": "ongoing",
        "period_start": None,
        "period_end": "2026-09-14",
        "raw_period_text": None,
    }
    result = normalize_item("linkareer_activity", raw)
    assert result["category"] == "activity"
    assert result["source"] == "linkareer_activity"
    assert result["source_native_id"] == "345069"
    # 기관명이 아니라 본문이 요약 자리에 들어간다 — 아래 전용 테스트가 그 계약을 소유한다.
    assert result["summary"] == "서포터즈 활동 안내 본문입니다."


def test_campuspick_activity_maps_to_activity_category():
    raw = {
        "activity_id": "35726",
        "title": "청년정책연구단",
        "organization": "송파구청",
        "detail_url": "https://www.campuspick.com/activity/view?id=35726",
        "detail_text": "설명 전문",
        "period_status": "ongoing",
        "period_start": "2026-08-19",
        "period_end": "2026-08-31",
        "raw_period_text": None,
    }
    result = normalize_item("campuspick_activity", raw)
    assert result["category"] == "activity"
    assert result["source_native_id"] == "35726"
    assert result["summary"] == "설명 전문"


def test_allforyoung_maps_to_activity_category():
    raw = {
        "post_id": "86641",
        "title": "동아리 모집",
        "organization": "리셋드로잉",
        "detail_url": "https://www.allforyoung.com/posts/86641",
        "description": "설명",
        "period_status": "ongoing",
        "period_start": "2026-08-24",
        "period_end": "2026-11-24",
        "raw_period_text": None,
    }
    result = normalize_item("allforyoung", raw)
    assert result["category"] == "activity"
    assert result["source_native_id"] == "86641"
    assert result["summary"] == "설명"


def test_saramin_maps_to_job_category_and_judges_period_from_dates(monkeypatch):
    from datetime import date

    monkeypatch.setattr(
        "src.core.services.collection.schema_mapping.today_kst", lambda: date(2026, 9, 15)
    )
    raw = {
        "source": "saramin",
        "source_job_id": "12345",
        "company": "테스트기업",
        "title": "백엔드 개발자 채용",
        "start_date": _iso(_YESTERDAY),
        "deadline": _iso(_NEXT_MONTH),
        "detail_url": "https://saramin.co.kr/12345",
        "detail_text": "서버 운영과 장애 대응을 맡습니다.",
    }
    result = normalize_item("saramin", raw)
    assert result["category"] == "job"
    assert result["source_native_id"] == "12345"
    # 요약은 본문에서 온다 — 회사 이름으로 메우지 않는다. 왜 그런지와 본문이 없는 경우는
    # tests/unit/test_saramin_body.py가 소유한다.
    assert result["summary"] == "서버 운영과 장애 대응을 맡습니다."
    assert result["period_status"] == "ongoing"
    assert result["period_end"] == _iso(_NEXT_MONTH)


def test_jobkorea_maps_to_job_category():
    raw = {
        "source": "jobkorea",
        "source_job_id": "67890",
        "company": "테스트기업2",
        "title": "프론트엔드 개발자 채용",
        "start_date": None,
        "deadline": None,
        "detail_url": "https://jobkorea.co.kr/67890",
    }
    result = normalize_item("jobkorea", raw)
    assert result["category"] == "job"
    assert result["source_native_id"] == "67890"
    # deadline이 없으면 judge_period()가 unknown으로 판정(파싱 실패/필드 없음 케이스 — period.py 참고)
    assert result["period_status"] == "unknown"


def test_saramin_upcoming_when_only_future_start_date():
    raw = {
        "source": "saramin",
        "source_job_id": "11111",
        "company": "테스트기업3",
        "title": "채용예정",
        "start_date": "2099-01-01",
        "deadline": None,
        "detail_url": "https://saramin.co.kr/11111",
    }
    result = normalize_item("saramin", raw)
    assert result["period_status"] == "upcoming"


def test_saramin_jobkorea_common_fields_match_other_sources():
    """common_activities에 저장되는 필드 집합이 다른 소스와 같은지 확인한다 — judge_period()가
    반환하는 period_basis는 다른 정규화 함수들처럼 제외돼야 한다
    (src/core/services/collection/schema_mapping.py 참고)."""
    raw = {"source_job_id": "1", "title": "t", "company": "c", "start_date": None, "deadline": None}
    assert "period_basis" not in normalize_item("saramin", raw)
    assert "period_basis" not in normalize_item("jobkorea", raw)


def test_normalize_item_fills_opportunity_id_from_source_and_native_id():
    """normalize_item()이 모든 소스에 공통으로 opportunity_id(f"{source}:{source_native_id}")를
    채우는지 확인한다 — 소스별 정규화 함수 각각이 아니라 normalize_item() 한 곳에서만 처리하므로
    아무 소스로나 대표 검증한다(logs/opportunity-collector.md 참고,
    logs/opportunity-collector.md 참고)."""
    raw = {
        "source_job_id": "42",
        "title": "t",
        "company": "c",
        "start_date": None,
        "deadline": None,
    }
    result = normalize_item("saramin", raw)
    assert result["opportunity_id"] == "saramin:42"


def test_bokjiro_and_youthcenter_default_to_youth_policy_not_government_policy():
    """카테고리 회귀 테스트 — "government-policy"는 CATEGORY_CHOICES에 없는 값이라
    더 이상 쓰면 안 된다. 수집 시점 기본값은 "youth-policy"이고, 실제 세부 카테고리는
    src/core/services/refinement/categorization.py의 AI 재분류 배치가 나중에 정확히 채운다."""
    bokjiro_raw = {
        "service_id": "1",
        "title": "t",
        "target_detail": None,
        "selection_criteria": None,
    }
    youthcenter_raw = {"policy_id": "1", "title": "t", "description": None, "support_content": None}

    assert normalize_item("bokjiro", bokjiro_raw)["category"] == "youth-policy"
    assert normalize_item("youthcenter", youthcenter_raw)["category"] == "youth-policy"


def test_applyhome_maps_to_housing_category():
    raw = {
        "source": "applyhome",
        "pblanc_no": "2026000498",
        "title": "천안 아이파크 시티 2단지(2회차)",
        "region": "충남",
        "house_kind": "민영",
        "supply_type": "분양주택",
        "constructor": "아이파크현대산업개발 주식회사",
        "detail_url": None,
        "period_status": "ongoing",
        "period_start": _iso(_TODAY),
        "period_end": _iso(_NEXT_MONTH),
        "raw_period_text": f"{_iso(_TODAY)} ~ {_iso(_NEXT_MONTH)}",
    }
    result = normalize_item("applyhome", raw)
    assert result["category"] == "housing"
    assert result["source_native_id"] == "2026000498"
    assert result["opportunity_id"] == "applyhome:2026000498"
    assert result["detail_url"].endswith("houseManageNo=2026000498&pblancNo=2026000498")
    assert result["summary"] == "충남 분양주택 아이파크현대산업개발 주식회사"
    assert "period_basis" not in result


def test_lh_apply_maps_to_housing_category_and_keeps_the_original_type_wording():
    """유형은 원문(국민임대 등)을 그대로 요약에 싣는다 — 분양/임대 어휘로 번역하지 않는다."""
    raw = {
        "source": "lh_apply",
        "pan_id": "2015122300020581",
        "title": "삼척도계·정선신동 국민임대주택 예비입주자 입주자격완화 공고",
        "region": "강원특별자치도",
        "notice_type": "국민임대",
        "detail_url": "https://apply.lh.or.kr/lhapply/apply/wt/wrtanc/selectWrtancInfo.do?mi=1026",
        "period_status": "ongoing",
        "period_start": _iso(_YESTERDAY),
        "period_end": _iso(_NEXT_MONTH),
        "raw_period_text": None,
    }
    result = normalize_item("lh_apply", raw)
    assert result["category"] == "housing"
    assert result["source_native_id"] == "2015122300020581"
    assert result["opportunity_id"] == "lh_apply:2015122300020581"
    assert result["summary"] == "강원특별자치도 국민임대"
    assert "period_basis" not in result


def test_housing_sources_fill_the_same_common_fields_as_other_sources():
    applyhome = normalize_item("applyhome", {"pblanc_no": "1", "title": "t"})
    lh_apply = normalize_item("lh_apply", {"pan_id": "1", "title": "t"})
    assert applyhome is not None and lh_apply is not None
    assert set(applyhome) == set(lh_apply)
    assert applyhome["period_status"] == "unknown"


def test_youthcenter_detail_url_points_at_the_policy_not_the_application_site():
    """원문 자리에는 그 정책을 여는 주소가, 신청 자리에는 신청 사이트가 들어간다.

    2026-12-12 전까지는 `apply_url`을 원문 자리에 넣고 있었다. 그 값은 보통 다른 기관의
    홈페이지라서 1,286건 중 380건이 도메인 루트를 가리켰고 63건은 비어 있었다 — 누르면
    정책이 아니라 그 기관 첫 화면이 열렸다. 두 주소는 뜻이 다르므로 자리도 다르다.
    """
    raw = {
        "policy_id": "20260824005400113351",
        "title": "희망사다리 장학사업",
        "description": "설명",
        "apply_url": "https://www.kosaf.go.kr",
    }

    mapped = normalize_item("youthcenter", raw)

    assert mapped["detail_url"] == (
        "https://www.youthcenter.go.kr/youthPolicy/ythPlcyTotalSearch"
        "/ythPlcyDetail/20260824005400113351"
    )
    assert mapped["application_url"] == "https://www.kosaf.go.kr"


def test_youthcenter_falls_back_to_the_reference_link_for_the_application_site():
    """신청 주소가 없으면 참고 링크를 신청 자리에 둔다 — 원문 자리는 그대로 정책이다."""
    raw = {"policy_id": "7", "title": "t", "apply_url": None, "ref_url": "https://example.test/a"}

    mapped = normalize_item("youthcenter", raw)

    assert mapped["application_url"] == "https://example.test/a"
    assert mapped["detail_url"].endswith("/ythPlcyDetail/7")


def test_youthcenter_without_a_policy_number_has_no_detail_url():
    """정책번호가 없으면 만들 주소가 없다 — 없는 주소를 꾸며 내지 않는다."""
    assert normalize_item("youthcenter", {"policy_id": None, "title": "t"})["detail_url"] is None


@pytest.mark.parametrize(
    ("source", "native_id_key", "old_fallback"),
    (
        ("linkareer", "activity_id", {"organization": "㈜어떤회사"}),
        ("linkareer_activity", "activity_id", {"organization": "㈜어떤회사"}),
        ("allcon", "contest_id", {"award": "대상 500만원"}),
    ),
)
def test_summary_holds_the_body_not_the_organization_name(source, native_id_key, old_fallback):
    """요약 자리에는 본문이 들어간다 — 2026-12-12까지 이 셋은 기관명·시상 내역을 넣고 있었다.

    그 탓에 운영 데이터 13,961건 중 9,046건(64.8%)의 "내용 요약"이 회사 이름이었고, 전체의
    49%가 10자 이하였다. 세 소스 모두 상세 응답을 **이미 받고 있었다** — 본문을 꺼내 쓰지
    않았을 뿐이다.
    """
    raw = {native_id_key: "1", "title": "제목", "detail_text": "본문 설명입니다.", **old_fallback}

    assert normalize_item(source, raw)["summary"] == "본문 설명입니다."


@pytest.mark.parametrize(
    ("source", "native_id_key", "old_fallback"),
    (
        ("linkareer", "activity_id", {"organization": "㈜어떤회사"}),
        ("linkareer_activity", "activity_id", {"organization": "㈜어떤회사"}),
        ("allcon", "contest_id", {"award": "대상 500만원"}),
    ),
)
def test_summary_is_empty_when_there_is_no_body(source, native_id_key, old_fallback):
    """본문이 없으면 비운다. 기관명으로 메우면 읽는 쪽이 요약이 없다는 것을 알 수 없다."""
    raw = {native_id_key: "1", "title": "제목", **old_fallback}

    assert normalize_item(source, raw)["summary"] is None
