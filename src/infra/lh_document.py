"""LH 공고문 한 건의 앞부분만 읽는다. 첨부 양식과 외부 호스트는 요청하지 않는다."""

import re

import httpx
import pypdfium2 as pdfium

from src.collectors.housing.lh_apply.client import FILE_URL


def notice_url(attachments: list[dict]) -> str | None:
    for file in sorted(attachments, key=lambda x: "공고" not in x.get("file_name", "")):
        name = file.get("file_name", "")
        url = file.get("url", "")
        if (
            any(token in name for token in ("공고", "모집", "분양광고문"))
            and name.lower().endswith(".pdf")
            and not any(
                t in name
                for t in ("양식", "제출서류", "신청서", "팸플릿", "팜플렛", "매뉴얼", "서식")
            )
            and re.fullmatch(re.escape(FILE_URL) + r"\?fileid=[a-zA-Z0-9_-]+", url)
        ):
            return url
    return None


def extract_intro(data: bytes) -> str | None:
    if not data.startswith(b"%PDF-"):
        return None
    with pdfium.PdfDocument(data) as doc:
        parts = []
        for i in range(min(3, len(doc))):
            page = doc[i]
            try:
                text = page.get_textpage().get_text_bounded().replace("\r", "").strip()
                if text:
                    parts.append(text)
            finally:
                page.close()
    body = "\n".join(parts)[:12000]
    if len(body) < 80 or len(re.findall("[가-힣]", body)) < 30:
        return None
    return "공고문 발췌 (첫 3쪽 이내)\n" + body


def read_notice(attachments: list[dict]) -> str | None:
    url = notice_url(attachments)
    if not url:
        return None
    data = bytearray()
    with httpx.stream("GET", url, timeout=12, follow_redirects=False) as r:
        r.raise_for_status()
        for chunk in r.iter_bytes(65536):
            if len(data) + len(chunk) > 12000000:
                return None
            data.extend(chunk)
    return extract_intro(bytes(data))
