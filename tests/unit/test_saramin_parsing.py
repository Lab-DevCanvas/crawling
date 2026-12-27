"""
사람인 달력 API 파싱 회귀 테스트.

tests/fixtures/saramin_calendar.json(실제 응답 저장본)을 _parse_calendar()에 넣어 검증한다.
네트워크 호출 없음 — 응답이 필요한 시험은 가짜 응답을 쓴다.
"""

import json
import os

import httpx
import pytest

from src.collectors.job.saramin import client, parser
from src.shared.errors.collection import ItemDetailError

FIXTURE_PATH = os.path.join(os.path.dirname(__file__), "..", "fixtures", "saramin_calendar.json")


def _load_fixture() -> str:
    with open(FIXTURE_PATH, encoding="utf-8") as f:
        return f.read()


@pytest.mark.parametrize(
    ("body", "message"),
    [("<p>시스템 점검을 진행합니다</p>", "점검 중"), ("없음", "^HTTP 404 응답$")],
)
def test_maintenance_is_not_reported_as_a_missing_address(monkeypatch, body, message):
    """점검 중의 404를 그냥 404로 알리면 주소가 바뀐 것으로 읽혀 엉뚱한 코드를 고치게 된다."""
    monkeypatch.setattr(
        client.collector_http, "get", lambda *_a, **_k: httpx.Response(404, text=body)
    )
    with pytest.raises(RuntimeError, match=message):
        client.fetch_calendar_raw("202612")


def test_parse_calendar_extracts_open_jobs_for_date_key():
    raw_json = _load_fixture()
    results = parser.parse_calendar(raw_json, "20260801")

    assert len(results) > 0
    first = results[0]
    assert first["source"] == "saramin"
    assert first["source_job_id"] == "54416953"
    assert first["company"] == "(주)넥슨코리아"
    assert first["title"] == "[AI본부] AI 엔지니어 (인턴)"
    assert first["start_date"] == "2026-08-01"
    assert first["deadline"] == "2026-08-15"
    assert first["location"] == "경기 성남시 분당구"
    assert first["experience"] == "신입"
    assert first["detail_url"] == parser.build_detail_url(54416953)


def test_parse_calendar_only_includes_open_schedule_type():
    raw_json = _load_fixture()
    results = parser.parse_calendar(raw_json, "20260801")

    assert all(r["source_job_id"] for r in results)
    # rec_idx 중복 없음(달력에 CLOSE/ACCEPTANCE/APTITUDE가 섞여 있어도 OPEN만 남아야 함)
    ids = [r["source_job_id"] for r in results]
    assert len(ids) == len(set(ids))


def test_parse_calendar_excludes_job_that_also_closes_on_same_day():
    raw_json = json.dumps(
        {
            "success": True,
            "data": {
                "list": {
                    "20260903": [
                        {
                            "rec_idx": 1,
                            "schedule_type": "OPEN",
                            "opening_date": "20260903",
                            "closing_date": "20260903",
                            "company_nm": "당일 마감 회사",
                            "title": "당일 시작·마감 공고",
                        },
                        {
                            "rec_idx": 1,
                            "schedule_type": "CLOSE",
                            "opening_date": "20260903",
                            "closing_date": "20260903",
                            "company_nm": "당일 마감 회사",
                            "title": "당일 시작·마감 공고",
                        },
                        {
                            "rec_idx": 2,
                            "schedule_type": "OPEN",
                            "opening_date": "20260903",
                            "closing_date": "20260910",
                            "company_nm": "정상 회사",
                            "title": "정상 시작 공고",
                        },
                    ]
                }
            },
        }
    )

    results = parser.parse_calendar(raw_json, "20260903")

    assert [result["source_job_id"] for result in results] == ["2"]


def test_parse_calendar_returns_empty_for_unknown_date_key():
    raw_json = _load_fixture()
    assert parser.parse_calendar(raw_json, "19990101") == []


def test_parse_calendar_raises_on_invalid_json():
    import pytest

    with pytest.raises(RuntimeError):
        parser.parse_calendar("not json", "20260801")


DETAIL_FIXTURE_PATH = os.path.join(
    os.path.dirname(__file__), "..", "fixtures", "saramin_detail.html"
)


def _load_detail_fixture() -> str:
    with open(DETAIL_FIXTURE_PATH, encoding="utf-8") as f:
        return f.read()


def test_the_company_address_comes_off_the_real_detail_page():
    """실제 저장본으로 본다 — 사람인은 메타 설명 한 줄에 `홈페이지:<주소>`를 적는다."""
    assert parser.parse_homepage_url(_load_detail_fixture()) == "https://www.kakaogames.com"


def test_a_posting_without_an_address_gives_nothing():
    """없는 것을 사람인 주소로 메우면 그 필드는 '원문'을 뜻하지 못한다."""
    html = '<meta name="description" content="(주)무홈페이지, 경력:신입, 마감일:2026-12-18" >'

    assert parser.parse_homepage_url(html) is None


def test_a_page_without_the_meta_line_gives_nothing():
    """구조가 바뀌면 조용히 틀린 값을 만들지 말고 비운다 — 빈 값은 백필이 다시 집어 간다."""
    assert parser.parse_homepage_url("<html><head></head></html>") is None


def test_a_path_under_the_company_domain_is_kept():
    """공고와 더 가까운 주소를 사이트가 줄 때가 있다 — 도메인만 남기지 않는다."""
    html = '<meta name="description" content="회사, 홈페이지:jpg.josunhotel.com/main.do" >'

    assert parser.parse_homepage_url(html) == "https://jpg.josunhotel.com/main.do"


def test_the_aggregator_itself_is_not_an_origin_address():
    """사람인이 자기 주소를 적는 경우가 있다. 그것을 원문으로 저장하면 뜻이 뒤집힌다."""
    html = '<meta name="description" content="회사, 홈페이지:www.saramin.co.kr/recruit" >'

    assert parser.parse_homepage_url(html) is None


def test_text_that_is_not_an_address_is_refused():
    html = '<meta name="description" content="회사, 홈페이지:추후 공지, 마감일:2026-12-18" >'

    assert parser.parse_homepage_url(html) is None


@pytest.fixture
def application_html():
    from pathlib import Path

    return (Path(__file__).parents[1] / "fixtures/saramin_application.html").read_text(
        encoding="utf-8"
    )


def test_application_url_is_separate_from_company_homepage(application_html):
    assert parser.parse_application_url(application_html, "55808166") == "http://dream.kolon.com/"
    assert parser.parse_homepage_url(application_html) == "https://www.kolonls.co.kr"


@pytest.mark.parametrize(
    "value",
    [
        "",
        "/job-search/render-homepage",
        "javascript:alert(1)",
        "https://saramin.co.kr/apply",
        "https://m.saramin.co.kr/apply",
        "https://user:pass@example.com",
    ],
)
def test_invalid_application_destination_fails(application_html, value):
    with pytest.raises(ItemDetailError):
        parser.parse_application_url(
            application_html.replace("http://dream.kolon.com/", value), "55808166"
        )


def test_missing_method_and_wrong_identity_are_not_confirmed_absence(application_html):
    with pytest.raises(ValueError):
        parser.parse_application_url("<html></html>", "55808166")
    with pytest.raises(ValueError):
        parser.parse_application_url(application_html, "123")
    with pytest.raises(ValueError):
        parser.parse_application_url(application_html.replace("접수방법", "지원방법"), "55808166")
    with pytest.raises(ValueError):
        parser.parse_application_url(
            application_html.replace('data-rec_idx="55808166"', 'data-rec_idx="123"'), "55808166"
        )


def test_no_homepage_and_recommended_job_are_ignored(application_html):
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(application_html, "lxml")
    link = soup.select_one("a.sri_link_homepage_apply")
    link.replace_with("사람인 입사지원")
    soup.append(link)
    assert parser.parse_application_url(str(soup), "55808166") is None


def test_ambiguous_and_missing_homepage_link_fail(application_html):
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(application_html, "lxml")
    link = soup.select_one("a.sri_link_homepage_apply")
    link["class"] = "changed"
    with pytest.raises(ItemDetailError):
        parser.parse_application_url(str(soup), "55808166")
    link["class"] = "sri_link_homepage_apply"
    from copy import copy

    other = copy(link)
    other["data-href"] = "https://example.com/other"
    link.parent.append(other)
    with pytest.raises(ItemDetailError):
        parser.parse_application_url(str(soup), "55808166")


def test_saramin_collector_and_backfill_use_mobile_detail(monkeypatch, application_html):
    from unittest.mock import Mock

    from scripts import backfill_saramin_application_urls as cli
    from src.collectors.job.saramin import client
    from src.collectors.job.saramin.collector import SaraminCollector

    get = Mock(return_value=Mock(text=application_html))
    monkeypatch.setattr(client.collector_http, "get_detail", get)
    detail = SaraminCollector()._fetch_detail({"source_job_id": "55808166"})
    assert detail["application_url"] == "http://dream.kolon.com/"
    assert (
        get.call_args_list[0].args[0] == "https://m.saramin.co.kr/job-search/view?rec_idx=55808166"
    )
    assert get.call_args_list[1].args[0] == client.BODY_URL_TMPL.format(rec_idx="55808166")
    assert cli.fetch_application_url("55808166") == detail["application_url"]
    with pytest.raises(ValueError):
        cli.fetch_application_url("../bad")


def test_saramin_backfill_does_not_touch_jobkorea():
    import mongomock

    from src.core.services.collection.application_url_backfill import backfill_application_urls
    from src.core.services.collection.schema_mapping import normalize_item
    from src.infra.repositories.activity_repository import ActivityRepository
    from src.infra.repositories.raw_repository import RawRepository

    db = mongomock.MongoClient().db
    raw = RawRepository(db, "saramin")
    activities = ActivityRepository(db)
    item = {"source": "saramin", "source_job_id": "123", "title": "공고"}
    raw.upsert_one(item)
    activities.upsert_one(normalize_item("saramin", item))
    activities.upsert_one(normalize_item("jobkorea", {**item, "source": "jobkorea"}))
    result = backfill_application_urls(
        raw,
        activities,
        lambda _: "https://example.com/apply",
        source="saramin",
        today="2026-12-11",
        include_expired=False,
        after="",
        limit=10,
        delay=0,
        dry_run=False,
        report=lambda _: None,
    )
    assert result["filled"] == 1
    assert (
        db.common_activities.find_one({"source": "saramin"})["application_url"]
        == "https://example.com/apply"
    )
    assert not db.common_activities.find_one({"source": "jobkorea"}).get("application_url")


def test_saramin_cli_preview_failure_and_validation(monkeypatch, capsys):
    from unittest.mock import Mock

    import mongomock

    from scripts import backfill_saramin_application_urls as cli

    db = mongomock.MongoClient().db
    db.raw_saramin.insert_one({"source_native_id": "123", "source_job_id": "123"})
    db.common_activities.insert_one({"source": "saramin", "source_native_id": "123"})
    monkeypatch.setattr(cli, "load_env_file", lambda: None)
    monkeypatch.setattr(cli, "get_batch_db", lambda: db)
    monkeypatch.setattr(cli, "fetch_application_url", lambda _: "https://example.com")
    assert cli.main(["--dry-run", "--limit", "1", "--delay", "0"]) == 0
    assert '"dry_run": true' in capsys.readouterr().out
    monkeypatch.setattr(cli, "fetch_application_url", Mock(side_effect=RuntimeError))
    assert cli.main(["--limit", "1", "--delay", "0"]) == 1
    for args in [["--limit", "0"], ["--delay", "-1"], ["--delay", "nan"]]:
        with pytest.raises(SystemExit):
            cli.main(args)


def test_saramin_tenant_recruitment_root(application_html):
    url = "https://hyundai-specialsteel-pohang.saramin.co.kr"
    html = application_html.replace("http://dream.kolon.com/", url)
    assert parser.parse_application_url(html, "55808166") == url
    for other in [
        "https://www.saramin.co.kr/",
        "https://m.saramin.co.kr",
        url + "/login",
        url + "?redirect=x",
        url + "/service/other-company/1/apply",
        url + "/service/hyundai-specialsteel-pohang/../login",
        "http://hyundai-specialsteel-pohang.saramin.co.kr",
        "https://www.saramin.co.kr/service/www/1",
    ]:
        with pytest.raises(ItemDetailError):
            parser.parse_application_url(html.replace(url, other), "55808166")


def test_saramin_tenant_application_page(application_html):
    """채용관은 첫 화면이 아니라 그 기업의 지원 화면을 바로 가리키기도 한다."""
    url = "https://koenergy.saramin.co.kr/service/koenergy/4044/applicant/apply/index.asp"
    html = application_html.replace("http://dream.kolon.com/", url)
    assert parser.parse_application_url(html, "55808166") == url
