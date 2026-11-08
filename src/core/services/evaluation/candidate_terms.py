"""
질문에서 **훑을 용어**를 뽑고, 훑어 온 것에 순위를 준다 — 기계 후보 제안의 순수 로직.

역할/범위: 문자열만 다룬다. 원장을 읽는 일은 Port 구현이 하고, 담는 일은 후보 저장소가 한다.
저장소에 접근하지 않으므로 데이터베이스 없이 검증된다. 설계는
docs/evaluation-workbench-plan.md 4.5절.

## 왜 색인이 아니라 원본 원장을 훑는가

후보를 운영 검색으로 뽑으면 **기계가 못 찾는 것은 후보가 되지 못한다.** 그러면 "그 영역을 못
찾는다"는 결함이 정답집에서 구조적으로 보이지 않고, 재현율은 시작부터 1에 가까운 채 오를 수
없게 된다. 그래서 색인 밖, 원본 수집문서를 어휘로 훑는다.

## 이 제안은 전수 훑기가 아니다

소스마다 상한까지만 가져온 뒤 순위를 준다 — 상한에 걸린 뒤의 강한 후보는 제안에 들어오지 못할
수 있다. 사람이 데이터를 보다가 직접 담을 수 있어 막히지는 않지만, 제안만으로 정답집이 완전해
진다고 믿어서는 안 된다.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

#: 훑을 필드. 본문이 긴 필드까지 넣는 이유: 제목에 없고 본문에만 있는 항목이 색인 단계에서 가장
#: 쉽게 사라지는 부류라, 제목만 훑으면 바로 그 손실이 가려진다.
TEXT_FIELDS: Final = (
    "title",
    "summary",
    "organization",
    "department",
    "host",
    "company",
    "keyword",
    "description",
    "detail_text",
    "service_content",
    "support_content",
    "target_detail",
    "selection_criteria",
)

#: 끝에서 떼는 조사. 긴 것부터 시도한다("이나"가 "나"보다 먼저). 떼는 이유: 원문에는 "청약"으로
#: 적혀 있는데 질문의 "청약이나"를 그대로 찾으면 맞는 항목이 훑기에서 빠진다. 떼고 남은 말이
#: 2자 미만이면 떼지 않는다 — 짧은 낱말의 뿌리를 지우지 않으려는 것.
PARTICLES: Final = (
    "에서",
    "에게",
    "으로",
    "부터",
    "까지",
    "이나",
    "이랑",
    "에",
    "의",
    "로",
    "도",
    "만",
    "과",
    "와",
    "은",
    "는",
    "이",
    "가",
    "을",
    "를",
    "나",
)

#: 버리는 낱말. 부류별로 이유가 다르다.
STOPWORDS: Final = frozenset(
    {
        # 요청 동사·어미: 질문의 말투이지 찾는 대상이 아니다. 거의 모든 질문에 있어 항목을
        # 가르지 못한다.
        "알려줘",
        "찾아줘",
        "보여줘",
        "있어",
        "있는",
        "있는데",
        "싶은데",
        "있나",
        "지원할",
        "참가할",
        # 의존 명사: 내용이 없다.
        "수",
        "것",
        "거",
        # 범용 명사: 이 서비스의 항목은 전부 공고라 모든 항목에 맞는다 — 후보를 좁히지 못하고
        # 상한만 채운다.
        "공고",
        "모집",
        "관련",
        "정책",
    }
)

_TRAILING_PUNCT: Final = re.compile(r"[?!.,;:\"'()\[\]]+$")
_LEADING_PUNCT: Final = re.compile(r"^[\"'(\[]+")
_ASCII_WORD: Final = re.compile(r"^[A-Za-z0-9]+$")
MIN_TERM_LENGTH: Final = 2


@dataclass(frozen=True)
class RawMatch:
    """원장에서 훑어 온 항목 하나. 순위는 여기서 매기지 않는다."""

    source: str
    native_id: str
    title: str
    #: 훑은 필드를 모두 이어 붙인 글. 몇 개의 용어에 맞는지 세는 데만 쓴다.
    haystack: str

    @property
    def item_id(self) -> str:
        """`"{source}:{native_id}"` — 판정과 후보가 항목을 가리키는 꼴.

        소스를 접두해 소스 사이의 식별자 충돌을 막는다. 버전 꼬리표는 붙이지 않는다: 원본이
        갱신되어도 정답이 **같은 항목**에 붙어 있어야 한다.
        """
        return f"{self.source}:{self.native_id}"


@dataclass(frozen=True)
class RankedMatch:
    """순위가 매겨진 후보 하나."""

    item_id: str
    source: str
    title: str
    #: 몇 개의 용어에 맞았는가. 상한에서 잘릴 때 잘리는 쪽이 약한 후보여야 한다.
    matched: int


def extract_terms(text: str) -> list[str]:
    """질문에서 훑을 용어를 뽑는다. 순서를 지키고 중복은 첫 번째만 남긴다."""
    terms: list[str] = []
    for raw in text.split():
        token = _LEADING_PUNCT.sub("", _TRAILING_PUNCT.sub("", raw))
        token = _strip_particle(token)
        if len(token) < MIN_TERM_LENGTH or token in STOPWORDS or token in terms:
            continue
        terms.append(token)
    return terms


def pattern(term: str) -> str:
    """원장을 훑을 정규식.

    영문 약어("IT")는 다른 낱말 안에서도 맞아 후보를 쓰레기로 채운다 — 영숫자 경계를 둔다.
    한글은 조사가 붙은 형태로 원문에 있으므로 경계를 두지 않는다.
    """
    escaped = re.escape(term)
    if _ASCII_WORD.match(term):
        return rf"(?<![A-Za-z0-9]){escaped}(?![A-Za-z0-9])"
    return escaped


def rank(matches: Sequence[RawMatch], terms: Sequence[str], *, limit: int) -> list[RankedMatch]:
    """맞은 용어가 많은 후보를 앞에 둔다.

    순위를 Port 구현이 아니라 여기서 매기는 이유: 그것은 "무엇을 더 좋은 후보로 보는가"라는
    판단이고, 저장 기술이 바뀌어도 같아야 한다.
    """
    regexes = [re.compile(pattern(term), re.IGNORECASE) for term in terms]
    ranked = [
        RankedMatch(
            item_id=match.item_id,
            source=match.source,
            title=match.title,
            matched=sum(1 for regex in regexes if regex.search(match.haystack)),
        )
        for match in matches
    ]
    ranked.sort(key=lambda found: (-found.matched, found.source, found.item_id))
    return ranked[:limit]


def _strip_particle(token: str) -> str:
    for particle in PARTICLES:
        if token.endswith(particle) and len(token) - len(particle) >= MIN_TERM_LENGTH:
            return token[: -len(particle)]
    return token
