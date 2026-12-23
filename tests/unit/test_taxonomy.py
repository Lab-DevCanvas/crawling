"""탐색 분류별 대표 제목과 중복·미분류 경계를 고정한다."""

from src.core.services.collection.taxonomy import RULES, classify


def test_all_subcategories_have_reachable_examples():
    cases = {
        "contest": {
            "CONTEST_SPORTS": "대학생 풋살 대회",
            "CONTEST_ARTS": "국제 음악 콩쿠르",
            "CONTEST_WRITING": "청소년 백일장",
            "CONTEST_IDEA": "서비스 기획 공모전",
            "CONTEST_AI_SOFTWARE": "대학생 해커톤",
            "CONTEST_RESEARCH": "학술 논문 대회",
            "CONTEST_DESIGN": "청년 쇼츠 공모전",
            "CONTEST_STARTUP": "창업 경진대회",
            "CONTEST_SOCIAL_POLICY": "정책 제안 공모",
        },
        "activity": {
            "ACTIVITY_LECTURE": "진로 특강",
            "ACTIVITY_PANEL": "청년 모니터링단",
            "ACTIVITY_EVENT": "지역 청년 포럼",
            "ACTIVITY_REVIEW": "제품 체험단",
            "ACTIVITY_GROWTH": "자기계발 캠프",
            "ACTIVITY_SUPPORTERS": "홍보대사 모집",
            "ACTIVITY_MEDIA": "대학생 기자단",
            "ACTIVITY_VOLUNTEER": "교육 봉사단 모집",
            "ACTIVITY_MENTORING": "선배와의 네트워킹",
            "ACTIVITY_CLUB": "대학 연합 동아리",
            "ACTIVITY_GLOBAL": "국제 교류 참가자 모집",
            "EDUCATION_TECH": "AI 교육",
            "EDUCATION_JOB": "직무 전문교육",
            "EDUCATION_BOOTCAMP": "여름 부트캠프",
            "EDUCATION_PRACTICE": "실무 프로젝트 교육",
            "EDUCATION_EXAM": "자격증 대비 강좌",
            "EDUCATION_LANGUAGE": "해외 연수",
            "JOB_TRAINING": "채용 연계형 교육",
            "JOB_VISIT": "기업 탐방",
            "JOB_FAIR": "취업 박람회",
            "JOB_COUNSELING": "모의면접",
        },
        "job": {"JOB_RECRUIT": "신입 사원 모집", "JOB_INTERN": "체험형 인턴"},
        "youth-policy": {
            "POLICY_WELFARE": "청년 복지 지원",
            "POLICY_GENERAL": "장제급여",
            "POLICY_FAMILY": "국민연금 출산크레딧",
            "POLICY_PARTICIPATION": "청년정책조정위원회 모집",
            "STARTUP_TRAINING": "창업 교육",
            "POLICY_SCHOLARSHIP": "대학생 등록금 지원",
            "POLICY_FINANCE": "청년 수당",
            "POLICY_HOUSING": "월세 지원",
            "POLICY_EMPLOYMENT": "직업 훈련",
            "POLICY_SPACE": "청년센터 운영",
            "POLICY_CULTURE": "청년예술 지원사업",
            "STARTUP_SUPPORT": "청년 창업기업 육성",
            "POLICY_HEALTH": "심리 상담",
            "STARTUP_EARLY": "초기창업패키지",
            "STARTUP_BUSINESS": "기술 사업화 지원",
            "STARTUP_RD": "R&D 지원",
            "STARTUP_INVEST": "창업 투자 지원",
            "STARTUP_RESEARCH": "산학협력 지원",
            "STARTUP_SPACE": "창업 공간 지원",
        },
    }
    assert {code for examples in cases.values() for code in examples} == RULES.keys()
    for legacy, examples in cases.items():
        for code, title in examples.items():
            assert classify({"category": legacy, "title": title}) == {
                "main_category": code.split("_")[0],
                "sub_categories": [code],
            }, title


def test_multiple_or_missing_evidence():
    doc = {"category": "contest", "title": "지역사회 AI 해커톤"}
    assert classify(doc, {"category": "AI"})["sub_categories"] == [
        "CONTEST_AI_SOFTWARE",
        "CONTEST_SOCIAL_POLICY",
    ]
    assert classify({"category": "contest", "title": "미정"})["sub_categories"] == []
    assert classify({}) == {"main_category": None, "sub_categories": []}


def test_activity_can_move_to_another_main_category():
    for title, code in [
        ("든든학업지원금 사업 안내", "POLICY_SCHOLARSHIP"),
        ("청년공감 잡(JOB)페스타 in 부산", "JOB_FAIR"),
        ("지역 아이디어톤 참여자 모집", "CONTEST_IDEA"),
        ("청년 직무 컨퍼런스", "ACTIVITY_EVENT"),
    ]:
        assert classify(
            {"category": "activity", "title": title}, {"sub_category": "education"}
        ) == {"main_category": code.split("_")[0], "sub_categories": [code]}


def test_general_welfare_is_separate_from_youth():
    for title in ("긴급복지 생계지원", "노인복지민간단체지원", "청소년복지시설 운영 지원"):
        assert classify({"category": "youth-policy", "title": title})["sub_categories"] == [
            "POLICY_GENERAL"
        ]
    assert classify({"category": "youth-policy", "title": "청년 문화복지카드"})[
        "sub_categories"
    ] == ["POLICY_WELFARE"]
    assert classify(
        {"category": "activity", "title": "AI Rookie Camp"}, {"sub_category": "education"}
    )["sub_categories"] == ["EDUCATION_TECH"]


def test_extended_terms_and_false_positives():
    for title, category, expected in [
        ("국제 음악 콩쿨", "contest", "CONTEST_ARTS"),
        ("클라우드 보안 교육", "activity", "EDUCATION_TECH"),
        ("과정평가형 국가자격", "activity", "EDUCATION_EXAM"),
        ("청년 웨비나", "activity", "ACTIVITY_EVENT"),
        ("계약직 사원 모집", "job", "JOB_RECRUIT"),
    ]:
        assert expected in classify({"title": title, "category": category})["sub_categories"]
    for title, category in [
        ("박람회 운영요원 모집", "activity"),
        ("마포청년창업지원센터 공지", "activity"),
        ("청년센터 소식", "youth-policy"),
    ]:
        assert not classify({"title": title, "category": category})["sub_categories"]
