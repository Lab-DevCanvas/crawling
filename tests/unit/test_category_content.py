"""채용 외 공고 본문 우선순위와 PDF·이미지 처리 경계를 검증한다."""

from unittest.mock import MagicMock, Mock

import pytest
from bs4 import BeautifulSoup

from src.collectors.contest.detail_text import body_fields
from src.core.services.collection.collected_content import collected_content
from src.core.services.collection.poster import PosterEnricher
from src.infra import lh_document as lh
from src.infra.vision_ocr import download_poster


@pytest.mark.parametrize(
    "source,field",
    [
        ("linkareer", "detail_text"),
        ("linkareer_activity", "detail_text"),
        ("allforyoung", "description"),
    ],
)
def test_embedded(source, field):
    img = '<img src="https://media-cdn.linkareer.com/poster">'
    item = body_fields(BeautifulSoup(img + img, "html.parser"), field)
    plain = body_fields(BeautifulSoup("원문" + img, "html.parser"), field)
    assert plain == {field: "원문", "body_image_urls": item["body_image_urls"]}
    engine = Mock()
    engine.recognize.side_effect = ["참가 조건입니다. " * 20, "진행 방식: 온라인"]
    PosterEnricher(lambda url: b"poster", engine).enrich(source, [item, plain])
    assert collected_content(source, item)["description"].startswith("참가 조건")
    assert engine.recognize.call_count == 2
    assert collected_content(source, plain)["activity_mode"] == "ONLINE"
    assert plain[field] == "원문"


def test_pdf(monkeypatch):
    url = lh.FILE_URL + "?fileid=123"
    files = [
        {"file_name": "신청서.pdf", "url": url},
        {"file_name": "공고문.pdf", "url": "https://other.invalid/"},
        {"file_name": "공고문.PDF", "url": url},
    ]
    assert lh.notice_url(files[:2]) is None
    assert lh.notice_url(files) == url
    assert lh.notice_url([{"file_name": "입주자모집.pdf", "url": url}]) == url
    assert lh.notice_url([{"file_name": "모집신청서.pdf", "url": url}]) is None
    assert lh.extract_intro(b"html") is None
    stream = MagicMock()
    monkeypatch.setattr(lh.httpx, "stream", stream)
    stream.return_value.__enter__.return_value.iter_bytes.return_value = [b"%PDF-"]
    pdf = MagicMock()
    monkeypatch.setattr(lh.pdfium, "PdfDocument", pdf)
    doc = pdf.return_value.__enter__.return_value
    doc.__len__.return_value = 7
    text = doc.__getitem__.return_value.get_textpage.return_value.get_text_bounded
    text.return_value = "공급 위치 및 입주 조건 " * 12
    item = {"attachments": files, "region": "전북"}
    engine = Mock()
    PosterEnricher(Mock(), engine, lh.read_notice).enrich("lh_apply", [item])
    assert doc.__getitem__.call_count == 3
    assert "공급 위치" in collected_content("lh_apply", item)["description"]
    engine.recognize.assert_not_called()
    text.return_value = ""
    assert lh.read_notice(files) is None
    assert lh.read_notice([]) is None


@pytest.mark.parametrize("domain", ["media-cdn.linkareer.com", "cdn.allforyoung.com/media/editor"])
def test_hosts(monkeypatch, domain):
    stream = MagicMock()
    monkeypatch.setattr(lh.httpx, "stream", stream)
    stream.return_value.__enter__.return_value.iter_bytes.return_value = [b"\xff\xd8\xff"]
    assert download_poster("https://" + domain + "/poster.jpg")
    with pytest.raises(ValueError):
        download_poster("https://" + domain.split("/")[0] + ".invalid/img")


def test_editor_reference():
    from src.collectors.activity.allforyoung.allforyoung import editor_fields

    img = {"type": "image", "attrs": {"src": "https://cdn.allforyoung.com/media/editor/test"}}
    doc = {"content_html": "$41", "content": {"type": "doc", "content": [img, img]}}
    assert editor_fields(doc) == {"description": None, "body_image_urls": [img["attrs"]["src"]]}
    doc["content"]["content"].append({"type": "text", "text": "지원 조건"})
    assert editor_fields(doc) == {
        "description": "지원 조건",
        "body_image_urls": [img["attrs"]["src"]],
    }
    assert editor_fields({"content_html": "<p>안내</p>"}) == {"description": "안내"}
