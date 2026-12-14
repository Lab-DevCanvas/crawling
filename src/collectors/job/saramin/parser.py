"""
사람인 채용달력 API 응답의 **순수 파싱** — 네트워크 호출 없음.

역할/범위: 원본 JSON 문자열만 받아 결과 목록을 돌려주므로 fixture(`tests/fixtures/
saramin_calendar.json`)로 회귀 테스트할 수 있다. 네트워크 호출은 `client.py`, 호출 순서는
`collector.py`가 맡는다.

API 응답 구조:
    {
      "success": true,
      "data": {"list": {"YYYYMMDD": [
          {"rec_idx": 54737710, "company_nm": "회사명", "title": "공고제목",
           "opening_date": "20260813", "closing_date": "20260912",
           "schedule_type": "OPEN",            ← OPEN = 시작 공고
           "meta_tag": "서울 종로구 · 신입", "how_to_apply": "homepage", ...}
      ]}}
    }

사람인 달력 특이사항:
    - 한 날짜 키에 OPEN(시작)·CLOSE(마감)·ACCEPTANCE(합격발표)·APTITUDE(인적성)가 모두 섞여 있다.
      "오늘 시작"은 schedule_type == "OPEN"인 것만이다.
    - 같은 공고가 같은 날 OPEN과 CLOSE로 함께 오면 사람인 화면은 마감 하나로만 표시한다 —
      화면과 결과를 맞추기 위해 이런 공고의 OPEN 이벤트는 제외한다.
    - API가 이미 공고 단위로 항목을 주므로 한 회사의 다중 공고도 별도 항목으로 들어온다.
"""

from __future__ import annotations

import json
import re

from bs4 import BeautifulSoup

from src.collectors.contest.detail_text import paragraph_text
from urllib.parse import urlsplit

# 상세페이지 링크 형식(달력에서 유입된 트래픽임을 표시하는 t_category 포함).
DETAIL_URL_TMPL = (
    "https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx={rec_idx}&t_category=public_calendar"
)


def fmt_date(d: str) -> str | None:
    """YYYYMMDD → YYYY-MM-DD. 형식이 다르면 원본을 그대로(빈 값이면 None) 돌려준다."""
    if d and len(d) == 8 and d.isdigit():
        return f"{d[:4]}-{d[4:6]}-{d[6:8]}"
    return d or None


def parse_meta_tag(meta_tag: str) -> tuple:
    """meta_tag 한 줄에서 (지역, 경력)을 분리한다.

    예: "서울 종로구 · 신입"                    → ("서울 종로구", "신입")
        "경기 성남시 분당구 · 신입 · 고졸↑"      → ("경기 성남시 분당구", "신입")
        "서울 강북구 · 자녀학자금 · 신입·경력"    → ("서울 강북구", "신입·경력")
    첫 조각이 지역이고, 그 뒤 조각 중 "신입"/"경력"이 들어간 첫 조각이 경력이다.
    """
    if not meta_tag:
        return None, None
    parts = [p.strip() for p in re.split(r"\s*·\s*", meta_tag)]
    location = parts[0] if parts else None
    experience = None
    for part in parts[1:]:
        if re.search(r"신입|경력", part):
            experience = part
            break
    return location, experience


def build_detail_url(rec_idx) -> str | None:
    """공고 번호로 사람인 상세페이지 링크를 만든다."""
    if not rec_idx:
        return None
    return DETAIL_URL_TMPL.format(rec_idx=rec_idx)


def _load_day_jobs(raw_json: str, date_key: str) -> list[dict]:
    """응답 JSON에서 date_key 날짜의 일정 목록만 꺼낸다. 응답 자체가 오류면 RuntimeError."""
    try:
        data = json.loads(raw_json)
    except Exception as e:
        raise RuntimeError(f"JSON 파싱 실패: {e}") from e

    if not data.get("success"):
        err_msg = (data.get("error") or {}).get("message", "알 수 없는 오류")
        raise RuntimeError(f"API 오류: {err_msg}")

    job_list_by_date: dict = (data.get("data") or {}).get("list") or {}
    if not job_list_by_date:
        raise RuntimeError("응답에 'data.list' 없음 또는 빈 값 (응답 구조 변경 의심)")

    print(f"[Saramin] 달력 로드 완료: {len(job_list_by_date)}개 날짜 키")
    return job_list_by_date.get(date_key) or []


def _closing_job_ids(day_jobs: list[dict]) -> set[str]:
    """같은 날 마감(CLOSE) 일정도 함께 있는 공고 번호 집합 — 이들의 OPEN 이벤트는 제외 대상이다."""
    return {
        str(job.get("rec_idx"))
        for job in day_jobs
        if (job.get("schedule_type") or "").upper() == "CLOSE" and job.get("rec_idx")
    }


def _to_item(job: dict) -> dict:
    """API 항목 하나를 raw 저장 형식으로 옮긴다."""
    rec_idx = job.get("rec_idx")
    location, experience = parse_meta_tag(job.get("meta_tag") or "")
    return {
        "source": "saramin",
        "source_job_id": str(rec_idx) if rec_idx else None,
        "company": job.get("company_nm") or None,
        "title": job.get("title") or None,
        "start_date": fmt_date(job.get("opening_date", "")),
        "deadline": fmt_date(job.get("closing_date", "")),
        "detail_url": build_detail_url(rec_idx),
        "location": location,
        "experience": experience,
        "employment_type": None,  # 달력 API 응답에 없음
        "job_category": [],  # 달력 API 응답에 없음
    }


def parse_calendar(raw_json: str, date_key: str) -> list[dict]:
    """달력 API 원본 JSON에서 date_key(YYYYMMDD)에 시작(OPEN)하는 공고 목록을 추출한다.

    같은 날 마감되는 공고와 중복 공고 번호는 제외한다(위 모듈 docstring "특이사항" 참고).
    """
    day_jobs = _load_day_jobs(raw_json, date_key)
    if not day_jobs:
        print(f"[Saramin] INFO: {date_key} 날짜 데이터 없음")
        return []

    closing_ids = _closing_job_ids(day_jobs)

    results: list[dict] = []
    seen: set[str] = set()
    for job in day_jobs:
        if (job.get("schedule_type") or "").upper() != "OPEN":
            continue  # 마감/합격발표/인적성 제외

        rec_idx = job.get("rec_idx")
        key = str(rec_idx) if rec_idx else None

        if key and key in closing_ids:
            continue

        # 중복 제거 — 공고 번호가 있으면 그것으로, 없으면 상세 링크로.
        dedup_key = key or build_detail_url(rec_idx)
        if dedup_key:
            if dedup_key in seen:
                continue
            seen.add(dedup_key)

        results.append(_to_item(job))

    return results


# 상세 페이지의 메타 설명에 실리는 기업 주소. 사람인은 이 줄에 `홈페이지:<주소>`를 적는다.
# 예: `(주)카카오게임즈, [신입] ... , 마감일:2026-12-18, 홈페이지:www.kakaogames.com`
_META_DESCRIPTION = re.compile(r'<meta\s+name="description"\s+content="([^"]*)"', re.I)
_HOMEPAGE_IN_DESCRIPTION = re.compile(r"홈페이지\s*:\s*([^\",]+)")

#: 기업 주소로 받아들이지 않는 호스트 — 사람인 자신과 그 계열 주소다. 이것을 걸러내지 않으면
#: "원문 주소"라는 이름으로 집계 사이트 주소를 저장하게 된다.
_AGGREGATOR_HOSTS = ("saramin.co.kr", "saraminimage.co.kr", "saramin-team.kr")


def parse_homepage_url(html: str) -> str | None:
    """상세 페이지 HTML에서 **기업 자체 주소**를 뽑는다. 없으면 None.

    없을 때 None인 것이 중요하다 — 사람인 상세 주소로 메우지 않는다. 메우면 그 필드는 "원문"을
    뜻하지 못하고, 읽는 쪽이 기업 공고와 집계 페이지를 가릴 수 없다.
    """
    description = _META_DESCRIPTION.search(html)
    if description is None:
        return None
    found = _HOMEPAGE_IN_DESCRIPTION.search(description.group(1))
    if found is None:
        return None
    return _absolute(found.group(1).strip())


#: 본문 자리. `client.BODY_URL_TMPL`이 주는 문서에서 이 요소 안이 상세요강이다.
_BODY_SELECTOR = ".user_content"

#: 본문 이미지로 세지 않는 주소. 머리글 틀·아이콘·꾸밈은 본문이 아니다.
_CHROME_IMAGE = re.compile(r"/template/|icon|logo|btn|spr_|sprite|blank|bullet", re.I)

#: 이 아래면 본문을 글자로 전하지 않는 것으로 본다. 사람인 본문 자리에는 글자가 없어도 "지원"
#: 같은 짧은 라벨이 남는다 — 그것을 본문으로 저장하면 요약이 있는 것처럼 보이는데 아무 내용이
#: 없다. 2026-12-12 측정에서 글자 본문은 중위 529자였고 이미지뿐인 쪽은 한 자릿수였다.
_MIN_BODY_CHARS = 200


def _absolute_image(src: str) -> str:
    """본문 이미지 주소를 절대 주소로 만든다.

    상대 주소를 그대로 저장하면 저장된 값만 가진 쪽에서는 아무것도 열 수 없다 — 어느 사이트의
    `/a/b.jpg`인지가 그 값 안에 없다."""
    if src.startswith("//"):
        return f"https:{src}"
    if src.startswith("/"):
        return f"https://www.saramin.co.kr{src}"
    return src


def parse_body(html: str) -> dict[str, object]:
    """본문 문서에서 **글자 본문과 본문 이미지 주소**를 뽑는다.

    둘을 함께 돌려주는 이유: 사람인 공고의 다섯 중 하나는 본문이 그림 한 장이다(2026-12-12에
    100건을 재 보니 17건). 그때 글자만 찾으면 결과가 비는데, 본문이 **없는** 것이 아니라
    **글자가 아닌** 것이므로 읽는 쪽이 두 경우를 가릴 수 있어야 한다.

    `detail_text`는 글자가 충분할 때만 채운다 — 모자라면 `None`이다. 짧은 라벨을 본문으로
    저장하면 요약이 있는 것처럼 보이는데 아무 내용이 없다.
    """
    soup = BeautifulSoup(html, "html.parser")
    body = soup.select_one(_BODY_SELECTOR) or soup
    images = [
        _absolute_image(src)
        for element in body.select("img[src]")
        if (src := str(element.get("src") or "").strip())
        and not _CHROME_IMAGE.search(src)
    ]
    text = paragraph_text(body)
    if text is not None and len(text) < _MIN_BODY_CHARS:
        text = None
    return {"detail_text": text, "body_image_urls": images}


def _absolute(address: str) -> str | None:
    """`www.example.com` 꼴에 스킴을 붙인다. 주소로 볼 수 없으면 None."""
    if not address or " " in address:
        return None
    candidate = address if "://" in address else f"https://{address}"
    parts = urlsplit(candidate)
    if parts.scheme not in ("http", "https") or "." not in parts.netloc:
        return None
    if any(parts.netloc.endswith(host) for host in _AGGREGATOR_HOSTS):
        return None
    return candidate
