"""단일 포스터 미리보기, 비용 중복 방지와 기존 조건 보존을 검증한다."""

import hashlib
import sys
from unittest.mock import Mock

import mongomock
import pytest

from scripts import backfill_saramin_ocr as cli
from src.infra import vision_ocr as vision
from src.infra.repositories.raw_repository import RawRepository


def test_poster(monkeypatch, tmp_path):
    db = mongomock.MongoClient().ocr
    raw = RawRepository(db, "saramin")
    raw.upsert_one(
        {
            "source_job_id": "123",
            "source": "saramin",
            "title": "채용",
            "body_image_urls": ["poster"],
        }
    )
    facts = [{"key": "company", "label": "기업", "value": "기존"}]
    db.common_activities.insert_one(
        {
            "source": "saramin",
            "source_native_id": "123",
            "collected_content": {"description": None, "facts": facts},
        }
    )
    monkeypatch.setattr(cli, "get_batch_db", lambda: db)
    monkeypatch.setattr(cli, "load_env_file", lambda: None)
    monkeypatch.setattr(cli.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(cli, "download_poster", lambda url: b"image")
    engine = Mock()
    engine.recognize.return_value = "신입 채용"
    monkeypatch.setattr(cli, "VisionOCR", lambda: engine)
    monkeypatch.setattr(sys, "argv", ["ocr", "123", "--preview"])
    cli.main()
    cli.main()
    assert not raw.find_by_native_id("123").get("detail_text")
    with pytest.raises(ValueError):
        raw.fill_missing_details("123", {"detail_text": "다른 본문"}, expected_images=["changed"])
    monkeypatch.setattr(sys, "argv", ["ocr", "123", "--apply", "bad"])
    with pytest.raises(ValueError):
        cli.main()
    sys.argv[-1] = hashlib.sha256(b"image\0" + "신입 채용".encode()).hexdigest()
    cli.main()
    cli.main()
    engine.recognize.assert_called_once()
    assert db.common_activities.find_one()["summary"] == "신입 채용"
    db.common_activities.update_one({}, {"$set": {"summary": "정제 요약"}})
    cli.main()
    assert db.common_activities.find_one()["summary"] == "정제 요약"
    assert db.common_activities.find_one()["collected_content"] == {
        "facts": facts,
        "description": "신입 채용",
    }


def test_vision(monkeypatch):
    monkeypatch.setattr(
        vision,
        "get_settings",
        lambda: Mock(
            google_vision_api_key="",
            google_cloud_project="project",
            google_vision_base_url="https://example.org/v1",
        ),
    )
    monkeypatch.setattr(vision.google.auth, "default", lambda **kw: (Mock(token="token"), None))
    post = Mock()
    monkeypatch.setattr(vision.httpx, "post", post)
    post.return_value.json.return_value = {"responses": [{"fullTextAnnotation": {"text": "서울"}}]}
    assert vision.VisionOCR().recognize(b"x") == "서울"
    assert post.call_args.kwargs["json"]["requests"][0]["features"] == [
        {"type": "DOCUMENT_TEXT_DETECTION"}
    ]
    post.return_value.json.return_value = {"responses": [{"error": {}}]}
    with pytest.raises(ValueError):
        vision.VisionOCR().recognize(b"x")
    with pytest.raises(ValueError):
        vision.download_poster("https://example.org/image")


def test_monthly_cap_and_cache():
    from src.infra.repositories.poster_repository import BudgetedOCR

    db = mongomock.MongoClient().db
    engine = Mock()
    engine.recognize.return_value = "본문"
    capped = BudgetedOCR(db, engine, 1, priority=True)
    assert capped.recognize(b"1") == capped.recognize(b"1") == "본문"
    with pytest.raises(ValueError, match="한도"):
        capped.recognize(b"2")
    with pytest.raises(ValueError, match="처리 중"):
        capped.recognize(b"2")
    engine.recognize.assert_called_once()


def test_frame_and_ocr():
    from bs4 import BeautifulSoup

    from src.collectors.job.jobkorea.parser import description_frame
    from src.core.services.collection.poster import PosterEnricher

    soup = BeautifulSoup(
        '<img src="https://logo"><iframe data-sentry-component="PositionDescriptionFrame"></iframe>',
        "lxml",
    )
    soup.iframe["srcdoc"] = (
        '<body><script>skip</script>본문<img src="https://example.org/1"></body>'
    )
    text, urls = description_frame(soup)
    assert (text, urls) == ("본문", ["https://example.org/1"])
    engine = Mock()
    engine.recognize.side_effect = ["채용공고" * 30, ValueError()]
    items = [
        {"body_image_urls": urls},
        {"body_image_urls": urls, "detail_text": "원문"},
        {"body_image_urls": urls},
    ]
    worker = PosterEnricher(lambda url: b"img", engine)
    worker.enrich("other", items)
    worker.enrich("jobkorea", items)
    assert items[0]["detail_text"] == "채용공고" * 30
    assert items[1]["detail_text"] == "원문"
    assert "detail_text" not in items[2]


def test_download(monkeypatch):
    from unittest.mock import MagicMock

    stream = MagicMock()
    response = stream.return_value.__enter__.return_value
    monkeypatch.setattr(vision.httpx, "stream", stream)
    url = "https://imgraph.jobkorea.co.kr/images/a.png"
    response.iter_bytes.return_value = [b"\x89PNG\r\n\x1a\n"]
    assert vision.download_poster(url).startswith(b"\x89PNG")
    assert vision.download_poster("https://www.lsmecapion.com/data/editor/2612/post_1.png")
    with pytest.raises(ValueError):
        vision.download_poster("https://www.lsmecapion.com/data/editor/2612/../x.png")
    response.iter_bytes.return_value = [b"html"]
    with pytest.raises(ValueError):
        vision.download_poster(url)


def test_restricted_key(monkeypatch):
    settings = Mock(
        google_vision_api_key="test-only", google_vision_base_url="https://vision.googleapis.com/v1"
    )
    monkeypatch.setattr(vision, "get_settings", lambda: settings)
    post = Mock()
    post.return_value.json.return_value = {"responses": [{"fullTextAnnotation": {"text": "채용"}}]}
    monkeypatch.setattr(vision.httpx, "post", post)
    assert vision.VisionOCR().recognize(b"x") == "채용"
    assert post.call_args.kwargs["headers"] == {"X-Goog-Api-Key": "test-only"}
    assert "test-only" not in post.call_args.args[0]
    settings.google_vision_base_url = "https://example.org"
    with pytest.raises(ValueError):
        vision.VisionOCR().recognize(b"x")
    post.assert_called_once()


@pytest.mark.parametrize(
    ("text", "mode"),
    [
        ("진 행 방 식\n온 라 인", "ONLINE"),
        ("온라인 라이브", "ONLINE"),
        ("온오프라인 하이브리드 워크샵", "HYBRID"),
        ("교육장소 서울시 마포구 신촌로 12 교육학원", "OFFLINE"),
        ("교육 장소\n본관 3층 강의실", "OFFLINE"),
        ("활동 방식 | 온 · 오 프 라 인 병행", "HYBRID"),
        ("진행방식\n온라인 접수", None),
        ("교육 장소\n온라인 강의 수료증", None),
        ("신청 방법\n온라인\n오리엔테이션 온라인 필수", None),
        ("교육 장소\n서울시 마포구", None),
        ("진행 방식\n비대면 심사", None),
        ("활동 방식\n온라인\n교육 방식\n오프라인", None),
        ("진행 방식\n온라인 또는 오프라인", None),
        ("활동 방식: 비대면\n오프라인 특강", "ONLINE"),
    ],
)
def test_poster_mode_through_collection(text, mode):
    from src.core.services.collection.collected_content import collected_content
    from src.core.services.collection.poster import PosterEnricher

    engine = Mock()
    body = "포스터 공고 안내문" * 10 + "\n" + text
    engine.recognize.return_value = body
    item = {"body_image_urls": ["poster", "poster"]}
    PosterEnricher(lambda url: b"image", engine).enrich("linkareer_activity", [item])
    engine.recognize.assert_called_once()
    result = collected_content("linkareer_activity", item)
    assert result and result["description"] == body
    assert result.get("activity_mode") == mode


def test_priority_budget_and_cache():
    from src.collectors.period import today_kst
    from src.infra.repositories.poster_repository import BudgetedOCR

    db = mongomock.MongoClient().db
    engine = Mock()
    engine.recognize.return_value = "본문"
    jobs = BudgetedOCR(db, engine, 800)
    events = BudgetedOCR(db, engine, 800, priority=True)
    month = today_kst().strftime("budget-%Y-%m")
    db.poster_ocr.insert_one({"_id": month, "used": 199})
    jobs.recognize(b"a")
    with pytest.raises(ValueError, match="한도"):
        jobs.recognize(b"b")
    assert events.recognize(b"b") == "본문"
    assert jobs.recognize(b"b") == "본문"
    assert db.poster_ocr.find_one({"_id": month}) == {
        "_id": month,
        "used": 201,
        "standard_used": 200,
    }
    db.poster_ocr.update_one({"_id": month}, {"$set": {"used": 799}})
    events.recognize(b"c")
    with pytest.raises(ValueError, match="한도"):
        events.recognize(b"d")
    assert engine.recognize.call_count == 3


def test_priority_routing():
    from src.core.services.collection.collected_content import collected_content
    from src.core.services.collection.poster import PosterEnricher

    jobs, events = Mock(), Mock()
    events.recognize.return_value = "참여 방식: 오프라인"
    worker = PosterEnricher(lambda url: b"img", jobs, priority_engine=events)
    known = {"detail_text": "진행 방식: 온라인", "body_image_urls": ["url"]}
    unknown = {"detail_text": "상세 공고", "body_image_urls": ["url"]}
    worker.enrich("linkareer", [known, unknown])
    worker.enrich("saramin", [dict(known)])
    jobs.recognize.assert_not_called()
    events.recognize.assert_called_once()
    assert collected_content("linkareer", unknown)["activity_mode"] == "OFFLINE"
    assert collected_content("linkareer", known)["activity_mode"] == "ONLINE"


def test_regular_poster_filter(monkeypatch):
    from io import BytesIO

    from PIL import Image

    from src.core.services.collection.poster import PosterEnricher

    def png(size):
        out = BytesIO()
        Image.new("RGB", size).save(out, "PNG")
        return out.getvalue()

    download = Mock(side_effect=[png((100, 100)), png((1200, 200)), png((400, 900))])
    monkeypatch.setattr(vision, "download_poster", download)
    engine = Mock()
    engine.recognize.return_value = "교육방식: 온라인"
    item = {"detail_text": "안내", "body_image_urls": ["site-logo.png", "small", "wide", "poster"]}
    PosterEnricher(vision.poster_candidate, engine).enrich("linkareer", [item])
    assert download.call_count == 3
    engine.recognize.assert_called_once()
    assert item["poster_activity_mode"] == "ONLINE"


def test_poster_supplies_missing_region_and_preserves_text():
    from src.core.services.collection.collected_content import collected_content
    from src.core.services.collection.poster import PosterEnricher

    engine = Mock()
    engine.recognize.return_value = "교육 장소: 부산 해운대구 센텀로 123"
    item = {"detail_text": "교육 안내", "body_image_urls": ["poster"]}
    PosterEnricher(lambda url: b"img", engine).enrich("linkareer_activity", [item])
    result = collected_content("linkareer_activity", item)
    assert result["activity_regions"] == ["BUSAN"]
    assert result["activity_mode"] == "OFFLINE"
    assert result["description"] == "교육 안내"


def test_recollection_only_reuses_same_saramin_poster():
    from src.core.services.collection.crawl_runner import _reuse_poster_text
    from src.infra.crawl_storage import MongoCrawlStorage

    db = mongomock.MongoClient().ocr
    storage = MongoCrawlStorage(db)
    item = {"source_job_id": "123", "title": "모집", "body_image_urls": ["a", "b"]}
    storage.store_raw_items("saramin", [{**item, "detail_text": "기존 본문"}])
    changed = [
        {**item, "title": "다른 직무"},
        {**item, "body_image_urls": ["b", "a"]},
        {**item, "detail_text": "신규"},
        {**item, "source_job_id": "234"},
    ]
    assert _reuse_poster_text(storage, [item, *changed]) == [
        {**item, "detail_text": "기존 본문"},
        *changed,
    ]
    assert "detail_text" not in item


@pytest.mark.parametrize(
    "source", ["saramin", "jobkorea", "linkareer", "linkareer_activity", "allforyoung"]
)
def test_collectors_use_local_ocr_after_quota(monkeypatch, source):
    from scripts import run_collectors
    from src.collectors.period import today_kst
    from src.infra.local_ocr import TesseractOCR

    db = mongomock.MongoClient().db
    month = today_kst().strftime("budget-%Y-%m")
    used = 1 if source in ("saramin", "jobkorea") else 4
    budget = {"_id": month, "used": used, "standard_used": 1}
    db.poster_ocr.insert_one(budget.copy())
    cloud, local = Mock(), Mock(return_value="신입 사원 모집 공고입니다. " * 10)
    monkeypatch.setattr(run_collectors, "get_settings", lambda: Mock(poster_ocr_monthly_limit=4))
    monkeypatch.setattr(run_collectors, "get_batch_db", lambda: db)
    monkeypatch.setattr(vision, "poster_candidate", lambda url, **kwargs: b"poster")
    monkeypatch.setattr(vision.VisionOCR, "recognize", cloud)
    monkeypatch.setattr(TesseractOCR, "recognize", local)
    posters = run_collectors._poster_options(source)["posters"]
    items = [{"body_image_urls": ["a"]}, {"body_image_urls": ["b"]}]
    posters.enrich(source, items)
    field = "description" if source == "allforyoung" else "detail_text"
    assert all(item[field] == local.return_value.strip() for item in items)
    local.assert_called_once()
    cloud.assert_not_called()
    assert db.poster_ocr.find_one({"_id": month}) == budget
    assert db.poster_ocr.count_documents({"provider": "tesseract"}) == 1


def test_local_failure_retries_and_cloud_resumes(monkeypatch):
    from datetime import date

    import src.infra.repositories.poster_repository as module
    from src.infra.repositories.poster_repository import BudgetedOCR

    db = mongomock.MongoClient().db
    cloud, local = Mock(), Mock()
    cloud.recognize.return_value = "원격"
    local.recognize.side_effect = [TimeoutError(), "", "로컬"]
    engine = BudgetedOCR(db, cloud, 1, fallback=local)
    monkeypatch.setattr(module, "today_kst", lambda: date(2026, 12, 31))
    assert engine.recognize(b"first") == "원격"
    with pytest.raises(TimeoutError):
        engine.recognize(b"second")
    with pytest.raises(ValueError):
        engine.recognize(b"second")
    assert engine.recognize(b"second") == "로컬"
    monkeypatch.setattr(module, "today_kst", lambda: date(2027, 1, 1))
    assert engine.recognize(b"third") == "원격"
    assert engine.recognize(b"second") == "로컬"
    assert cloud.recognize.call_count == 2


def test_local_ocr_slices_transparent_posters(monkeypatch):
    from io import BytesIO

    from PIL import Image

    from src.infra import local_ocr

    data = BytesIO()
    Image.new("RGBA", (200, 2500)).save(data, format="PNG")
    run = Mock(return_value=Mock(stdout="| ~ ! A\n모집     안내".encode()))
    monkeypatch.setattr(local_ocr.subprocess, "run", run)
    assert local_ocr.TesseractOCR().recognize(data.getvalue()) == "모집 안내\n모집 안내"
    assert run.call_count == 2
    assert run.call_args.kwargs["timeout"] <= 60
    assert run.call_args.kwargs["input"].endswith(b"\xff" * 100)
    tall = BytesIO()
    Image.new("L", (200, 8400)).save(tall, format="PNG")
    assert local_ocr.TesseractOCR().recognize(tall.getvalue()).count("모집") == 5
    assert 60 < run.call_args.kwargs["timeout"] <= 150
    wide = BytesIO()
    Image.new("L", (2940, 6610)).save(wide, format="JPEG")
    assert local_ocr.TesseractOCR().recognize(wide.getvalue()).count("모집") == 2
    run.return_value.stdout = b""
    with pytest.raises(ValueError):
        local_ocr.TesseractOCR().recognize(data.getvalue())


def test_saramin_quota_fallback_reaches_summary_and_reuses_text(monkeypatch):
    from scripts import run_collectors
    from src.collectors.period import today_kst
    from src.core.services.collection.crawl_runner import store_collector_result
    from src.infra.crawl_storage import MongoCrawlStorage
    from src.infra.local_ocr import TesseractOCR

    db = mongomock.MongoClient().db
    db.poster_ocr.insert_one({"_id": today_kst().strftime("budget-%Y-%m"), "used": 1})
    monkeypatch.setattr(run_collectors, "get_settings", lambda: Mock(poster_ocr_monthly_limit=1))
    monkeypatch.setattr(run_collectors, "get_batch_db", lambda: db)
    monkeypatch.setattr(vision, "poster_candidate", lambda url, **kwargs: url.encode())
    local = Mock(return_value="담당업무와 지원 방법 " * 10)
    monkeypatch.setattr(TesseractOCR, "recognize", local)
    storage = MongoCrawlStorage(db)
    posters = run_collectors._poster_options("saramin")["posters"]
    item = {
        "source": "saramin",
        "source_job_id": "123",
        "title": "채용",
        "body_image_urls": list("abcdefgh"),
    }
    for _ in range(2):
        store_collector_result(storage, "saramin", [dict(item)], posters=posters)
    assert local.call_count == 8
    doc = db.common_activities.find_one()
    assert doc["summary"] == doc["collected_content"]["description"] == local.return_value.strip()
    assert db.raw_saramin.find_one()["detail_text"] == doc["summary"]


def test_tls_only_reuses_verified_exact_poster(monkeypatch):
    import ssl
    from io import BytesIO

    from PIL import Image

    from src.infra.repositories.poster_repository import VerifiedPosters

    db = mongomock.MongoClient().db
    cache = VerifiedPosters(db)
    url = "https://www.lsmecapion.com/data/editor/2612/p.png"
    data = BytesIO()
    Image.new("RGB", (400, 400)).save(data, "PNG")
    monkeypatch.setattr(vision, "download_poster", lambda u: data.getvalue())
    assert vision.poster_candidate(url, verified=cache) == data.getvalue()

    def fail(u):
        raise vision.httpx.ConnectError("TLS") from ssl.SSLCertVerificationError()

    monkeypatch.setattr(vision, "download_poster", fail)
    assert vision.poster_candidate(url, verified=cache) == data.getvalue()
    with pytest.raises(vision.httpx.ConnectError):
        vision.poster_candidate(url + "2", verified=cache)
    db.verified_posters.update_one({}, {"$set": {"image": b"bad"}})
    with pytest.raises(vision.httpx.ConnectError):
        vision.poster_candidate(url, verified=cache)


def test_retry_only_missing_and_respects_cooldown():
    from datetime import UTC, datetime

    from scripts.retry_posters import retry
    from src.core.services.collection.poster import PosterEnricher

    db = mongomock.MongoClient().db
    for k in ("1", "2", "3"):
        RawRepository(db, "saramin").upsert_one(
            {"source": "saramin", "source_job_id": k, "title": "채용", "body_image_urls": [k]}
        )
        db.common_activities.insert_one(
            {
                "source": "saramin",
                "source_native_id": k,
                "last_seen_at": datetime.now(UTC),
                "summary": "채용 목록 기준 · 기업" if k == "1" else "기존 요약",
            }
        )
    engine = Mock()
    engine.recognize.side_effect = lambda data: "신입사원 채용 안내 " * 12 if data != b"3" else ""
    worker = PosterEnricher(lambda url: url.encode(), engine)
    assert retry(db, worker) == {"filled": 2, "unreadable": 1}
    assert retry(db, worker) == {}
    assert db.common_activities.find_one({"source_native_id": "1"})["summary"].startswith("신입")
    assert db.common_activities.find_one({"source_native_id": "2"})["summary"] == "기존 요약"
    assert engine.recognize.call_count == 3
    db.poster_retries.update_many({}, {"$set": {"next": datetime(2000, 1, 1, tzinfo=UTC)}})
    engine.recognize.side_effect = None
    engine.recognize.return_value = "보충 안내 " * 20
    assert retry(db, worker) == {"filled": 1}


def test_poster_redirect_confined_to_same_file(monkeypatch):
    from contextlib import nullcontext

    url = "https://i.ifh.cc/Hello1.jpg"
    target = url.replace("i.ifh", "g.ifh")
    redirect = vision.httpx.Response(
        302, headers={"location": target}, request=vision.httpx.Request("GET", url)
    )
    data = b"\xff\xd8\xffhello"
    ok = vision.httpx.Response(200, content=data, request=vision.httpx.Request("GET", target))
    stream = Mock(side_effect=[nullcontext(redirect), nullcontext(ok), nullcontext(redirect)])
    monkeypatch.setattr(vision.httpx, "stream", stream)
    assert vision.download_poster(url) == data
    redirect.headers["location"] = target + "x"
    with pytest.raises(vision.httpx.HTTPStatusError):
        vision.download_poster(url)
    for bad in (url + "?x", url.replace("Hello1", "../a"), url.replace("cc/", "cc.example/")):
        with pytest.raises(ValueError):
            vision.download_poster(bad)
    assert stream.call_count == 3


def test_confidence_discards_noise_and_keeps_numbers():
    from src.infra.local_ocr import _read_lines

    assert (
        _read_lines(
            "level\tpage_num\n5\t1\t1\t1\t1\t1\t0\t0\t0\t0\t30\tnoise\n"
            "5\t1\t1\t1\t2\t1\t0\t0\t0\t0\t92\t모집\n"
            "5\t1\t1\t1\t2\t2\t0\t0\t0\t0\t80\t3명"
        )
        == "모집 3명"
    )


def test_job_summary_replaces_company_only():
    from datetime import UTC, datetime

    from src.core.services.collection.schema_mapping import normalize_item
    from src.infra.repositories.activity_repository import ActivityRepository

    db = mongomock.MongoClient().db
    repo = ActivityRepository(db)
    body = "Ene Eee De On a en\n담당업무 회계 및 세무 검토"
    doc = normalize_item(
        "jobkorea", dict(title="신입 채용", source_job_id="9", company="기업명", detail_text=body)
    )
    assert doc["summary"] == "신입 채용 · 담당업무 회계 및 세무 검토"
    now = datetime.now(UTC).replace(microsecond=0)
    db.common_activities.insert_one(dict(doc, summary="기업명", last_seen_at=now))
    assert repo.missing_poster_content("jobkorea", now) == ["9"]
    assert repo.fill_collected_content("jobkorea", "9", None, {}, dry_run=False) == "filled"
    assert db.common_activities.find_one()["summary"] == doc["summary"]
    assert repo.missing_poster_content("jobkorea", now) == []
    assert repo.fill_collected_content("jobkorea", "9", None, {}, dry_run=False) == "unchanged"


def test_local_empty_layout_retries_single_block(monkeypatch):
    from io import BytesIO

    from PIL import Image

    from src.infra import local_ocr

    buffer = BytesIO()
    Image.new("L", (800, 220)).save(buffer, format="PNG")
    run = Mock(
        side_effect=[Mock(stdout=b"level\tpage_num\n"), Mock(stdout="신입 사원 모집 TEST".encode())]
    )
    monkeypatch.setattr(local_ocr.subprocess, "run", run)
    assert local_ocr.TesseractOCR().recognize(buffer.getvalue()) == "신입 사원 모집 TEST"
    assert [c.args[0][6] for c in run.call_args_list] == ["3", "6"]


def test_korean_ocr_spacing_by_printed_gap():
    from src.infra.local_ocr import _read_lines

    output = "level\tpage_num\n" + "\n".join(
        f"5\t1\t1\t1\t1\t1\t{x}\t0\t20\t20\t90\t{word}"
        for x, word in [(0, "신"), (22, "입"), (54, "사"), (76, "원")]
    )
    assert _read_lines(output) == "신입 사원"


def test_thumbnail_only_allows_known_upload_marker(monkeypatch):
    from contextlib import nullcontext

    prefix = "https://www.peoplenjob.com/attachments/App-Models-Job/thumbnail/abc/full.png"
    data = b"\x89PNG\r\n\x1a\n"
    ok = vision.httpx.Response(200, content=data, request=vision.httpx.Request("GET", prefix))
    monkeypatch.setattr(vision.httpx, "stream", Mock(return_value=nullcontext(ok)))
    assert vision.download_poster(prefix + "?from=upload") == data
    with pytest.raises(ValueError):
        vision.download_poster(prefix + "?from=upload&url=a")


def test_review_is_bound_to_original_text_and_title():
    from src.core.services.collection.schema_mapping import normalize_item
    from src.infra.repositories.activity_repository import ActivityRepository

    repo = ActivityRepository(mongomock.MongoClient().db)
    job = normalize_item(
        "jobkorea", dict(title="신입 채용", source_job_id="123", detail_text="원문")
    )
    reviewed = {
        "_poster_review": {
            "signature": repo.poster_signature(job),
            "description": "교정본",
            "summary": "검토한 요약",
        }
    }
    result = repo._drop_refined(job, reviewed)
    assert result["summary"] == "검토한 요약"
    assert result["collected_content"]["description"] == "교정본"
    for changed in (
        dict(job, title="변경"),
        dict(job, collected_content={"description": "다른 본문"}),
    ):
        assert repo._drop_refined(changed, reviewed)["summary"] != "검토한 요약"
    assert repo._drop_refined(job, dict(reviewed, refined_at=True)).get("summary") != "검토한 요약"
