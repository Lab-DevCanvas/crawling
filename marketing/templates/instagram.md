<!--
Instagram 글 틀. 카드뉴스(표지 + 공고별 한 장 + 마무리)와 함께 올라간다.

첫 두 줄만 펼쳐 보이므로 **무엇의 모음인지를 맨 앞에** 둔다. 번호는 카드의 장 번호와 같다.
Instagram 글의 주소는 눌리지 않는다. 그래도 서비스 주소(`site_url`)는 **반드시** 싣는다 — 복사해
열 수 있고, 마무리 장의 주소와 같은 글자라 읽는 사람이 같은 곳으로 찾아간다. 공고 원문 주소는
길고 여럿이라 싣지 않는다.
꼬리말은 선언(`platforms.toml`의 `max_hashtags`)대로 다섯 개까지다.
쓸 수 있는 자리표시자: date · headline · count_line · sections · links · hashtags · brand · tagline · site_url
(`site_url`은 빠뜨리면 글을 만들지 않는다)
-->
📌 {{ headline }}
{{ date }} · {{ count_line }}

마감 전에 챙길 수 있게 저장해 두세요 🔖
🔥 마감 임박 · 🆕 새로 열린 공고

{{ sections }}

🔎 자세한 조건은 원문에서 확인하세요. 아래 주소에서 공고명으로 찾을 수 있어요.

여기 원하는 게 없었다면 “상금 있는 아이디어 공모전 추천해줘”처럼 문장으로 찾아보세요. 회원가입 없이 됩니다.
👉 {{ site_url }}

✅ {{ brand }} — {{ tagline }}
매일 마감 임박 공고와 새 공고를 올려요.

{{ hashtags }}
