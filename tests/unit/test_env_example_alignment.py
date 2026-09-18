"""
`.env.example` ↔ `Settings.model_fields` 1:1 정렬 테스트.

역할/범위: 새 환경변수를 추가할 때 `Settings`와 `.env.example` 중 한쪽만 고치면, 저장소를 clone한
사람이 "무엇을 채워야 하는지"를 알 수 없게 된다(docs/secrets-and-config.md의 체크리스트가 사람의
기억에만 의존하게 됨). 두 목록이 어긋나면 여기서 실패한다.

주석 처리된 키(`# KEY=기본값`)도 정렬 대상이다 — "기본값을 그대로 쓰는 선택 항목"이라는 뜻이지
템플릿에서 빠져도 된다는 뜻이 아니다.
"""

import re
from pathlib import Path

from src.shared.config import CRAWLING_ROOT, Settings

ENV_EXAMPLE = Path(CRAWLING_ROOT) / ".env.example"

# 주석 여부와 관계없이 "줄 맨 앞의 대문자 키 = 값" 형태만 키로 인정한다.
_KEY_RE = re.compile(r"^#?\s*([A-Z][A-Z0-9_]*)=")


def _env_example_keys() -> set[str]:
    keys = set()
    for line in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines():
        m = _KEY_RE.match(line)
        if m:
            keys.add(m.group(1))
    return keys


def test_env_example_matches_settings_fields():
    expected = {name.upper() for name in Settings.model_fields}
    actual = _env_example_keys()

    assert actual - expected == set(), f".env.example에만 있는 키: {sorted(actual - expected)}"
    assert expected - actual == set(), f".env.example에 빠진 키: {sorted(expected - actual)}"
