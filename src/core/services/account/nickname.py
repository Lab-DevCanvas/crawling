"""계정 표시 이름 생성. 인증 식별자로 사용하지 않는다."""

import secrets

ADJECTIVES = ("배고픈", "꿈꾸는", "용감한", "느긋한", "빛나는", "부지런한", "행복한", "호기심많은")
NOUNS = ("취준생", "탐험가", "고양이", "펭귄", "도전자", "산책가", "연구원", "새싹")


def new_nickname() -> str:
    return (
        f"{secrets.choice(ADJECTIVES)}{secrets.choice(NOUNS)}{secrets.randbelow(100_000_000):08d}"
    )
