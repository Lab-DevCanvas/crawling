"""
Collector 원본 아이템 → 공통 Activity 딕셔너리 정규화.

역할/범위: 각 collector가 반환하는 원본 필드명(사이트마다 제각각)을 `common_activities` 컬렉션의 고정
필드(title/source/source_native_id/category/detail_url/summary/period_*)로 매핑하는 유일한 지점.
새 collector를 추가하면 이 파일에 매핑 함수 하나를 추가하고 SOURCE_NORMALIZERS에 등록하면 된다
(docs/collector-integration.md "신규 collector 추가 체크리스트" 참고).

기관·지역·혜택·분류·지원 정보·자격조건처럼 원본의 구조화된 값에서 확정되는 필드는
`structured_fields.py`가 만들고 `normalize_item()`이 함께 넣는다.

원칙: 여기서 다루지 않는 필드(예: bokjiro의 selection_criteria, linkareer의 benefits 등 사이트별 상세
필드)는 버리지 않는다 — raw 컬렉션에 원본 그대로 보존되므로, common 컬렉션은 "조회/필터링에 쓰는
정규화된 뷰"로만 존재한다.
"""

from collections.abc import Callable

from src.collectors.housing.applyhome.applyhome import detail_url as applyhome_detail_url
from src.collectors.period import judge_period, today_kst
from src.core.services.collection.collected_content import collected_content
from src.core.services.collection.structured_fields import structured_fields
from src.core.services.collection.taxonomy import classify

CategoryValue = (
    str  # 허용값의 유일 진실은 src/core/services/refinement/categorization.py의 CATEGORY_CHOICES
)

# bokjiro/youthcenter는 8종 중 정확히 어디에 속하는지(청년정책/주거/창업지원 등) 내용을 읽어야
# 알 수 있다 — 수집 시점엔 일단 "youth-policy"(가장 근접한 기본값)로 두고, categorization.py의 AI
# 재분류 배치(src/core/services/refinement/categorization.py)가 실제 내용을 보고 정확한 카테고리로
# 다시 채운다. 예전 값("government-policy")은 8종 목록에 없으므로 더 이상 쓰지 않는다.
_GOVERNMENT_POLICY_DEFAULT_CATEGORY = "youth-policy"

# 주택청약 두 소스는 소스만 봐도 주거 공고임이 확실하므로 수집 시점에 바로 "housing"을 붙인다.
# 분양인지 임대인지, 어느 유형인지는 raw의 원문 필드가 들고 있고 그 어휘 매핑은 정제 단계의 몫이다.
_HOUSING_CATEGORY = "housing"


def _bokjiro(item: dict) -> dict:
    return {
        "title": item.get("title"),
        "source": "bokjiro",
        "source_native_id": str(item.get("service_id")),
        "category": _GOVERNMENT_POLICY_DEFAULT_CATEGORY,
        "detail_url": item.get("detail_url"),
        "summary": item.get("summary"),
        "period_status": item.get("period_status", "unknown"),
        "period_start": item.get("period_start"),
        "period_end": item.get("period_end"),
        "raw_period_text": item.get("raw_period_text"),
    }


_YOUTHCENTER_DETAIL_URL = (
    "https://www.youthcenter.go.kr/youthPolicy/ythPlcyTotalSearch/ythPlcyDetail/{policy_id}"
)


def youthcenter_detail_url(policy_id: object) -> str | None:
    """온통청년 정책 하나의 **원문 주소**를 정책번호로 만든다.

    ## 왜 원천이 주는 주소를 쓰지 않는가

    `getPlcy`는 원문 주소를 주지 않는다. 주는 것은 `aplyUrlAddr`(신청 사이트)와
    `refUrlAddr1`(참고 링크)이고, 둘 다 보통 **다른 기관의 홈페이지**다. 그것을 원문 자리에
    넣고 있었던 탓에 2026-12-12 기준 1,286건 중 380건(31.1%)이 도메인 루트를 가리켰다 —
    누르면 정책이 아니라 그 기관 홈페이지가 열렸고, 63건은 아예 비어 있었다.

    정책번호로 만드는 이 주소는 그 정책 하나를 연다. 2026-12-12에 실제 정책번호 둘로
    브라우저에서 확인했다(제목이 저장된 제목과 정확히 같았다). 서버가 돌려주는 HTML은
    정책마다 같은 껍데기이고 내용은 화면에서 채워지므로, **받아온 바이트로는 확인할 수 없다** —
    이 주소가 맞는지는 사람이 열어 보는 것으로만 확인된다.

    `None`을 돌려주는 경우: 정책번호가 없을 때. 그때는 만들 주소가 없다.
    """
    if policy_id is None:
        return None
    text = str(policy_id).strip()
    if not text:
        return None
    return _YOUTHCENTER_DETAIL_URL.format(policy_id=text)


def _youthcenter(item: dict) -> dict:
    policy_id = item.get("policy_id")
    return {
        "title": item.get("title"),
        "source": "youthcenter",
        "source_native_id": str(policy_id),
        "category": _GOVERNMENT_POLICY_DEFAULT_CATEGORY,
        "detail_url": youthcenter_detail_url(policy_id),
        "summary": item.get("description") or item.get("support_content"),
        # 원천이 주는 `apply_url`은 **신청 사이트**(보통 다른 기관의 홈페이지)이지 이 정책의
        # 원문이 아니다. 그래서 그 자리에 둔다 — `application_url`의 뜻이 바로 그것이다.
        "application_url": item.get("apply_url") or item.get("ref_url"),
        "period_status": item.get("period_status", "unknown"),
        "period_start": item.get("period_start"),
        "period_end": item.get("period_end"),
        "raw_period_text": item.get("raw_period_text"),
    }


def _linkareer(item: dict) -> dict:
    return {
        "title": item.get("title"),
        "source": "linkareer",
        "source_native_id": str(item.get("activity_id")),
        "category": "contest",
        "detail_url": item.get("detail_url"),
        # 요약 자리에는 **본문**을 넣는다. 전에는 기관명(`organization`)을 넣고 있었고, 그래서
        # 통합 문서의 "내용 요약"이 회사 이름이었다. 본문이 없으면 비운다 — 기관명으로 메우면
        # 읽는 쪽이 요약이 없다는 것을 알 수 없다.
        "summary": item.get("detail_text"),
        "period_status": item.get("period_status", "unknown"),
        "period_start": item.get("period_start"),
        "period_end": item.get("period_end"),
        "raw_period_text": item.get("raw_period_text"),
    }


def _allcon(item: dict) -> dict:
    return {
        "title": item.get("title"),
        "source": "allcon",
        "source_native_id": str(item.get("contest_id")),
        "category": "contest",
        "detail_url": item.get("detail_url"),
        # 요약 자리에는 **본문**을 넣는다. 전에는 기관명(`organization`)을 넣고 있었고, 그래서
        # 통합 문서의 "내용 요약"이 회사 이름이었다. 본문이 없으면 비운다 — 기관명으로 메우면
        # 읽는 쪽이 요약이 없다는 것을 알 수 없다.
        "summary": item.get("detail_text"),
        "period_status": item.get("period_status", "unknown"),
        "period_start": item.get("period_start"),
        "period_end": item.get("period_end"),
        "raw_period_text": item.get("raw_period_text"),
    }


def _campuspick(item: dict) -> dict:
    return {
        "title": item.get("title"),
        "source": "campuspick",
        "source_native_id": str(item.get("contest_id")),
        "category": "contest",
        "detail_url": item.get("detail_url"),
        "summary": item.get("detail_text"),
        "period_status": item.get("period_status", "unknown"),
        "period_start": item.get("period_start"),
        "period_end": item.get("period_end"),
        "raw_period_text": item.get("raw_period_text"),
    }


def _data_go_kr(item: dict) -> dict:
    # data_go_kr 목록은 사이트가 부여하는 고유 ID를 따로 내려주지 않으므로(docs/mongodb-schema.md의
    # "source_native_id를 만들 수 없는 소스" 절 참고), title+detail_url 조합 해시를 대체 ID로 쓴다.
    import hashlib

    fallback_id = hashlib.sha1(
        f"{item.get('title')}|{item.get('detail_url')}".encode()
    ).hexdigest()[:16]
    return {
        "title": item.get("title"),
        "source": "data_go_kr",
        "source_native_id": fallback_id,
        "category": "contest",
        "detail_url": item.get("detail_url"),
        "summary": item.get("host"),
        "period_status": item.get("period_status", "unknown"),
        "period_start": item.get("period_start"),
        "period_end": item.get("period_end"),
        "raw_period_text": item.get("raw_period_text"),
    }


def _linkareer_activity(item: dict) -> dict:
    return {
        "title": item.get("title"),
        "source": "linkareer_activity",
        "source_native_id": str(item.get("activity_id")),
        "category": "activity",
        "detail_url": item.get("detail_url"),
        # 요약 자리에는 **본문**을 넣는다. 전에는 기관명(`organization`)을 넣고 있었고, 그래서
        # 통합 문서의 "내용 요약"이 회사 이름이었다. 본문이 없으면 비운다 — 기관명으로 메우면
        # 읽는 쪽이 요약이 없다는 것을 알 수 없다.
        "summary": item.get("detail_text"),
        "period_status": item.get("period_status", "unknown"),
        "period_start": item.get("period_start"),
        "period_end": item.get("period_end"),
        "raw_period_text": item.get("raw_period_text"),
    }


def _campuspick_activity(item: dict) -> dict:
    return {
        "title": item.get("title"),
        "source": "campuspick_activity",
        "source_native_id": str(item.get("activity_id")),
        "category": "activity",
        "detail_url": item.get("detail_url"),
        "summary": item.get("detail_text"),
        "period_status": item.get("period_status", "unknown"),
        "period_start": item.get("period_start"),
        "period_end": item.get("period_end"),
        "raw_period_text": item.get("raw_period_text"),
    }


def _allforyoung(item: dict) -> dict:
    return {
        "title": item.get("title"),
        "source": "allforyoung",
        "source_native_id": str(item.get("post_id")),
        "category": "activity",
        "detail_url": item.get("detail_url"),
        "summary": item.get("description"),
        "period_status": item.get("period_status", "unknown"),
        "period_start": item.get("period_start"),
        "period_end": item.get("period_end"),
        "raw_period_text": item.get("raw_period_text"),
    }


def _applyhome(item: dict) -> dict:
    return {
        "title": item.get("title"),
        "source": "applyhome",
        "source_native_id": str(item.get("pblanc_no")),
        "category": _HOUSING_CATEGORY,
        # 주소를 저장하기 전에 수집한 원본에도 공고번호는 있다.
        "detail_url": item.get("detail_url") or applyhome_detail_url(item.get("pblanc_no")),
        "summary": " ".join(
            part
            for part in (item.get("region"), item.get("supply_type"), item.get("constructor"))
            if part
        )
        or None,
        "period_status": item.get("period_status", "unknown"),
        "period_start": item.get("period_start"),
        "period_end": item.get("period_end"),
        "raw_period_text": item.get("raw_period_text"),
    }


def _lh_apply(item: dict) -> dict:
    return {
        "title": item.get("title"),
        "source": "lh_apply",
        "source_native_id": str(item.get("pan_id")),
        "category": _HOUSING_CATEGORY,
        "detail_url": item.get("detail_url"),
        "summary": " ".join(part for part in (item.get("region"), item.get("notice_type")) if part)
        or None,
        "period_status": item.get("period_status", "unknown"),
        "period_start": item.get("period_start"),
        "period_end": item.get("period_end"),
        "raw_period_text": item.get("raw_period_text"),
    }


def _judge_job_period(item: dict) -> dict:
    """saramin/jobkorea 전용 기간 판정. 이 두 소스는 collector 단계에서 judge_period()를 호출하지
    않고 start_date/deadline 원본 문자열만 raw에 저장하므로(src/core/types/persistence/raw/saramin.py 참고)
    여기서 그 값을 기준으로 판정한다. always_open_hint를 넘기지 않으므로(달력 API 응답에 "상시" 류
    텍스트가 없음) 이 두 소스는 구조적으로 always_open 상태에 도달하지 않는다. 다른 정규화 함수와
    반환 필드 집합을 맞추기 위해 judge_period()의 period_basis는 제외한다."""
    period = judge_period(start=item.get("start_date"), end=item.get("deadline"), today=today_kst())
    return {k: v for k, v in period.items() if k != "period_basis"}


def saramin_summary(item: dict) -> str | None:
    """본문이 없으면 확인 가능한 목록 조건이 두 가지 이상일 때만 출처를 표시한다."""
    body = item.get("detail_text")
    if isinstance(body, str) and body.strip():
        return body
    facts = []
    for key, label in (("company", "기업"), ("location", "근무지"), ("deadline", "마감")):
        value = item.get(key)
        if isinstance(value, str) and value.strip() not in ("", "-", "미정", "정보 없음"):
            facts.append(f"{label} {value.strip()}")
    return "채용 목록 기준 · " + " · ".join(facts) if len(facts) >= 2 else None


def _saramin(item: dict) -> dict:
    return {
        "title": item.get("title"),
        "source": "saramin",
        "application_url": item.get("application_url"),
        "source_native_id": str(item.get("source_job_id")),
        "category": "job",
        "detail_url": item.get("detail_url"),
        "summary": saramin_summary(item),
        **_judge_job_period(item),
    }


def jobkorea_summary(title: str, body: str) -> str | None:
    """모집 업무와 조건이 드러난 본문 행을 우선해 짧게 발췌한다."""
    import re

    lines = []
    for line in body.splitlines():
        value = line.strip(" ·ㆍ-|•@*")
        if (
            10 <= len(value) <= 130
            and value != title
            and len(re.findall("[가-힣]", value)) >= len(value) * 0.45
            and not re.search(r"[가-힣]\d[가-힣]|[|]{2}|[가-힣] [a-z]{1,3} ", value)
        ):
            lines.append(value)
    preferred = [
        v
        for v in lines
        if re.search("업무|채용 인원|경력|담당|운영|기획|졸업|고용형태|설계|개발|자격증", v)
    ]
    parts = list(dict.fromkeys(preferred + lines))[:3]
    if parts:
        return " · ".join([title, *parts] if title else parts)[:350]
    return body.strip()[:300] or None


def _jobkorea(item: dict) -> dict:
    return {
        "title": item.get("title"),
        "source": "jobkorea",
        "source_native_id": str(item.get("source_job_id")),
        "category": "job",
        "detail_url": item.get("detail_url"),
        "application_url": item.get("application_url"),
        "summary": jobkorea_summary(item.get("title") or "", item.get("detail_text") or ""),
        **_judge_job_period(item),
    }


SOURCE_NORMALIZERS: dict[str, Callable[[dict], dict]] = {
    "bokjiro": _bokjiro,
    "youthcenter": _youthcenter,
    "linkareer": _linkareer,
    "allcon": _allcon,
    "campuspick": _campuspick,
    "data_go_kr": _data_go_kr,
    "linkareer_activity": _linkareer_activity,
    "campuspick_activity": _campuspick_activity,
    "allforyoung": _allforyoung,
    "saramin": _saramin,
    "jobkorea": _jobkorea,
    "applyhome": _applyhome,
    "lh_apply": _lh_apply,
}


def normalize_item(source: str, item: dict) -> dict | None:
    """source에 등록된 정규화 함수를 적용한다. 등록되지 않은 source면 None(스킵).

    정규화 함수가 채운 source_native_id를 이용해 opportunity_id(f"{source}:{source_native_id}")를
    여기서 중앙으로 한 번만 붙인다 — 소스별 정규화 함수 각각에 반복해서 넣지 않기 위함
    (`src/core/types/persistence/common_activity.py`의 `opportunity_id` 설명 참고).
    """
    normalizer = SOURCE_NORMALIZERS.get(source)
    if normalizer is None:
        return None
    normalized = normalizer(item)
    normalized["collected_content"] = collected_content(source, item)
    normalized.update(structured_fields(source, item, normalized["category"]))
    normalized["opportunity_id"] = f"{source}:{normalized['source_native_id']}"
    normalized.update(classify(normalized, item))
    return normalized
