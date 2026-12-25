"""공개 상세 주소만 한 번 조회한다. 차단·장애·다른 상세로의 이동은 판정하지 않는다."""

from collections.abc import Callable
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from src.collectors import http
from src.collectors.activity.allforyoung.allforyoung import DETAIL_URL_TMPL as YOUNG
from src.collectors.activity.campuspick.campuspick_activity import DETAIL_URL_TMPL as ACTIVITY
from src.collectors.contest.allcon.allcon import DETAIL_URL_TMPL as ALLCON
from src.collectors.contest.campuspick.campuspick import DETAIL_URL_TMPL as CONTEST
from src.collectors.contest.linkareer.linkareer import DETAIL_URL_TMPL as LINKAREER
from src.collectors.job.jobkorea.client import DETAIL_URL_TEMPLATE, HEADERS
from src.collectors.job.jobkorea.rsc import job_queries
from src.collectors.job.saramin.client import DETAIL_HEADERS, DETAIL_URL_TMPL
from src.collectors.linkareer_detail import parse_activity

SOURCES = {
    "linkareer": LINKAREER,
    "linkareer_activity": LINKAREER,
    "allcon": ALLCON,
    "jobkorea": DETAIL_URL_TEMPLATE.replace("{native_id}", "{id}"),
    "saramin": DETAIL_URL_TMPL.replace("{rec_idx}", "{id}"),
    "campuspick": CONTEST,
    "campuspick_activity": ACTIVITY,
    "allforyoung": YOUNG,
}
_HEADERS = {"jobkorea": HEADERS, "saramin": DETAIL_HEADERS}


def classify(source: str, native_id: str, status: int, location: str, html: str) -> str:
    """응답 하나로 공고의 상태를 정한다. 확실하지 않으면 `unknown`이다."""
    if status in (404, 410):
        return "gone"
    if status in (301, 302) and source in ("linkareer", "linkareer_activity") and location.strip():
        target = urljoin(LINKAREER.format(id=native_id), location)
        return "home" if target == "https://linkareer.com/" else "unknown"
    read = _PAGE_READERS.get(source)
    if status != 200 or read is None:
        return "unknown"
    return read(source, native_id, html)


def _read_jobkorea(source: str, native_id: str, html: str) -> str:
    try:
        return "live" if job_queries(html, native_id).get("JOBS") else "unknown"
    except (ValueError, TypeError, KeyError, AttributeError):
        return "unknown"


def _read_canonical(source: str, native_id: str, html: str) -> str:
    """사라진 공고에도 200을 주는 사이트는 대표 주소가 그 공고를 가리키는지로 가른다."""
    canonical = BeautifulSoup(html, "html.parser").select_one('link[rel="canonical"]')
    expected = _CANONICAL.get(source, SOURCES[source]).format(id=native_id)
    return "live" if canonical and canonical.get("href") == expected else "unknown"


def _read_allcon(source: str, native_id: str, html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    if soup.select_one("#contest_body"):
        return "live"
    failed = soup.title is not None and "오류안내" in soup.title.get_text()
    return "deleted" if failed and "게시물이 존재하지 않습니다" in soup.get_text() else "unknown"


def _read_linkareer(source: str, native_id: str, html: str) -> str:
    try:
        return "live" if parse_activity(html, native_id) else "unknown"
    except Exception:
        return "unknown"


#: 여는 주소와 대표 주소가 다른 사이트.
_CANONICAL = {"saramin": "https://www.saramin.co.kr/zf_user/jobs/view?rec_idx={id}"}

_PAGE_READERS: dict[str, Callable[[str, str, str], str]] = {
    "jobkorea": _read_jobkorea,
    "saramin": _read_canonical,
    "campuspick": _read_canonical,
    "campuspick_activity": _read_canonical,
    "allforyoung": _read_canonical,
    "allcon": _read_allcon,
    "linkareer": _read_linkareer,
    "linkareer_activity": _read_linkareer,
}


def probe(source: str, native_id: str) -> str:
    if source not in SOURCES or not native_id.isascii() or not native_id.isdigit():
        return "unknown"
    try:
        r = http.get(
            SOURCES[source].format(id=native_id),
            source=source,
            headers=_HEADERS.get(source, http.DEFAULT_HEADERS),
            follow_redirects=False,
        )
        return classify(source, native_id, r.status_code, r.headers.get("location", ""), r.text)
    except Exception:
        return "unknown"
