"""
텍스트 추출(src/core/services/refinement/text_extraction.py) 테스트 — 해피/엣지 케이스.
"""

from src.core.services.refinement.text_extraction import extract_raw_text


def test_extracts_free_text_fields_in_dataclass_order_for_bokjiro():
    raw_doc = {
        "source": "bokjiro",
        "service_id": "WLF001",
        "title": "아이돌봄서비스",
        "department": "성평등가족부",
        "summary": "한 줄 요약",
        "detail_url": "https://example.com/1",
        "first_registered": "20260101",
        "period_status": "ongoing",
        "period_start": "2026-01-01",
        "period_end": "2026-12-31",
        "period_basis": "end_date",
        "raw_period_text": "상시",
        "target_detail": "만 12세 이하 아동",
        "selection_criteria": None,  # None은 제외돼야 함
        "service_content": "",  # 빈 문자열도 제외돼야 함
        "support_cycle": "수시",
        "provision_method": None,
        "life_cycle": None,
        "target_characteristic": None,
        "interest_theme": None,
        "apply_methods": ["온라인 신청", "방문 신청"],
        "contact": "02-1234-5678",
        "forms": [{"name": "신청서", "url": "https://x"}],
    }

    text = extract_raw_text("bokjiro", raw_doc)
    lines = text.split("\n")

    # id/url/timestamp/기간 관련 필드는 빠지고, 자유 서술 필드만 dataclass 선언 순서대로 남는다
    assert "service_id:" not in text
    assert "detail_url:" not in text
    assert "first_registered:" not in text
    assert "period_status:" not in text
    assert "period_start:" not in text
    assert "period_end:" not in text
    assert "raw_period_text:" not in text
    assert lines[0] == "title: 아이돌봄서비스"
    assert "department: 성평등가족부" in lines
    assert "target_detail: 만 12세 이하 아동" in lines
    assert "support_cycle: 수시" in lines
    assert "contact: 02-1234-5678" in lines
    # 리스트 필드는 ", "로 이어붙는다
    assert "apply_methods: 온라인 신청, 방문 신청" in lines
    # None/빈 문자열 필드는 아예 줄 자체가 생기지 않는다
    assert not any(line.startswith("selection_criteria") for line in lines)
    assert not any(line.startswith("service_content") for line in lines)
    # list[dict]인 forms는 문자열/리스트 포맷터가 다루지 않는 타입이라도 예외 없이 str()로 처리된다
    assert any(line.startswith("forms:") for line in lines)


def test_dict_field_is_flattened_as_label_value_lines_allcon_extra_fields():
    raw_doc = {
        "source": "allcon",
        "contest_id": "1",
        "title": "제목",
        "category": "디자인",
        "status": "D-10",
        "view_count": "123",
        "detail_url": "https://x",
        "period_status": "ongoing",
        "period_start": None,
        "period_end": None,
        "period_basis": None,
        "raw_period_text": None,
        "host": "주최사",
        "organizer": None,
        "sponsor": None,
        "target": "대학생",
        "award": "대상 100만원",
        "extra_fields": {"참가비": "무료", "제출형식": "PDF"},
    }

    text = extract_raw_text("allcon", raw_doc)

    assert "extra_fields:\n참가비: 무료\n제출형식: PDF" in text


def test_html_tags_are_stripped_and_whitespace_collapsed():
    raw_doc = {
        "source": "campuspick",
        "contest_id": "1",
        "title": "제목",
        "organization": "기관",
        "detail_url": "https://x",
        "detail_text": "<p>본문 설명입니다.</p>\n\n\n   <b>중요</b>  공지",
        "homepage_url": None,
        "prize_top": None,
        "prize_total": None,
        "view_count": None,
        "created_at": None,
        "period_status": "ongoing",
        "period_start": None,
        "period_end": None,
        "period_basis": None,
        "raw_period_text": None,
    }

    text = extract_raw_text("campuspick", raw_doc)

    assert "<p>" not in text
    assert "<b>" not in text
    assert "detail_text: 본문 설명입니다. 중요 공지" in text


def test_empty_raw_doc_returns_empty_string():
    assert extract_raw_text("bokjiro", {}) == ""


def test_none_fields_are_skipped_but_real_free_text_field_remains():
    raw_doc = {
        "source": "data_go_kr",
        "title": None,
        "recruit_period": "1~2월",  # 자유서술이지만 이 소스엔 이 필드가 없음(무시되지 않고 포함됨)
        "host": None,
        "detail_url": "https://x",
        "period_status": "ongoing",
        "period_start": None,
        "period_end": None,
        "period_basis": None,
        "raw_period_text": "1~2월",
    }

    text = extract_raw_text("data_go_kr", raw_doc)

    # title/host는 None이라 빠지고, recruit_period는 dataclass에 실제로 있는 자유서술 필드라 남는다
    assert text == "recruit_period: 1~2월"


def test_unregistered_source_falls_back_to_raw_doc_key_order():
    """RAW_DTO_MAP에 없는 신규 source도 죽지 않고 raw_doc 키 순서로 동작한다."""
    raw_doc = {"custom_field": "값1", "detail_url": "https://x", "another": "값2"}

    text = extract_raw_text("totally_new_source", raw_doc)

    assert text == "custom_field: 값1\nanother: 값2"


def test_already_parsed_period_fields_are_excluded_even_with_real_values():
    """서브에이전트 검수에서 발견한 회귀 — period_start/period_end 자체가 제외 목록에 없어서
    이미 파싱된 기간값이 그대로 AI 입력 텍스트에 섞여 들어가던 버그의 재현 테스트."""
    raw_doc = {
        "source": "bokjiro",
        "service_id": "WLF001",
        "title": "제목",
        "department": None,
        "summary": None,
        "detail_url": None,
        "first_registered": None,
        "period_status": "ongoing",
        "period_start": "2026-01-01",
        "period_end": "2026-12-31",
        "period_basis": "end_date",
        "raw_period_text": "상시",
        "target_detail": None,
        "selection_criteria": None,
        "service_content": None,
        "support_cycle": None,
        "provision_method": None,
        "life_cycle": None,
        "target_characteristic": None,
        "interest_theme": None,
        "apply_methods": None,
        "contact": None,
        "forms": None,
    }

    text = extract_raw_text("bokjiro", raw_doc)

    assert text == "title: 제목"


def test_support_scale_count_is_kept_despite_count_suffix():
    """서브에이전트 검수에서 발견한 회귀 — `_count` 접미사를 통째로 제외하면
    youthcenter.support_scale_count 같은 실제 콘텐츠 필드까지 지워지던 버그의 재현 테스트.
    반대로 진짜 메타 카운터인 view_count는 여전히 제외돼야 한다."""
    raw_doc = {
        "source": "youthcenter",
        "policy_id": "1",
        "title": "정책명",
        "keyword": None,
        "category_large": None,
        "category_medium": None,
        "description": None,
        "support_content": None,
        "apply_method": None,
        "screening_method": None,
        "apply_url": None,
        "ref_url": None,
        "submit_documents": None,
        "supervising_org": None,
        "operating_org": None,
        "support_scale_count": "100명 내외",
        "target_min_age": None,
        "target_max_age": None,
        "additional_qualification": None,
        "view_count": "1234",
        "first_registered_at": None,
        "last_modified_at": None,
        "period_status": "ongoing",
        "period_start": None,
        "period_end": None,
        "period_basis": None,
        "raw_period_text": None,
    }

    text = extract_raw_text("youthcenter", raw_doc)

    assert "support_scale_count: 100명 내외" in text
    assert "view_count:" not in text


def test_list_with_falsy_items_are_dropped_but_others_kept():
    raw_doc = {
        "source": "linkareer",
        "activity_id": "1",
        "title": "제목",
        "organization": "기관",
        "detail_url": "https://x",
        "view_count": None,
        "period_status": "ongoing",
        "period_start": None,
        "period_end": None,
        "period_basis": None,
        "raw_period_text": None,
        "categories": ["IT", "", None, "디자인"],
        "targets": None,
        "benefits": [],  # 빈 리스트는 필드 자체가 빠짐
        "regions": None,
        "recruit_scale": None,
        "homepage_url": None,
        "manager_name": None,
        "manager_email": None,
        "manager_phone": None,
        "activity_start_at": None,
        "activity_end_at": None,
    }

    text = extract_raw_text("linkareer", raw_doc)

    assert "categories: IT, 디자인" in text
    assert "benefits:" not in text
