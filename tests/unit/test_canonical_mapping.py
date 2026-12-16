"""
canonical 변환과 출처별 커버리지 표가 **서로를 검증하게** 묶는 테스트.

## 왜 이 파일이 있는가

출처마다 채울 수 있는 필드가 다르다. 그 차이를 코드 밖(문서·머릿속)에 두면 세 가지가 조용히
일어난다 — 변환이 선언보다 적게 채우거나, 선언에 없는 필드를 채우거나, 한 출처를 고치다 다른
출처의 결과가 함께 바뀐다. 셋 다 테스트가 없으면 접속 문자열을 넣고 데이터를 본 날에야 드러난다.

## 원본 fixture를 "그 사이트가 줄 수 있는 최대"로 두는 이유

변환이 무엇을 채울 수 있는지는 원본에 무엇이 들어 있는지에 달렸다. fixture가 필드를 몇 개
빠뜨리면 변환은 "그 값을 못 채운다"고 보고하고, 그러면 표가 실제보다 얇아진다. 그래서 fixture는
그 소스의 raw 구조에 있는 **모든 필드**를 담아야 하고, 담지 않으면 아래 테스트가 실패한다.

사이트가 구조적으로 주지 않는 필드(달력 응답에 고용형태가 없는 소스 등)는 raw 구조의 설명이
그렇게 밝히고 있으므로, fixture에도 그 사실대로 빈 값을 담는다 — 그 빈 값이 그 출처의 행을
얇게 만드는 것이 정확한 표현이다.
"""

from dataclasses import fields as dataclass_fields
from datetime import date, datetime

import pytest

from src.collectors.constants import KST
from src.core.services.collection import canonical_coverage as coverage
from src.core.services.collection.canonical_mapping import (
    CANONICAL_MAPPERS,
    MappingContext,
    to_opportunity,
)
from src.core.services.collection.schema_mapping import SOURCE_NORMALIZERS, normalize_item
from src.core.types.opportunity.enums import LEGACY_CATEGORY_TO_TYPE, OpportunityType
from src.core.types.persistence.raw import RAW_DTO_MAP

# 변환은 "지금"을 스스로 구하지 않으므로 기준 시각을 고정할 수 있다 — 같은 원본이 언제 돌려도
# 같은 결과를 내는 것이 이 표를 검증하는 전제다.
CONTEXT = MappingContext(
    seen_at=datetime(2026, 10, 10, 9, 0, tzinfo=KST),
    today=date(2026, 10, 10),
)

#: 소스 → 그 사이트가 한 항목에 실어 줄 수 있는 최대치의 원본. 키 집합은 raw 구조와 같다.
MAXIMAL_RAW_ITEMS: dict[str, dict] = {
    "bokjiro": {
        "source": "bokjiro",
        "service_id": "WLF00000123",
        "title": "청년 월세 특별지원",
        "department": "국토교통부",
        "summary": "청년 1인 가구의 월세를 한시적으로 지원합니다.",
        "detail_url": "https://www.bokjiro.go.kr/ssis-tbu/WLF00000123.do",
        "first_registered": "20260301",
        "period_status": "ongoing",
        "period_start": "20261001",
        "period_end": "20261130",
        "period_basis": "end_date",
        "raw_period_text": "2026.10.01 ~ 2026.11.30",
        "target_detail": "만 19세 이상 34세 이하 무주택 청년",
        "selection_criteria": "기준중위소득 60% 이하 가구",
        "service_content": "월 최대 20만원을 12개월간 지원한다.",
        "support_cycle": "월 1회",
        "provision_method": "현금지급",
        "life_cycle": "청년,중장년",
        "target_characteristic": "저소득,무주택",
        "interest_theme": "주거,생활지원",
        "apply_methods": ["복지로 온라인 신청", "주민센터 방문 신청"],
        "contact": "129",
        "forms": [{"name": "월세지원 신청서", "url": "https://www.bokjiro.go.kr/form/1.hwp"}],
    },
    "youthcenter": {
        "source": "youthcenter",
        "policy_id": "R2026000001",
        "title": "청년 취업 지원 프로그램",
        "keyword": "취업,일자리",
        "category_large": "일자리",
        "category_medium": "취업지원",
        "description": "미취업 청년의 취업을 지원하는 프로그램입니다.",
        "support_content": "직무교육과 취업 연계를 제공한다.",
        "apply_method": "온통청년 누리집에서 신청",
        "screening_method": "서류 심사 후 면접",
        "apply_url": "https://www.youthcenter.go.kr/apply/R2026000001",
        "ref_url": "https://www.youthcenter.go.kr/notice/R2026000001",
        "ref_url_2": "https://www.youthcenter.go.kr/guide/R2026000001",
        "etc_notes": "예산 소진 시 조기 마감",
        "registrant_top_org_code": "6110000",
        "registrant_top_org": "서울특별시",
        "registrant_org": "서울특별시",
        "excluded_target": "재학생",
        "region_codes": "11110,11140",
        "school_codes": "0049007",
        "job_codes": "0013003",
        "major_codes": "0011009",
        "special_codes": "0014010",
        "marriage_code": "0055003",
        "income_code": "0043002",
        "income_min": "0",
        "income_max": "5000",
        "income_text": None,
        "provision_code": "0042002",
        "apply_period_code": "0057001",
        "apply_period_text": "20261001 ~ 20261231",
        "business_period_code": "0056001",
        "business_period_start": "20261101",
        "business_period_end": "20270131",
        "business_period_text": None,
        "submit_documents": "주민등록초본, 졸업증명서",
        "supervising_org": "고용노동부",
        "operating_org": "한국고용정보원",
        "support_scale_count": "500명",
        "target_min_age": "19",
        "target_max_age": "34",
        "additional_qualification": "최근 1년간 유사 사업에 참여하지 않은 자",
        "view_count": "1,204",
        "first_registered_at": "2026-03-01",
        "last_modified_at": "2026-09-01",
        "period_status": "ongoing",
        "period_start": "20261001",
        "period_end": "20261231",
        "period_basis": "end_date",
        "raw_period_text": "2026-10-01 ~ 2026-12-31",
    },
    "linkareer": {
        "source": "linkareer",
        "detail_text": "본선 장소: 서울 대회장",
        "activity_id": "345069",
        "title": "제10회 데이터 활용 아이디어 공모전",
        "organization": "한국데이터산업진흥원",
        "detail_url": "https://linkareer.com/activity/345069",
        "view_count": 8421,
        "period_status": "ongoing",
        "period_start": "2026-10-01",
        "period_end": "2026-11-15",
        "period_basis": "end_date",
        "raw_period_text": "2026.10.01 ~ 2026.11.15",
        "categories": ["아이디어", "데이터"],
        "targets": ["대학생", "대학원생"],
        "benefits": ["대상 500만원", "입사지원 가산점"],
        "regions": ["서울특별시", "경기도"],
        "recruit_scale": "30팀",
        "homepage_url": "https://www.kdata.or.kr/contest",
        "manager_name": "김담당",
        "manager_email": "contest@kdata.or.kr",
        "manager_phone": "02-1234-5678",
        "activity_start_at": "2026-11-20",
        "activity_end_at": "2026-12-10",
    },
    "allcon": {
        "source": "allcon",
        "detail_text": "본선 장소: 서울 대회장",
        "contest_id": "88123",
        "title": "환경보호 포스터 공모전",
        "category": "디자인,포스터",
        "status": "D-30",
        "view_count": "3,102",
        "detail_url": "https://www.all-con.co.kr/view/88123",
        "period_status": "ongoing",
        "period_start": "26.10.01",
        "period_end": "26.11.10",
        "period_basis": "end_date",
        "raw_period_text": "26.10.01 ~ 26.11.10",
        "host": "환경부",
        "organizer": "한국환경공단",
        "sponsor": "그린재단",
        "target": "전국 대학생 및 일반인",
        "award": "대상 300만원, 금상 100만원",
        "extra_fields": {"심사발표": "2026.11.20"},
    },
    "campuspick": {
        "source": "campuspick",
        "contest_id": "35726",
        "title": "대학생 광고 공모전",
        "organization": "캠퍼스광고협회",
        "detail_url": "https://www.campuspick.com/contest/view?id=35726",
        "detail_text": "광고 기획안을 제출하는 공모전입니다. 팀 단위로 참가할 수 있습니다.",
        "homepage_url": "https://www.adassoc.or.kr",
        "prize_top": 3000000,
        "prize_total": "10,000,000",
        "view_count": "2,044",
        "created_at": "2026-09-20",
        "period_status": "ongoing",
        "period_start": "2026-10-05",
        "period_end": "2026-11-05",
        "period_basis": "end_date",
        "raw_period_text": "2026.10.05 ~ 2026.11.05",
    },
    "data_go_kr": {
        "source": "data_go_kr",
        "title": "공공데이터 활용 창업경진대회",
        "recruit_period": "2026-10-01 ~ 2026-11-30",
        "host": "행정안전부",
        "detail_url": "https://contest.data.go.kr/2026",
        "period_status": "ongoing",
        "period_start": "2026-10-01",
        "period_end": "2026-11-30",
        "period_basis": "end_date",
        "raw_period_text": "2026-10-01 ~ 2026-11-30",
    },
    "linkareer_activity": {
        "detail_text": "지원조건과 상세 본문",
        "source": "linkareer_activity",
        "sub_category": "activity",
        "activity_id": "350011",
        "title": "대학생 기자단 모집",
        "organization": "한국관광공사",
        "detail_url": "https://linkareer.com/activity/350011",
        "view_count": 5120,
        "period_status": "ongoing",
        "period_start": "2026-10-02",
        "period_end": "2026-10-31",
        "period_basis": "end_date",
        "raw_period_text": "2026.10.02 ~ 2026.10.31",
        "categories": ["기자단", "미디어"],
        "targets": ["대학생"],
        "regions": ["전국"],
        "benefits": ["활동비 월 20만원", "수료증"],
        "homepage_url": "https://knto.or.kr/reporters",
        "manager_name": "박담당",
        "manager_email": "press@knto.or.kr",
        "manager_phone": "033-738-3000",
    },
    "campuspick_activity": {
        "source": "campuspick_activity",
        "activity_id": "35999",
        "title": "청년정책 연구단 모집",
        "organization": "송파구청",
        "detail_url": "https://www.campuspick.com/activity/view?id=35999",
        "detail_text": "지역 청년정책을 연구하고 제안하는 활동입니다.",
        "homepage_url": "https://www.songpa.go.kr/youth",
        "view_count": 880,
        "created_at": "2026-09-25",
        "period_status": "ongoing",
        "period_start": "2026-10-01",
        "period_end": "2026-10-20",
        "period_basis": "end_date",
        "raw_period_text": "2026.10.01 ~ 2026.10.20",
    },
    "allforyoung": {
        "source": "allforyoung",
        "post_id": "86641",
        "title": "청년 창업 서포터즈 모집",
        "organization": "청년창업재단",
        "detail_url": "https://www.allforyoung.com/posts/86641",
        "apply_url": "https://forms.gle/abcdef",
        "description": "창업에 관심 있는 청년을 위한 서포터즈를 모집합니다.",
        "tags": ["창업", "서포터즈"],
        "raw_dday": "D-7",
        "period_status": "ongoing",
        "period_start": "2026-10-01",
        "period_end": "2026-10-17",
        "period_basis": "end_date",
        "raw_period_text": "2026.10.01 ~ 2026.10.17",
    },
    "applyhome": {
        "source": "applyhome",
        "pblanc_no": "2026000498",
        "region": "충청남도",
        "house_kind": "민영",
        "supply_type": "분양주택",
        "title": "천안 아이파크 시티 2단지",
        "constructor": "현대산업개발 주식회사",
        "contact": "1600-0000",
        "notice_date": "2026-09-28",
        "application_period": "2026-10-06 ~ 2026-10-08",
        "winner_announce_date": "2026-10-15",
        "detail_url": "https://www.applyhome.co.kr/ai/aia/selectAPTLttotPblancDetail.do"
        "?houseManageNo=2026000498&pblancNo=2026000498",
        "period_status": "ongoing",
        "period_start": "2026-10-06",
        "period_end": "2026-10-08",
        "period_basis": "end_date",
        "raw_period_text": "2026-10-06 ~ 2026-10-08",
    },
    "lh_apply": {
        "source": "lh_apply",
        "pan_id": "2026100100001",
        "menu_id": "1026",
        "notice_board": "임대주택 공고",
        "notice_type": "국민임대",
        "title": "성남 판교 국민임대주택 예비입주자 모집공고",
        "region": "경기도",
        "posted_date": "2026-10-01",
        "deadline": "2026-10-31",
        "status": "공고중",
        "view_count": "12,044",
        "detail_url": "https://apply.lh.or.kr/lhapply/apply/wt/wrtanc/selectWrtancInfo.do?panId=1",
        "house_types": [
            {
                "house_type": "26A",
                "exclusive_area": "26.37",
                "household_count": "120",
                "supply_count": "60",
                "deposit": "12,000,000",
                "monthly_rent": "150,000",
                "internet_apply": "가능",
            }
        ],
        "attachments": [
            {"file_name": "모집공고문.pdf", "url": "https://apply.lh.or.kr/file/1.pdf"}
        ],
        "period_status": "ongoing",
        "period_start": "2026-10-01",
        "period_end": "2026-10-31",
        "period_basis": "end_date",
        "raw_period_text": "2026-10-01 ~ 2026-10-31",
    },
    "saramin": {
        "source": "saramin",
        "source_job_id": "49123456",
        "company": "테스트소프트",
        "title": "2026 신입 백엔드 개발자 채용",
        "start_date": "2026-10-01",
        "deadline": "2026-10-31",
        "detail_url": "https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx=49123456",
        "location": "서울특별시",
        "experience": "신입",
        # 상세 페이지에서 받는 기업 자체 주소. 달력에는 없다.
        "homepage_url": "https://testsoft.example.com",
        "application_url": "https://testsoft.example.com/jobs/123",
        # 달력 API가 고용형태와 직무 분류를 내려주지 않는다 — 이 소스는 항상 비어 있다.
        "employment_type": None,
        "job_category": [],
    },
    "jobkorea": {
        "positions": [],
        "position_count": None,
        "detail_text": "지원조건과 상세 본문",
        "source": "jobkorea",
        "application_url": "https://example.com/jobs/apply",
        "source_job_id": "45678901",
        "company": "테스트테크",
        "title": "2026 하반기 경력 프론트엔드 개발자 채용",
        "start_date": "2026-10-01",
        "deadline": "2026-10-25",
        "detail_url": "https://www.jobkorea.co.kr/Recruit/GI_Read/45678901",
        "location": "경기도",
        "experience": "경력 3년 이상",
        "employment_type": "정규직",
        "job_category": ["프론트엔드 개발자", "웹 개발자"],
    },
}


def _converted() -> dict[str, object]:
    """등록된 모든 소스를 한 번에 변환한다 — 출처 하나씩 따로 보지 않는 이유는, 한 출처를
    고쳤을 때 다른 출처가 함께 바뀌는 일을 같은 비교에서 잡기 위해서다."""
    results = {}
    for source in CANONICAL_MAPPERS:
        opportunity = to_opportunity(source, MAXIMAL_RAW_ITEMS[source], context=CONTEXT)
        assert opportunity is not None, f"{source}: 최대치 원본인데 변환이 None을 냈다"
        results[source] = opportunity
    return results


# ---------------------------------------------------------------------------
# fixture 자체의 정합 — 표를 검증하는 입력이 먼저 믿을 만해야 한다
# ---------------------------------------------------------------------------


def test_every_registered_source_has_a_canonical_mapper():
    """기존 경로에 등록된 소스가 새 경로에서 빠지면 그 소스만 조용히 구조화되지 않는다."""
    assert set(CANONICAL_MAPPERS) == set(SOURCE_NORMALIZERS)
    assert set(CANONICAL_MAPPERS) == set(RAW_DTO_MAP)


@pytest.mark.parametrize("source", sorted(MAXIMAL_RAW_ITEMS))
def test_maximal_raw_item_covers_every_field_of_the_raw_structure(source):
    """fixture가 원본 필드를 빠뜨리면 그 출처의 커버리지가 실제보다 얇게 측정된다 —
    표가 아니라 fixture 때문에 얇아지는 것을 막는다."""
    declared = {f.name for f in dataclass_fields(RAW_DTO_MAP[source])}
    assert set(MAXIMAL_RAW_ITEMS[source]) == declared


def test_fixture_sources_match_the_registry():
    assert set(MAXIMAL_RAW_ITEMS) == set(CANONICAL_MAPPERS)


# ---------------------------------------------------------------------------
# 표 ↔ 변환 결과 (양방향)
# ---------------------------------------------------------------------------


def test_coverage_table_matches_the_conversion_in_both_directions():
    """출처별 행과 실제 변환 결과가 **집합으로 같은지** 본다.

    선언에 없는 필드를 채우면 그 출처의 행에 남는 차이로 드러나고, 선언이 주장하는 필드를 채우지
    못하면 반대 방향의 차이로 드러난다. 모든 출처를 한 비교에 넣는 이유: 한 출처의 변환을 고치다
    공유 헬퍼를 건드려 다른 출처의 결과가 바뀌면, **고치지 않은 출처의 행**이 어긋나 실패한다.
    """
    mismatches = {}
    for source, opportunity in _converted().items():
        actual = coverage.filled_field_paths(opportunity)
        declared = coverage.COVERAGE[source]
        if actual != declared:
            mismatches[source] = {
                "선언에 없는데 채웠다": sorted(actual - declared),
                "선언했는데 못 채웠다": sorted(declared - actual),
            }
    assert mismatches == {}, (
        "커버리지 표와 변환 결과가 어긋났다 — 변환을 고쳤으면 "
        f"src/core/services/collection/canonical_coverage.py의 COVERAGE도 같은 작업에서 고칠 것: {mismatches}"
    )


def test_coverage_table_declares_every_registered_source():
    assert set(coverage.COVERAGE) == set(CANONICAL_MAPPERS)
    assert set(coverage.COVERAGE_NOTES) == set(CANONICAL_MAPPERS)


def test_every_source_note_says_something():
    for source, note in coverage.COVERAGE_NOTES.items():
        assert len(note) >= 15, f"{source}: 행을 읽는 사람이 알아야 할 것을 적을 것"


def test_coverage_rows_only_use_real_canonical_paths():
    """구조에서 사라진 경로가 행에 남아 있으면 그것도 드리프트다."""
    known = coverage.canonical_field_paths()
    for source, paths in coverage.COVERAGE.items():
        unknown = paths - known
        assert unknown == frozenset(), f"{source}: canonical 구조에 없는 경로 {sorted(unknown)}"


# ---------------------------------------------------------------------------
# 사유 표 — 비어 있는 것이 "빠뜨린 것"으로 남지 않게 한다
# ---------------------------------------------------------------------------


def test_every_canonical_path_is_either_filled_by_someone_or_blocked_with_a_reason():
    """구조에 필드를 더하고 아무 데도 적지 않으면 여기서 실패한다 — 그 필드는 "누가 채우거나,
    왜 못 채우는지" 중 하나를 반드시 가져야 한다."""
    unaccounted = sorted(
        path
        for path in coverage.canonical_field_paths()
        if path not in coverage.fillable_paths() and coverage.blocker_of(path) is None
    )
    assert unaccounted == [], (
        f"채우는 출처도 없고 사유도 없는 경로: {unaccounted} — 변환에서 채우거나 "
        "canonical_coverage.py의 BLOCKED에 사유를 적을 것"
    )


def test_blocked_paths_are_not_claimed_by_any_source():
    """ "못 채운다"고 적힌 자리를 실제로는 채우고 있으면, 사유 쪽이 낡은 것이다."""
    conflicts = {
        source: sorted(path for path in paths if coverage.blocker_of(path) is not None)
        for source, paths in coverage.COVERAGE.items()
    }
    assert {s: p for s, p in conflicts.items() if p} == {}


def test_blocked_entries_point_at_real_paths_and_state_a_reason():
    known = coverage.canonical_field_paths()
    for path, (blocker, reason) in coverage.BLOCKED.items():
        assert any(
            known_path == path or known_path.startswith(f"{path}.") for known_path in known
        ), f"{path}: canonical 구조에 없는 경로다"
        assert blocker in coverage.Blocker
        assert len(reason) >= 20, (
            f"{path}: 왜 못 채우는지를 적을 것 — 분류만으로는 다음 사람이 모른다"
        )


def test_blocked_entries_do_not_overlap_each_other():
    """상위 경로가 이미 덮는 자리를 또 적으면 어느 사유가 적용되는지가 둘이 된다."""
    redundant = [
        path
        for path in coverage.BLOCKED
        if any(path.startswith(f"{other}.") for other in coverage.BLOCKED if other != path)
    ]
    assert redundant == []


@pytest.mark.parametrize("source", sorted(MAXIMAL_RAW_ITEMS))
def test_paths_this_source_cannot_fill_are_explained(source):
    """한 출처가 비워 두는 자리는 둘 중 하나로 설명돼야 한다 — 사이트가 그 값을 싣지 않거나,
    아무도 채울 수 없는 사유가 적혀 있거나."""
    for path in coverage.canonical_field_paths() - coverage.COVERAGE[source]:
        explained = path in coverage.missing_at_origin(source) or (
            coverage.blocker_of(path) is not None
        )
        assert explained, f"{source}: {path}가 왜 비는지 어디에도 적혀 있지 않다"


# ---------------------------------------------------------------------------
# 출처 사이의 격리 — 한 출처를 고쳐도 다른 출처의 결과가 바뀌지 않는다
# ---------------------------------------------------------------------------


def test_one_source_cannot_leak_into_another_through_shared_objects():
    """출처들이 같은 가변 객체를 나눠 쓰면, 한 출처의 결과를 손대는 것이 다른 출처의 결과를
    바꾼다. 그런 공유가 있으면 "한 출처만 고쳤다"는 말이 성립하지 않는다."""
    converted = _converted()
    seen: dict[int, str] = {}
    for source, opportunity in converted.items():
        for container in (
            opportunity.organizations,
            opportunity.categories,
            opportunity.raw_categories,
            opportunity.target_groups,
            opportunity.regions,
            opportunity.sources,
            opportunity.evidence,
            opportunity.eligibility.additional_conditions,
            opportunity.benefits.benefit_types,
            opportunity.application.documents,
            opportunity.quality.quality_issues,
        ):
            owner = seen.setdefault(id(container), source)
            assert owner == source, f"{source}와 {owner}가 같은 가변 객체를 공유한다"


def test_converting_one_source_does_not_change_what_another_produces():
    """변환이 모듈 전역 상태를 들고 있으면 호출 순서가 결과를 바꾼다 — 그러면 한 출처를 고친
    영향이 다른 출처의 출력에 번진다."""
    forward = {source: coverage.filled_field_paths(o) for source, o in _converted().items()}
    backward = {}
    for source in reversed(list(CANONICAL_MAPPERS)):
        opportunity = to_opportunity(source, MAXIMAL_RAW_ITEMS[source], context=CONTEXT)
        backward[source] = coverage.filled_field_paths(opportunity)
    assert forward == backward


def test_repeated_conversion_of_the_same_item_is_identical():
    """같은 원본을 두 번 변환하면 같은 결과가 나와야 한다 — 변환이 "지금"을 스스로 구하면
    이 성질이 깨지고, 재수집마다 의미 없는 변경이 생긴다."""
    for source, item in MAXIMAL_RAW_ITEMS.items():
        first = to_opportunity(source, item, context=CONTEXT)
        second = to_opportunity(source, item, context=CONTEXT)
        assert first == second, source


# ---------------------------------------------------------------------------
# 변환 자체의 성질
# ---------------------------------------------------------------------------


def test_unregistered_source_and_untitled_item_are_skipped():
    assert to_opportunity("unknown_site", {"title": "t"}, context=CONTEXT) is None
    assert to_opportunity("linkareer", {"title": "   "}, context=CONTEXT) is None
    assert to_opportunity("linkareer", {}, context=CONTEXT) is None


def test_rule_conversion_only_reaches_the_eight_legacy_types():
    """재분류 수단이 없는 동안 새 유형 7종은 비어 있어야 한다 — 규칙만으로 그 유형을 붙이면
    근거 없는 분류가 데이터에 남는다."""
    produced = {opportunity.type for opportunity in _converted().values()}
    reachable = set(LEGACY_CATEGORY_TO_TYPE.values())
    assert produced <= reachable
    new_types = set(OpportunityType) - reachable
    assert produced & new_types == set()
    assert {t.value for t in new_types} == {
        "EDUCATION",
        "FINANCIAL_SUPPORT",
        "WELFARE",
        "VOLUNTEERING",
        "EVENT",
        "COMMUNITY",
        "OTHER",
    }


def test_identity_fields_agree_with_the_existing_common_path():
    """두 경로가 같은 항목을 가리키는지 고정한다 — 식별자가 갈라지면 같은 공고가 두 벌로 쌓인다."""
    for source, item in MAXIMAL_RAW_ITEMS.items():
        legacy = normalize_item(source, item)
        canonical = to_opportunity(source, item, context=CONTEXT)
        assert legacy is not None and canonical is not None
        assert canonical.opportunity_id == legacy["opportunity_id"], source
        assert canonical.sources[0].source_native_id == legacy["source_native_id"], source
        assert canonical.type is LEGACY_CATEGORY_TO_TYPE[legacy["category"]], source


def test_unknown_values_are_left_empty_instead_of_being_widened():
    """모르는 지역을 전국으로, 모르는 나이 제한을 "제한 없음"으로 바꾸지 않는다."""
    from src.core.types.opportunity.enums import AgeRestrictionType

    item = dict(MAXIMAL_RAW_ITEMS["linkareer"], regions=["알 수 없는 지명"])
    assert to_opportunity("linkareer", item, context=CONTEXT).regions == []

    for min_age, max_age in (("0", "0"), ("1", "99"), ("40", "20"), (None, None)):
        raw = dict(MAXIMAL_RAW_ITEMS["youthcenter"], target_min_age=min_age, target_max_age=max_age)
        eligibility = to_opportunity("youthcenter", raw, context=CONTEXT).eligibility
        assert eligibility.age_restriction_type is AgeRestrictionType.UNKNOWN
        assert (eligibility.min_age, eligibility.max_age) == (None, None)


def test_application_and_activity_periods_stay_separate():
    """지원 기간과 활동 기간을 한 쌍으로 합치면 "언제까지 지원하는가"를 알 수 없게 된다."""
    period = to_opportunity("linkareer", MAXIMAL_RAW_ITEMS["linkareer"], context=CONTEXT).period
    assert (period.application_start_date, period.application_end_date) == (
        date(2026, 10, 1),
        date(2026, 11, 15),
    )
    assert (period.activity_start_date, period.activity_end_date) == (
        date(2026, 11, 20),
        date(2026, 12, 10),
    )


def test_period_type_follows_the_dates_not_the_site_wording():
    always_open = dict(
        MAXIMAL_RAW_ITEMS["allforyoung"],
        period_status="always_open",
        period_start=None,
        period_end=None,
    )
    unspecified = dict(
        MAXIMAL_RAW_ITEMS["allforyoung"],
        period_status="unknown",
        period_start=None,
        period_end=None,
    )
    from src.core.types.opportunity.enums import PeriodType

    assert (
        to_opportunity("allforyoung", always_open, context=CONTEXT).period.period_type
        is PeriodType.ALWAYS_OPEN
    )
    assert (
        to_opportunity("allforyoung", unspecified, context=CONTEXT).period.period_type
        is PeriodType.UNSPECIFIED
    )


def test_three_organization_roles_survive_from_one_item():
    """주최·주관·후원이 다른 기관인 경우를 한 자리로 접지 않는다."""
    from src.core.types.opportunity.enums import OrganizationRole

    organizations = to_opportunity(
        "allcon", MAXIMAL_RAW_ITEMS["allcon"], context=CONTEXT
    ).organizations
    assert [(o.name, o.role) for o in organizations] == [
        ("환경부", OrganizationRole.HOST),
        ("한국환경공단", OrganizationRole.ORGANIZER),
        ("그린재단", OrganizationRole.SPONSOR),
    ]


def test_region_type_distinguishes_eligibility_from_workplace():
    """같은 "서울"이 거주 요건인지 근무지인지를 구분해 담는다 — 구분이 없으면 지역을 한 자리에
    둘 수 없다."""
    from src.core.types.opportunity.enums import RegionType

    contest = to_opportunity("linkareer", MAXIMAL_RAW_ITEMS["linkareer"], context=CONTEXT)
    job = to_opportunity("saramin", MAXIMAL_RAW_ITEMS["saramin"], context=CONTEXT)
    assert [(r.sido, r.type) for r in contest.regions] == [
        ("SEOUL", RegionType.ELIGIBILITY),
        ("GYEONGGI", RegionType.ELIGIBILITY),
    ]
    assert [(r.sido, r.type) for r in job.regions] == [("SEOUL", RegionType.WORK)]


def test_experience_goes_to_eligibility_and_never_to_job_details():
    """경력은 "지원할 수 있는가"의 조건이다 — 채용 상세에 두면 어느 쪽이 맞는지 알 수 없게 된다."""
    from src.core.types.opportunity.enums import EmploymentType, ExperienceType

    jobkorea = to_opportunity("jobkorea", MAXIMAL_RAW_ITEMS["jobkorea"], context=CONTEXT)
    assert jobkorea.eligibility.experience_type is ExperienceType.EXPERIENCED
    assert jobkorea.eligibility.min_experience_years == 3
    assert jobkorea.job_details.employment_types == [EmploymentType.FULL_TIME]
    assert not any(
        f.name.startswith("experience") for f in dataclass_fields(type(jobkorea.job_details))
    )

    saramin = to_opportunity("saramin", MAXIMAL_RAW_ITEMS["saramin"], context=CONTEXT)
    assert saramin.eligibility.experience_type is ExperienceType.ENTRY
    assert saramin.eligibility.min_experience_years is None


def test_prize_amounts_are_only_filled_where_the_origin_separates_them():
    """금액은 원 단위 숫자로만 담는다. 시상내역이 자유 서술인 출처는 원문만 남기고 금액 자리를
    비워 둔다 — 여러 금액이 섞인 문장에서 최고상과 총액을 고르는 것은 해석이다."""
    campuspick = to_opportunity("campuspick", MAXIMAL_RAW_ITEMS["campuspick"], context=CONTEXT)
    assert campuspick.benefits.top_prize_amount == 3_000_000
    assert campuspick.benefits.total_prize_amount == 10_000_000

    allcon = to_opportunity("allcon", MAXIMAL_RAW_ITEMS["allcon"], context=CONTEXT)
    assert allcon.benefits.benefit_text == "대상 300만원, 금상 100만원"
    assert (allcon.benefits.top_prize_amount, allcon.benefits.total_prize_amount) == (None, None)


def test_zero_prize_is_not_stored_as_an_amount():
    """0은 "정보 없음"의 관행 표기다 — 금액 0원으로 저장하면 상금이 없는 공모전이 된다."""
    item = dict(MAXIMAL_RAW_ITEMS["campuspick"], prize_top=0, prize_total="0")
    benefits = to_opportunity("campuspick", item, context=CONTEXT).benefits
    assert (benefits.top_prize_amount, benefits.total_prize_amount) == (None, None)


def test_summary_records_what_produced_it():
    """사이트가 준 요약과 우리가 조립한 요약을 한 필드에 담되, 무엇이 만들었는지를 함께 남긴다."""
    from src.core.types.opportunity.enums import SummarySource

    bokjiro = to_opportunity("bokjiro", MAXIMAL_RAW_ITEMS["bokjiro"], context=CONTEXT)
    applyhome = to_opportunity("applyhome", MAXIMAL_RAW_ITEMS["applyhome"], context=CONTEXT)
    assert bokjiro.summary_source is SummarySource.SOURCE
    assert applyhome.summary_source is SummarySource.RULE
    assert applyhome.summary == "충청남도 분양주택 현대산업개발 주식회사"

    without_summary = dict(MAXIMAL_RAW_ITEMS["bokjiro"], summary=None)
    converted = to_opportunity("bokjiro", without_summary, context=CONTEXT)
    assert (converted.summary, converted.summary_source) == (None, None)


def test_missing_native_id_falls_back_to_a_content_hash():
    """빈 ID로 식별자를 만들면 서로 다른 항목이 같은 열쇠를 갖는다."""
    first = to_opportunity(
        "linkareer", dict(MAXIMAL_RAW_ITEMS["linkareer"], activity_id=None), context=CONTEXT
    )
    second = to_opportunity(
        "linkareer",
        dict(MAXIMAL_RAW_ITEMS["linkareer"], activity_id=None, title="다른 공모전", detail_url="x"),
        context=CONTEXT,
    )
    assert first.opportunity_id != second.opportunity_id
    assert first.opportunity_id.startswith("linkareer:")


def test_last_seen_at_comes_from_the_caller():
    opportunity = to_opportunity("allcon", MAXIMAL_RAW_ITEMS["allcon"], context=CONTEXT)
    assert opportunity.sources[0].last_seen_at == CONTEXT.seen_at
    assert opportunity.sources[0].first_collected_at is None


@pytest.mark.parametrize(
    ("wording", "expected_type", "expected_years"),
    [
        ("신입", "ENTRY", None),
        ("경력 3년 이상", "EXPERIENCED", 3),
        ("신입·경력 2년", "ENTRY_OR_EXPERIENCED", 2),
        ("경력무관", "NONE", None),
        ("학력무관", "NONE", None),
        ("협의 후 결정", None, None),
        (None, None, None),
    ],
)
def test_experience_wording_is_only_read_when_it_is_unambiguous(
    wording, expected_type, expected_years
):
    """읽히지 않는 표기는 비워 둔다 — `UNKNOWN`으로 채우면 "확인했는데 모른다"와 "읽지 못했다"가
    같아져, 나중에 무엇을 다시 봐야 하는지 알 수 없다."""
    item = dict(MAXIMAL_RAW_ITEMS["saramin"], experience=wording)
    eligibility = to_opportunity("saramin", item, context=CONTEXT).eligibility
    actual = eligibility.experience_type
    assert (actual.value if actual is not None else None) == expected_type
    assert eligibility.min_experience_years == expected_years


def test_unreadable_values_are_dropped_instead_of_breaking_the_conversion():
    """원본 필드가 예상한 모양이 아닐 때 변환이 멈추면 그 사이트 수집 전체가 한 항목 때문에
    끊긴다. 읽히지 않는 값만 버리고 나머지는 그대로 담는다."""
    item = dict(
        MAXIMAL_RAW_ITEMS["bokjiro"],
        # 숫자가 아닌 조회수 표기, 목록이 아닌 서식, 이름 없는 항목과 모양이 다른 항목
        forms=[{"url": "https://x/1.hwp"}, "첨부 하나", {"name": "  ", "url": None}],
        life_cycle=["청년", None, "청년"],
    )
    converted = to_opportunity("bokjiro", item, context=CONTEXT)
    assert converted.application.documents == []
    assert converted.raw_categories[:1] == ["청년"]

    no_forms = dict(MAXIMAL_RAW_ITEMS["bokjiro"], forms=None)
    assert to_opportunity("bokjiro", no_forms, context=CONTEXT).application.documents == []

    unreadable_count = dict(MAXIMAL_RAW_ITEMS["youthcenter"], view_count="집계 중")
    assert to_opportunity("youthcenter", unreadable_count, context=CONTEXT).view_count is None
