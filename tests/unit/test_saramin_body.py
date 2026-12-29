"""
사람인 **본문**이 글자든 그림이든 버려지지 않는지 고정한다.

왜 필요한가: 공고 페이지에는 본문 글자가 없다. 그 페이지는 본문 자리에 빈 iframe만 두고, 그
iframe이 다른 주소를 불러 채운다. 그래서 공고 페이지만 받으면 본문을 **영원히** 얻지 못한다 —
실제로 1,100여 건의 요약이 회사 이름 몇 글자로 남아 있었다. 그 고장은 아무 오류도 내지 않는다.

2026-12-12에 공고 100건을 재 보니 82건이 글자 본문, 17건이 그림뿐, 1건이 만료(404)였다.
"""

from src.collectors.job.saramin import client, parser
from src.core.services.collection.schema_mapping import normalize_item

_LONG_BODY = "주요업무 서버 운영과 장애 대응을 맡습니다. " * 12


def _page(inner: str) -> str:
    return f'<html><body><div class="jview"><div class="user_content">{inner}</div></div></body></html>'


def test_the_body_address_is_not_the_posting_address():
    """두 주소가 다르다 — 같아지면 본문을 다시 잃는다."""
    assert client.BODY_URL_TMPL != client.DETAIL_URL_TMPL
    assert "view-detail" in client.BODY_URL_TMPL


def test_a_text_body_is_kept():
    parsed = parser.parse_body(_page(f"<p>{_LONG_BODY}</p>"))

    assert parsed["detail_text"] is not None
    assert "주요업무" in parsed["detail_text"]


def test_an_image_only_body_keeps_the_image_address():
    """본문이 그림일 때 결과가 비면 \"본문이 없다\"와 \"글자가 아니다\"를 가릴 수 없다."""
    parsed = parser.parse_body(_page('<p>지원</p><img src="/upload/poster.jpg">'))

    assert parsed["detail_text"] is None
    assert parsed["body_image_urls"] == ["https://www.saramin.co.kr/upload/poster.jpg"]


def test_page_decoration_is_not_counted_as_a_body_image():
    """머리글 틀과 아이콘은 본문이 아니다 — 세면 그림 본문이 아닌 공고까지 그림으로 보인다."""
    parsed = parser.parse_body(
        _page('<img src="https://static.saraminimage.co.kr/static/hiring/images/template/top.png">')
    )

    assert parsed["body_image_urls"] == []


def test_image_addresses_are_absolute():
    """상대 주소만 저장하면 저장된 값을 가진 쪽에서는 아무것도 열 수 없다."""
    parsed = parser.parse_body(_page('<img src="//cdn.example.test/a.jpg">'))

    assert parsed["body_image_urls"] == ["https://cdn.example.test/a.jpg"]


def test_the_summary_comes_from_the_body_not_the_company_name():
    """회사 이름으로 메우면 읽는 쪽이 요약이 없다는 것을 알 수 없다."""
    mapped = normalize_item(
        "saramin",
        {
            "source_job_id": 1,
            "title": "서버 운영 담당자 모집",
            "company": "어떤회사",
            "detail_text": _LONG_BODY,
        },
    )

    assert mapped["summary"] == _LONG_BODY


def test_a_posting_without_a_body_has_no_summary():
    mapped = normalize_item(
        "saramin",
        {"source_job_id": 1, "title": "서버 운영 담당자 모집", "company": "어떤회사"},
    )

    assert mapped["summary"] is None


def test_saramin_list_summary_keeps_body_empty():
    item = {
        "source_job_id": 1,
        "company": "회사",
        "location": "서울",
        "deadline": "2027-01-01",
        "title": "채용",
        "experience": "신입",
        "detail_text": " ",
    }
    result = normalize_item("saramin", item)
    assert result["summary"] == "채용 목록 기준 · 기업 회사 · 근무지 서울 · 마감 2027-01-01"
    assert not result["collected_content"]["description"]
    assert normalize_item("saramin", {**item, "detail_text": "실제 내용"})["summary"] == "실제 내용"
