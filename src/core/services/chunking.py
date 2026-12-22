"""자르는 전략들과 그 등록표.

## 왜 등록표인가

이름이 곧 분기여야 한다. "쓸 수 있는 이름의 목록"만 두고 조립이 이름을 보지 않으면, 선언에
다른 이름을 적어도 **같은 전략이 돌면서 모든 관문이 통과한다** — 그러면 비교가 "차이 없음"을
말하고, 그것이 가장 알아채기 어려운 실패다. 그래서 목록이 아니라 **만드는 함수의 표**로 둔다.

## 모르는 이름은 조용히 넘기지 않는다

선언 파서는 이름이 비었는지만 본다(구현 목록을 알면 선언만 검사하려는 도구가 도메인 전체를
끌고 와야 한다). 그래서 **아는 이름인지 보는 것은 여기**이고, 모르면 거절한다.
"""

import json
from collections.abc import Callable
from typing import Final

from src.core.ports.chunking import ChunkerPort
from src.core.types.ai_search import SearchCandidate
from src.shared.config.variants import (
    CHUNK_STRATEGY_CHAR,
    CHUNK_STRATEGY_CONTEXT,
    CHUNK_STRATEGY_FIELDS,
    CHUNK_STRATEGY_SPLIT,
)

#: 단락의 경계 — 빈 줄 하나. 원문 추출이 단락을 이 모양으로 남긴다.
_PARAGRAPH_BREAK = "\n\n"


class CharChunker:
    """글자 수로 자른다 — 지금 운영에서 도는 방식.

    근거(구조화 필드 묶음과 원문 앞부분)를 줄바꿈으로 이어붙인 뒤 고정 크기로 자르고, 조각이
    경계에서 끊기는 것을 줄이려고 보폭을 크기보다 짧게 둔다(차이가 곧 겹침이다).

    크기·보폭은 **이 전략의 정체**다. 바꾸면 모든 청크 ID가 달라지므로 새 세대로 다시 색인해야
    하고, 그 사실은 `tests/unit/test_chunking_contract.py`의 골든이 마주하게 만든다.
    """

    name = CHUNK_STRATEGY_CHAR
    size: Final = 1600
    stride: Final = 1400

    async def cut(self, candidate: SearchCandidate) -> list[str]:
        text = "\n".join(evidence.original_quote for evidence in candidate.evidence)
        return [text[offset : offset + self.size] for offset in range(0, len(text), self.stride)]


class FieldChunker:
    """**필드와 단락 경계**로 자른다.

    글자 수로 자르면 조각이 문장 중간에서 끊기고, 구조화 필드 묶음(JSON 한 덩어리)이 둘로
    갈려 한쪽은 열 이름만, 다른 쪽은 값만 담는다. 이 저장소의 공고는 필드가 이미 나뉘어 있고
    사람의 질문도 필드 단위("자격요건이 뭐야")라, 경계를 지키는 쪽이 질문과 맞물리기 쉽다.

    자르는 규칙 둘.

    * 구조화 근거는 **필드 하나씩** 떼어 `이름: 값` 한 줄로 만들고, 작은 것들을 크기 예산까지
      묶는다. 필드 하나가 예산을 넘으면 그 필드만 글자 수로 자른다 — 경계를 지키려고 예산을
      무한정 늘리면 한 조각이 공고 전체가 되고, 그러면 벡터가 무엇을 가리키는지 흐려진다.
    * 원문 근거는 **빈 줄로 나뉜 단락**을 예산까지 묶는다. 단락 하나가 예산을 넘으면 그
      단락만 글자 수로 자른다.

    겹침을 두지 않는다. 겹침은 경계가 글자 수로 정해질 때 조각이 중간에서 끊기는 것을 메우는
    장치인데, 여기서는 경계가 의미 단위라 메울 끊김이 없다. 그만큼 청크 수와 임베딩 비용이 줄어든다.
    """

    name = CHUNK_STRATEGY_FIELDS
    size: Final = 1200

    async def cut(self, candidate: SearchCandidate) -> list[str]:
        pieces: list[str] = []
        for evidence in candidate.evidence:
            if evidence.kind == "structured_field":
                pieces.extend(_field_lines(evidence.original_quote))
            else:
                pieces.extend(
                    part.strip()
                    for part in evidence.original_quote.split(_PARAGRAPH_BREAK)
                    if part.strip()
                )
        return _pack(pieces, self.size)


def _field_lines(quote: str) -> list[str]:
    """구조화 근거를 `이름: 값` 줄들로 바꾼다. JSON이 아니면 그대로 한 조각으로 둔다."""
    try:
        fields = json.loads(quote)
    except json.JSONDecodeError:
        return [quote]
    if not isinstance(fields, dict):
        return [quote]
    lines = []
    for name, value in fields.items():
        if value is None or value == [] or value == "":
            # 비어 있는 필드는 조각으로 만들지 않는다 — "이름: 없음"이 벡터 공간에서 서로
            # 닮아 있어, 값이 없는 공고끼리 가까워진다.
            continue
        rendered = ", ".join(map(str, value)) if isinstance(value, list) else str(value)
        lines.append(f"{name}: {rendered}")
    return lines


def _pack(pieces: list[str], size: int) -> list[str]:
    """조각들을 크기 예산까지 묶는다. 예산을 넘는 조각 하나는 글자 수로 자른다."""
    chunks: list[str] = []
    current = ""
    for piece in pieces:
        if len(piece) > size:
            if current:
                chunks.append(current)
                current = ""
            chunks.extend(piece[offset : offset + size] for offset in range(0, len(piece), size))
            continue
        candidate = current + "\n" + piece if current else piece
        if len(candidate) > size:
            chunks.append(current)
            current = piece
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


class SplitChunker:
    """구조화 정보와 원문의 조건 줄을 본문과 독립적으로 묶어 변경 범위를 제한한다.

    원문 추출기가 붙인 필드명만 분류한다. 문장 안의 나이·날짜는 추측해 지우지 않는다.
    """

    name = CHUNK_STRATEGY_SPLIT
    size: Final = 1600
    condition_keys: Final = frozenset(
        {
            "target",
            "targets",
            "target_detail",
            "target_characteristic",
            "target_min_age",
            "target_max_age",
            "additional_qualification",
            "excluded_target",
            "region_codes",
            "region",
            "regions",
            "location",
            "experience",
            "education",
            "status",
            "apply_period_text",
            "apply_period_code",
            "award",
            "benefits",
            "support_content",
            "service_content",
        }
    )

    async def cut(self, candidate: SearchCandidate) -> list[str]:
        fields: list[str] = []
        body: list[str] = []
        for evidence in candidate.evidence:
            if evidence.kind == "structured_field":
                fields.extend(
                    line for line in _field_lines(evidence.original_quote) if line.strip()
                )
                continue
            for line in evidence.original_quote.splitlines():
                key, sep, _ = line.partition(":")
                group = fields if sep and key in self.condition_keys else body
                if line.strip():
                    group.append(line)
        return _pack(fields, self.size) + _pack(body, self.size)


class ContextChunker:
    """조각마다 **그 공고가 무엇인지**를 앞에 붙인다.

    왜: 조각 하나만 읽으면 그것이 어느 공고의 어느 대목인지 알 수 없다. "지원 대상: 만 19~34세"
    같은 조각은 수백 개 공고에서 거의 같은 글이라, 벡터 공간에서 서로 가까워지고 질문과의
    관련성을 가리지 못한다. 앞에 제목·기관·유형을 붙이면 그 조각이 **무엇에 대한 조건인지**가
    벡터에 들어간다.

    ## 왜 모델에게 맥락을 쓰게 하지 않는가

    외부에서 알려진 방식은 모델이 문서 맥락을 한두 문장으로 써서 조각 앞에 붙인다. 이 저장소에서
    그렇게 하면 **덫이 하나 생긴다**: 청크 ID가 내용의 해시이므로, 모델이 쓴 문장이 조금만 흔들려도
    ID가 전부 달라지고 임베딩 캐시가 통째로 미스가 된다 — 색인을 다시 돌릴 때마다 전량 재임베딩이
    된다. 게다가 사전 점검(`--dry-run`)이 ID를 미리 알 수 없어, 비용을 보려면 비용을 써야 한다.

    그래서 맥락을 **원장에서** 가져온다. 같은 공고는 같은 맥락을 얻으므로 ID가 안정되고, 사전
    점검이 공급자를 부르지 않으며, 추가 비용이 0이다. 모델이 쓴 맥락이 더 나은지는 그 덫을 어떻게
    다룰지 정한 뒤에 따로 재야 한다(`docs/rag-variants-plan.md`의 열린 항목).
    """

    name = CHUNK_STRATEGY_CONTEXT

    #: 맥락에 쓰는 필드와 그 순서. 적은 수를 고른 이유: 맥락이 길어지면 조각 하나에서 **맥락이
    #: 차지하는 비중**이 커져, 모든 조각이 서로 닮는 쪽으로 되돌아간다.
    context_fields: Final = ("title", "organization", "category")

    def __init__(self, inner: ChunkerPort | None = None):
        #: 맥락을 붙일 **조각을 만드는 전략**. 기본은 필드·단락 경계다.
        #:
        #: 주입받는 이유: 안에서 직접 만들면 그 전략의 예산을 바꿀 때 **이 전략의 청크 ID까지
        #: 함께 흔들린다**(ID는 글의 해시다). 숨은 결합이라 바꾸는 사람이 알 수 없었고, 조각
        #: 예산을 이 클래스가 따로 들고 있던 상수는 아무도 읽지 않았다(지웠다).
        self.inner = inner or FieldChunker()

    async def cut(self, candidate: SearchCandidate) -> list[str]:
        prefix = self._context(candidate)
        pieces = await self.inner.cut(candidate)
        return [prefix + "\n" + piece if prefix else piece for piece in pieces]

    def _context(self, candidate: SearchCandidate) -> str:
        """그 공고가 무엇인지 — 원장 문서에서 가져온다(모델을 부르지 않는다)."""
        parts = []
        for field in self.context_fields:
            value = candidate.document.get(field)
            if isinstance(value, dict):
                value = value.get("name")
            if isinstance(value, str) and value.strip():
                parts.append(value.strip())
        return " · ".join(parts)


#: 이름 → 만드는 함수. 새 전략을 더할 때 한 줄을 더하고, 그 줄이 그대로 조립에 쓰인다.
CHUNKERS: Final[dict[str, Callable[[], ChunkerPort]]] = {
    CharChunker.name: CharChunker,
    FieldChunker.name: FieldChunker,
    SplitChunker.name: SplitChunker,
    ContextChunker.name: ContextChunker,
}


def build_chunker(name: str) -> ChunkerPort:
    """선언이 고른 전략을 만든다. 모르는 이름은 거절한다."""
    factory = CHUNKERS.get(name)
    if factory is None:
        known = ", ".join(sorted(CHUNKERS))
        raise ValueError(f"모르는 청킹 전략 '{name}' — 쓸 수 있는 것: {known}")
    return factory()
