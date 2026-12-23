"""탐색용 대분류와 중분류의 코드·표시명·판정 규칙. 기존 정제 category와 독립적으로 계산한다."""

import re
from enum import StrEnum


class MainCategory(StrEnum):
    CONTEST = "CONTEST"
    ACTIVITY = "ACTIVITY"
    EDUCATION = "EDUCATION"
    JOB = "JOB"
    POLICY = "POLICY"
    STARTUP = "STARTUP"


LABELS = {
    MainCategory.CONTEST: "공모전·대회",
    MainCategory.ACTIVITY: "대외활동·경험",
    MainCategory.EDUCATION: "교육·역량개발",
    MainCategory.JOB: "취업·채용",
    MainCategory.POLICY: "정책·지원사업",
    MainCategory.STARTUP: "창업·연구개발",
}

# 코드별 표시명과 공백 제거 후 적용할 패턴. 같은 대분류 안에서는 여러 항목이 일치할 수 있다.
RULES = {
    "CONTEST_IDEA": ("아이디어·기획", "아이디어|아이디어톤|기획|마케팅|전략|네이밍|명칭공모"),
    "CONTEST_AI_SOFTWARE": (
        "AI·SW·개발",
        "해커톤|메이커톤|인공지능|개발|알고리즘|소프트웨어|데이터분석|(?<![a-z])(ai|sw)(?![a-z])",
    ),
    "CONTEST_RESEARCH": ("논문·학술·연구", "논문|학술|연구"),
    "CONTEST_DESIGN": (
        "디자인·콘텐츠·영상",
        "디자인|콘텐츠|영상|필름메이커|브랜딩|웹툰|포스터|ucc|사진|숏폼|캐릭터|쇼츠|미술|그림|미디어|일러스트|시나리오|단편영화|영상제|카드뉴스|만화|애니메이션|로고|캘리그라피|작품공모|릴스|표어|슬로건",
    ),
    "CONTEST_SPORTS": (
        "스포츠·체육 대회",
        "(?:스포츠|체육|축구|풋살|농구|야구|배드민턴|테니스|태권도|수영)(?:경기|대회|리그|선수권|경진)|마라톤대회|체육대회",
    ),
    "CONTEST_ARTS": (
        "예술·공연·음악",
        "콩쿠르|콩쿨|국악|무용|버스킹|오디션|공연팀|음악경연|가요제|안무공모|작곡공모|미술대전",
    ),
    "CONTEST_WRITING": (
        "문학·글쓰기",
        "수기공모|수기전|글쓰기|에세이|문학상|동화공모|백일장|시창작공모|소설공모",
    ),
    "CONTEST_STARTUP": ("창업·사업계획", "창업|사업계획|비즈니스모델"),
    "CONTEST_SOCIAL_POLICY": ("사회문제·정책제안", "사회문제|지역사회|사회혁신|정책|공공데이터"),
    "ACTIVITY_SUPPORTERS": ("서포터즈·홍보대사", "서포터[즈스]|홍보대사|[앰엠]버서더"),
    "ACTIVITY_REVIEW": ("체험단·리뷰어", "체험단|리뷰어|리뷰단"),
    "ACTIVITY_EVENT": (
        "행사·포럼·컨퍼런스",
        "컨퍼런스|콘퍼런스|포럼|페스타|축제|토론회|심포지엄|페스티벌|웨비나|세미나|박람회|토크콘서트|컨벤션|엑스포|워크숍|워크샵",
    ),
    "ACTIVITY_LECTURE": ("강연·특강·클래스", "특강|강연|강의|원데이클래스|마스터클래스|오픈클래스"),
    "ACTIVITY_PANEL": (
        "기획단·참여단·모니터링단",
        "기획단|참여단|모니터링단|모니터단|자문단|심사단|평가단|참여위원",
    ),
    "ACTIVITY_GROWTH": ("자기계발·교류", "자기계발|자기개발|진로탐색캠프|청년교류"),
    "ACTIVITY_MEDIA": ("기자단·콘텐츠 제작", "기자단|제작단|크리에이터|콘텐츠제작"),
    "ACTIVITY_VOLUNTEER": ("봉사활동·사회공헌", "봉사|사회공헌"),
    "ACTIVITY_MENTORING": ("멘토링·네트워킹", "멘토|멘티|네트워킹"),
    "ACTIVITY_CLUB": ("동아리·커뮤니티", "동아리|커뮤니티|스터디|학회"),
    "ACTIVITY_GLOBAL": ("해외교류·글로벌", "해외|국제교류|글로벌"),
    "EDUCATION_TECH": (
        "AI·SW·데이터",
        "인공지능|데이터|소프트웨어|클라우드|파이썬|정보보안|사이버보안|풀스택|백엔드|프론트엔드|머신러닝|딥러닝|개발|코딩|(?<![a-z])(ai|sw)(?![a-z])",
    ),
    "EDUCATION_JOB": ("직무 전문교육", "직무|마케팅|금융|디자인|전문가양성과정|영상편집"),
    "EDUCATION_BOOTCAMP": ("부트캠프·집중교육", "부트캠프|집중교육|국비교육"),
    "EDUCATION_PRACTICE": ("취업·실무교육", "취업|실무|포트폴리오|실습"),
    "EDUCATION_EXAM": ("자격증·시험", "자격증|시험대비|자격시험|국가자격|과정평가형"),
    "EDUCATION_LANGUAGE": ("해외연수·어학", "해외연수|어학|외국어"),
    "JOB_RECRUIT": ("신입·일반채용", "신입|경력무관|공채|수시채용|정규직|계약직|정기채용"),
    "JOB_INTERN": ("인턴십·현장실습", "인턴|현장실습"),
    "JOB_TRAINING": ("채용연계형 교육", "채용(연계|조건).*?(교육|과정|부트캠프|훈련)"),
    "JOB_VISIT": ("기업탐방·직무체험", "기업탐방|기업견학|직무체험|일경험"),
    "JOB_FAIR": (
        "취업박람회·설명회",
        "(취업|채용|기업|일자리)(박람회|설명회|페스타)|(?:잡(?:\\(job\\))?|job)페스타",
    ),
    "JOB_COUNSELING": (
        "취업컨설팅·멘토링",
        "취업컨설팅|커리어멘토링|모의면접|자소서첨삭|자기소개서첨삭",
    ),
    "POLICY_WELFARE": ("청년복지·생활지원", "청년(?:복지|문화복지|문화지원|생활지원|생활비)"),
    "POLICY_GENERAL": (
        "일반복지·생활지원",
        "복지(?!재단|부장관)|문화지원|생활지원|장제급여|장애인개인예산|정착금지원",
    ),
    "POLICY_FAMILY": ("돌봄·가족지원", "돌봄|출산|육아|양육|보육|한부모"),
    "POLICY_PARTICIPATION": (
        "정책참여·위원회",
        "정책(?:조정)?위원회|정책네트워크|참여위원회|청년참여기구",
    ),
    "POLICY_SCHOLARSHIP": (
        "장학금·교육비",
        "장학|학업지원금|학비보조|교육비|등록금|평생교육이용권",
    ),
    "POLICY_FINANCE": ("생활비·금융지원", "수당|생활비|금융|대출|자산형성|저축|채무조정|대부사업"),
    "POLICY_HOUSING": ("주거·교통지원", "주거|주택|청약|월세|전세|교통|기숙사"),
    "POLICY_EMPLOYMENT": ("취업·직업훈련", "취업|구직|직업훈련|일자리|고용지원|지원고용"),
    "POLICY_CULTURE": (
        "문화·예술·여가 지원",
        "문화(?:예술|활동|생활|누리|이용|향유|비지원|패스)|예술(?:인|활동|지원|창작)|여가지원|스포츠강좌|체육활동|공연관람",
    ),
    "POLICY_SPACE": (
        "청년공간·센터",
        "청년(?:활동|문화|복합|지원)?(?:센터|공간|카페|라운지|허브|마루)(?:운영|조성|설치|이용|개소|대관|활성화|$)",
    ),
    "POLICY_HEALTH": (
        "건강·심리지원",
        "건강|심리|자살예방|의료지원|의료비|의료급여|수술지원|장기요양|질환예방|치료비|진료비",
    ),
    "STARTUP_TRAINING": (
        "창업교육·창업경험",
        "창업(?:교육|체험|캠프|아카데미|실습|경험|기획프로그램)",
    ),
    "STARTUP_EARLY": ("예비창업·초기창업", "(예비|초기)창업"),
    "STARTUP_BUSINESS": ("창업 사업화", "사업화|시제품|판로"),
    "STARTUP_RD": ("R&D·기술개발", "r&d|기술개발|연구개발"),
    "STARTUP_INVEST": ("투자·액셀러레이팅", "투자|[액엑]셀러레이팅|데모데이"),
    "STARTUP_RESEARCH": ("산학협력·연구과제", "산학협력|연구과제|공동연구"),
    "STARTUP_SUPPORT": (
        "창업지원·기업육성",
        "창업(?:지원(?!센터|기관|단)|활성화|육성|보육센터운영)|(?:스타트업|창업기업|창업가|창업자|벤처기업)(?:모집|지원|육성|발굴|성장)",
    ),
    "STARTUP_SPACE": ("창업공간·멘토링", "입주|창업공간|멘토링|컨설팅"),
}

LEGACY = {
    "contest": MainCategory.CONTEST,
    "activity": MainCategory.ACTIVITY,
    "job": MainCategory.JOB,
    "internship": MainCategory.JOB,
    "startup-support": MainCategory.STARTUP,
    **dict.fromkeys(
        ("housing", "scholarship", "youth-policy", "government-policy"), MainCategory.POLICY
    ),
}

HINTS = {"housing": "주택", "scholarship": "장학금", "internship": "인턴"}


RAW_FIELDS = ("categories", "category", "tags", "experience", "sub_category", "category_medium")


def classify(doc: dict, raw: dict | None = None) -> dict:
    """원본의 목록 구분과 제목으로 대분류를 고르고 해당 분류 안에서만 세부 분야를 매긴다."""
    raw = raw or {}
    legacy = doc.get("category") or ""
    main = LEGACY.get(legacy)
    section = raw.get("sub_category")
    title = re.sub(r"\s+", "", doc.get("title") or "").lower()
    # 공백을 지우면 AI Rookie 같은 영문 어절의 경계가 사라진다.
    original_title = (doc.get("title") or "").lower()
    medium = str(raw.get("category_medium") or "").replace(" ", "")
    if main == MainCategory.ACTIVITY and section == "club":
        title += "동아리"
    elif main == MainCategory.ACTIVITY and re.search(
        "공모전|경진대회|해커톤|아이디어톤|콩쿠르|콩쿨|공개오디션", title
    ):
        main = MainCategory.CONTEST
    elif main == MainCategory.ACTIVITY and re.search(
        "서포터[즈스]|홍보대사|[앰엠]버서더|체험단|리뷰어|리뷰단|기자단|봉사단|동아리", title
    ):
        pass
    elif main == MainCategory.ACTIVITY and re.search("장학금|장학생|학업지원금|학비보조", title):
        main = MainCategory.POLICY
    elif main == MainCategory.ACTIVITY and any(
        re.search(p, title) for k, (_, p) in RULES.items() if k.startswith("JOB_")
    ):
        main = MainCategory.JOB
    elif main in (MainCategory.ACTIVITY, MainCategory.POLICY) and re.search(
        "창업|사업화|산학협력|연구과제|기술개발|연구개발|r&d|액셀러레이팅", title + " " + medium
    ):
        main = MainCategory.STARTUP
    elif main == MainCategory.ACTIVITY and re.search("특강|강연|기획단|참여단|모니터링단", title):
        pass
    elif main == MainCategory.ACTIVITY and (
        (section == "education" and not re.search(RULES["ACTIVITY_EVENT"][1], title))
        or re.search(
            "교육|부트캠프|연수|아카데미|강좌|국가자격|과정평가형|포트폴리오작성|전문가양성과정",
            title,
        )
    ):
        main = MainCategory.EDUCATION
    text = " ".join(
        (
            title,
            original_title,
            str(raw.get("experience") or "").replace(" ", ""),
            medium,
            HINTS.get(legacy, ""),
            *(
                str(raw.get(k) or "").replace(" ", "").lower()
                for k in ("categories", "category", "tags")
            ),
        )
    )
    subs = [
        code
        for code, (_, pattern) in RULES.items()
        if code.startswith(f"{main}_") and re.search(pattern, text)
    ]
    if "ACTIVITY_EVENT" in subs and re.search("스태프|스탭|운영요원|행사요원", title):
        subs.remove("ACTIVITY_EVENT")
    if "POLICY_WELFARE" in subs and "POLICY_GENERAL" in subs:
        subs.remove("POLICY_GENERAL")
    return {"main_category": main.value if main else None, "sub_categories": subs}
