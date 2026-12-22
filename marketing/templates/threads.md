<!--
Threads 글 틀. 카드뉴스 그림과 함께 올라가고, 원문 주소는 **댓글로** 이어 붙인다(500자 상한).
본문의 주소는 서비스 주소(`site_url`) 하나다 — Threads에서는 눌린다. 빠뜨리면 글을 만들지 않는다.
꼬리말은 첫 하나만 주제로 읽히므로 하나만 싣는다(`platforms.toml`의 `max_hashtags`).
쓸 수 있는 자리표시자: date · headline · count_line · sections · links · hashtags · brand · tagline · site_url
-->
📌 {{ headline }}
{{ date }} · {{ count_line }}

{{ sections }}

🔗 원문 링크는 댓글에 모아 뒀어요
✅ {{ brand }} · {{ tagline }}
👉 {{ site_url }}
{{ hashtags }}
