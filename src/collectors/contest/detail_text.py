"""상세 본문의 인라인 텍스트를 이어 붙이고 HTML 문단·줄바꿈만 보존한다."""

from bs4 import Tag


def paragraph_text(body: Tag) -> str | None:
    """호출자가 지정한 본문 요소만 읽는다. 페이지 주변 메뉴는 포함하지 않는다."""
    for hidden in body.select("script, style, noscript"):
        hidden.decompose()
    for br in body.find_all("br"):
        br.replace_with("\n")
    for block in body.find_all(["div", "p", "li", "tr", "h1", "h2", "h3", "h4"]):
        block.insert_before("\n")
        block.insert_after("\n")
    return "\n".join(line.strip() for line in body.get_text().splitlines() if line.strip()) or None


def body_fields(body: Tag, field: str = "detail_text") -> dict:
    """본문 밖의 썸네일은 제외하고, 글자가 없는 경우에만 인식 후보를 남긴다."""
    text = paragraph_text(body)
    result: dict = {field: text}
    if not text:
        urls = list(
            dict.fromkeys(
                str(i["src"]).strip()
                for i in body.select("img[src]")
                if str(i["src"]).startswith("https://")
            )
        )
        if urls:
            result["body_image_urls"] = urls
    return result
