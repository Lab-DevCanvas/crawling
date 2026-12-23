"""중분류별 동의어와 대상·행위 조합을 검사한다. 공고 전체가 아닌 동일한 인용 구절 안에서만 판단한다."""

import re

# 단일 단어만으로 뜻이 명확한 표현만 등록한다.
SYNONYMS = {
    "ACTIVITY_EVENT": r"\b(?:expo|conference|webinar|symposium)\b|심포지움|학술대회|공개토론",
    "ACTIVITY_LECTURE": "초청강좌|명사초청|인문학강좌|강좌수강생|체험교실",
    "ACTIVITY_MENTORING": "멘토링|교류회|네트워킹데이|네트웍킹",
    "ACTIVITY_VOLUNTEER": "재능기부|나눔활동",
    "CONTEST_ARTS": "노래자랑|가창대회|댄스배틀|성악경연|밴드경연|춤경연",
    "CONTEST_WRITING": "독후감|신춘문예|글짓기|문예공모|수필공모",
    "CONTEST_IDEA": "이름짓기|명칭짓기|이름공모",
    "JOB_FAIR": r"채용상담회|직무설명회|커리어페어|\bcareer\s*fair\b",
    "EDUCATION_TECH": r"\b(?:python|javascript|devops|kubernetes|sql|react)\b|사물인터넷|사이버시큐리티",
    "EDUCATION_PRACTICE": "면접대비|면접준비|입사서류작성|자기소개서작성",
    "POLICY_FINANCE": "융자지원|이자지원|이차보전|내일채움공제|채무탕감",
    "POLICY_GENERAL": "생계급여|생계비지원|기초연금|장애인연금|요금감면|긴급생계|급식지원",
    "POLICY_FAMILY": "아이맡김|산후조리|산모신생아|임신지원",
    "POLICY_HEALTH": "발달재활|재활치료|마음상담|난임시술|예방접종|진료지원",
    "POLICY_PARTICIPATION": "청년위원회|청년정책협의체|청년정책단",
    "POLICY_CULTURE": "문화바우처|예술패스|문화이용권",
    "POLICY_HOUSING": "임대주거비|전월세|보증금대출|대중교통비",
    "STARTUP_SPACE": "창업보육센터|공유오피스|공유주방|코워킹스페이스",
    "STARTUP_INVEST": "액셀러레이터|엑셀러레이터|벤처캐피탈",
}

# 주제어와 실질적 행위가 가까운 범위에서 함께 제시되어야 한다.
PURPOSES = {
    "ACTIVITY_PANEL": ("행사|축제|정책|프로젝트", "기획할|기획하고|운영진모집"),
    "ACTIVITY_VOLUNTEER": ("어르신|취약계층|아동", "돕는|도우미모집|학습지도"),
    "ACTIVITY_MEDIA": ("카드뉴스|블로그|sns|홍보영상", "제작할|제작하는|작성할|취재할"),
    "CONTEST_ARTS": ("노래|성악|춤|연주|합창|댄스", "경연|다시부르기대회|참가팀모집"),
    "CONTEST_DESIGN": ("숏츠|숏비디오|광고물|광고제|뮤직비디오", "공모|출품|콘테스트"),
    "EDUCATION_JOB": (
        "회계|경영사무|바리스타|물류|반도체|광고|인사관리",
        "교육생|양성과정|교육과정|전문인력양성",
    ),
    "EDUCATION_LANGUAGE": ("영어|일본어|중국어", "회화과정|회화수업|회화교육"),
    "EDUCATION_TECH": (
        "프로그래밍|웹서비스|네트워크보안|자동화|블록체인",
        "교육|양성과정|과정수강",
    ),
    "POLICY_GENERAL": ("장애인|저소득|차상위|취약계층", "비용지원|부담경감|감면|생계보장"),
    "POLICY_CULTURE": ("공연|전시|연극|영화|예술", "관람비|관람기회|창작비지원|관람료지원"),
    "POLICY_FINANCE": ("청년|대학생|신혼부부", "목돈마련|이자부담경감|이자보전"),
    "POLICY_EMPLOYMENT": ("일경험|면접|채용", "장려금|정장대여|비용지원|활동비지원"),
    "POLICY_PARTICIPATION": ("청년|청소년", "위원위촉|위원모집|정책제안단|정책수립참여"),
    "STARTUP_SUPPORT": ("창업|스타트업|벤처기업", "성장촉진|경영개선|경영안정|성장지원|후속지원"),
    "STARTUP_SPACE": ("창업|스타트업", "사업장임대료|사무실제공|공간제공|상가임대"),
    "STARTUP_BUSINESS": ("제품|브랜드|아이템", "시장진출|상용화|제품화|판촉지원"),
}


def meaning_match(code: str, quote: str, title: str) -> str:
    """거절이면 빈 문자열, 일치하면 근거 유형을 반환한다."""
    text = re.sub(r"\s+", "", quote).lower()
    context = re.sub(r"\s+", "", title).lower() + " " + text
    if quote.count("#") >= 2 or re.search("수료자대상|수료자에한|수료생대상|출신자대상", text):
        return ""
    if re.search("해당없|대상아님|지원하지않|지원안함|제외|미지원|제공하지않", context):
        return ""
    if code in {"ACTIVITY_EVENT", "ACTIVITY_LECTURE"} and re.search(
        "스태프|스탭|운영요원|행사요원|봉사|강사모집|강연자모집|강연단체|기획단|특강기획", context
    ):
        return ""
    if code.startswith("EDUCATION_") and re.search("채용연계|채용조건|취업연계", context):
        return ""
    if code == "STARTUP_SPACE" and re.search("스마트팜패키지|교육생모집", context):
        return ""
    if code == "POLICY_PARTICIPATION" and re.search("역량강화교육|교육생모집", context):
        return ""
    if code in SYNONYMS and re.search(SYNONYMS[code], quote.lower() + " " + text):
        return "synonym"
    if code in PURPOSES:
        topic, action = PURPOSES[code]
        if re.search(f"(?:{topic})[^.!?。]{{0,20}}(?:{action})", text):
            return "purpose"
    return ""
