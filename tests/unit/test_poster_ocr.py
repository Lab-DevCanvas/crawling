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
    capped = BudgetedOCR(db, engine, 1)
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
