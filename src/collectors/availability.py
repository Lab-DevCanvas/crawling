"""공개 상세 주소만 한 번 조회한다. 차단·장애·다른 상세로의 이동은 판정하지 않는다."""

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
    if status in (404, 410):
        return "gone"
    if status in (301, 302) and source in ("linkareer", "linkareer_activity"):
        if (
            location.strip()
            and urljoin(LINKAREER.format(id=native_id), location) == "https://linkareer.com/"
        ):
            return "home"
    if status != 200:
        return "unknown"
    if source == "jobkorea":
        try:
            return "live" if job_queries(html, native_id).get("JOBS") else "unknown"
        except (ValueError, TypeError, KeyError, AttributeError):
            return "unknown"
    if source in ("saramin", "campuspick", "campuspick_activity", "allforyoung"):
        canonical = BeautifulSoup(html, "html.parser").select_one('link[rel="canonical"]')
        expected = (
            "https://www.saramin.co.kr/zf_user/jobs/view?rec_idx=" + native_id
            if source == "saramin"
            else SOURCES[source].format(id=native_id)
        )
        return "live" if canonical and canonical.get("href") == expected else "unknown"
    if source == "allcon":
        soup = BeautifulSoup(html, "html.parser")
        if soup.select_one("#contest_body"):
            return "live"
        if (
            soup.title
            and "오류안내" in soup.title.get_text()
            and "게시물이 존재하지 않습니다" in soup.get_text()
        ):
            return "deleted"
    elif source in ("linkareer", "linkareer_activity"):
        try:
            if parse_activity(html, native_id):
                return "live"
        except Exception:
            return "unknown"
    return "unknown"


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
