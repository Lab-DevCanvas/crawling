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
