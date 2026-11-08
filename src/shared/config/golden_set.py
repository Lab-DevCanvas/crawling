"""
정답집을 읽는다 — `pipelines/golden/`의 유일한 해석 지점.

역할/범위: **파일을 읽어 값으로 바꾸는 것만** 한다. 지표를 계산하거나 질문을 시스템에 던지는
일은 평가 서비스의 몫이고, 여기서 그 타입을 import하지 않는다. 그래야 이 파서를 평가 로직 없이
테스트할 수 있고 계층 방향도 지켜진다. 정답집의 설계는 `docs/evaluation-design.md` 3절이 소유한다.

## 왜 TOML인가

표준 라이브러리로 읽을 수 있고(`tomllib`), 행마다 "왜 이 판정인가"를 주석으로 남길 수 있다.
사람이 손으로 표시하는 파일이라 판정의 이유가 파일 안에 있어야 한다.

## 틀린 정답집을 조용히 넘기지 않는다

중복된 질문 id는 한쪽이 다른 쪽을 가리고, 모르는 판정 이름은 "틀림"이나 "맞음" 어느 쪽으로든
읽힐 수 있다. 둘 다 **정상으로 보이면서 틀린 지표를 내놓는** 상태라서 읽는 시점에 거절한다.

## 파일이 없는 것은 오류가 아니다

아직 표시하지 않은 상태는 정당한 상태다. 얇은 집합은 관문의 최소 표본 크기가 이미 막으므로
여기서 빈 집합을 거절하면 같은 일을 두 번 하게 된다.

## 캐시하지 않는 이유

정답집은 한 회차에 한 번 읽는다. 요청마다 다시 읽는 조립 경로가 아니므로 캐시가 얻는 것이 없고,
오히려 한 프로세스 안에서 사람이 방금 고친 표시가 반영되지 않는 위험만 생긴다.
"""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from src.shared.config.settings import CRAWLING_ROOT

#: 정답집 폴더의 기본 위치. 테스트는 다른 경로를 넘긴다.
DEFAULT_GOLDEN_DIR: Final = CRAWLING_ROOT / "pipelines" / "golden"

_RAG_FILENAME: Final = "rag.toml"
_REFINEMENT_FILENAME: Final = "refinement.toml"

#: 항목에 붙일 수 있는 판정. 둘이 아니라 셋인 이유: 안 본 것을 "틀림"으로 세면 판정 덮개가
#: 줄어드는 것이 점수 하락으로 위장된다.
LABEL_RELEVANT: Final = "O"
LABEL_IRRELEVANT: Final = "X"
LABEL_UNJUDGED: Final = "unjudged"
LABELS: Final = frozenset({LABEL_RELEVANT, LABEL_IRRELEVANT, LABEL_UNJUDGED})


class GoldenSetError(ValueError):
    """정답집을 읽을 수 없거나 말이 되지 않는다.

    `AppError`를 쓰지 않는 이유: 요청 처리 중의 실패가 아니라 평가를 돌리기 전의 입력 오류다.
    HTTP 상태로 번역할 대상이 아니고, 어느 파일의 무엇을 고쳐야 하는지만 말하면 된다.
    """


@dataclass(frozen=True)
class GoldenQuestion:
    """질문 하나와 그 질문에 대한 사람의 판정."""

    id: str
    text: str
    #: 맞는 답이 없는 것이 정답인 질문. 빈 결과를 내놓는지 보는 자리다.
    expects_empty: bool
    #: 관문의 판정에 쓰는 질문인가. 거짓이면 **지표판에만** 오른다.
    #:
    #: 왜 가르는가: 집합 전부를 관문에 쓰면 관문을 통과시키는 모든 변경이 채택된다 — 정답을
    #: 코드에 박는 것까지. 지표판 전용 질문을 조합 선택에 쓰지 않으면, 관문용에 맞춰 조정한
    #: 변경이 둘의 간격으로 드러난다.
    gating: bool
    relevant: frozenset[str]
    irrelevant: frozenset[str]
    unjudged: frozenset[str]


@dataclass(frozen=True)
class GoldenRecord:
    """보관된 원본 문서 하나와 필드별 기대값."""

    record_id: str
    source: str
    #: 빈 문자열은 "비어 있어야 한다"는 기대값이다. 적히지 않은 필드는 판정하지 않는다.
    fields: Mapping[str, str]


def load_rag_golden_set(path: Path | None = None) -> tuple[GoldenQuestion, ...]:
    """검색 답변 정답집을 읽는다. 파일이 없으면 빈 튜플이다."""
    source = path or DEFAULT_GOLDEN_DIR / _RAG_FILENAME
    raw = _read(source)
    if raw is None:
        return ()
    questions = tuple(
        _parse_question(entry, source) for entry in _entries(raw, "questions", source)
    )
    _reject_duplicates([q.id for q in questions], "질문 id", source)
    return questions


def load_refinement_golden_set(path: Path | None = None) -> tuple[GoldenRecord, ...]:
    """정제 정답집을 읽는다. 파일이 없으면 빈 튜플이다."""
    source = path or DEFAULT_GOLDEN_DIR / _REFINEMENT_FILENAME
    raw = _read(source)
    if raw is None:
        return ()
    records = tuple(_parse_record(entry, source) for entry in _entries(raw, "records", source))
    _reject_duplicates([r.record_id for r in records], "기록 id", source)
    return records


def _read(source: Path) -> dict[str, object] | None:
    # 없는 파일은 "아직 표시하지 않음"이다. 읽을 수 없는 파일과 구분해야 하므로 여기서만 None을 쓴다.
    try:
        text = source.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise GoldenSetError(f"정답집을 읽을 수 없다({source}): {exc}") from exc


def _entries(raw: dict[str, object], key: str, source: Path) -> list[dict[str, object]]:
    # 헤더만 있는 파일(키 없음)은 비어 있는 정답집이다. 키가 있는데 모양이 틀린 것만 거절한다.
    entries = raw.get(key, [])
    if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
        raise GoldenSetError(f"{source}의 `{key}`가 표 배열이 아니다")
    return entries


def _required_str(body: dict[str, object], key: str, where: str, source: Path) -> str:
    value = body.get(key)
    if not isinstance(value, str) or not value.strip():
        raise GoldenSetError(f"{source}의 {where}에 `{key}`가 없거나 비어 있다")
    return value.strip()


def _reject_duplicates(names: list[str], what: str, source: Path) -> None:
    seen: set[str] = set()
    for name in names:
        if name in seen:
            # 둘 중 하나가 다른 하나를 가리면 어느 쪽이 채점되는지 읽는 사람이 알 수 없다.
            raise GoldenSetError(f"{source}에 {what}가 중복되었다: '{name}'")
        seen.add(name)


def _parse_question(body: dict[str, object], source: Path) -> GoldenQuestion:
    question_id = _required_str(body, "id", "질문", source)
    where = f"질문 '{question_id}'"
    text = _required_str(body, "text", where, source)

    expects_empty = body.get("expects_empty", False)
    if not isinstance(expects_empty, bool):
        raise GoldenSetError(f"{source}의 {where}의 `expects_empty`가 true/false가 아니다")

    # 적지 않으면 관문용이다. 기본을 지표판 전용으로 두면 질문을 늘려도 관문의 표본이 늘지
    # 않고, 그 상태는 "관문이 서지 않는다"로만 보여 원인을 가리킨다.
    gating = body.get("gating", True)
    if not isinstance(gating, bool):
        raise GoldenSetError(f"{source}의 {where}의 `gating`이 true/false가 아니다")

    items = body.get("items", [])
    if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
        raise GoldenSetError(f"{source}의 {where}의 `items`가 표 배열이 아니다")

    by_label: dict[str, set[str]] = {label: set() for label in LABELS}
    seen: set[str] = set()
    for item in items:
        item_id = _required_str(item, "id", f"{where}의 항목", source)
        label = item.get("label")
        if not isinstance(label, str) or label not in LABELS:
            raise GoldenSetError(
                f"{source}의 {where} 항목 '{item_id}'의 판정 {label!r}이 올바르지 않다 — "
                f"쓸 수 있는 판정: {', '.join(sorted(LABELS))}"
            )
        if item_id in seen:
            raise GoldenSetError(f"{source}의 {where}에 항목 id가 중복되었다: '{item_id}'")
        seen.add(item_id)
        by_label[label].add(item_id)

    return GoldenQuestion(
        id=question_id,
        text=text,
        expects_empty=expects_empty,
        gating=gating,
        relevant=frozenset(by_label[LABEL_RELEVANT]),
        irrelevant=frozenset(by_label[LABEL_IRRELEVANT]),
        unjudged=frozenset(by_label[LABEL_UNJUDGED]),
    )


def _parse_record(body: dict[str, object], source: Path) -> GoldenRecord:
    record_id = _required_str(body, "record_id", "기록", source)
    where = f"기록 '{record_id}'"
    record_source = _required_str(body, "source", where, source)

    fields = body.get("fields")
    if not isinstance(fields, dict):
        raise GoldenSetError(f"{source}의 {where}에 `fields` 표가 없다")
    for name, expected in fields.items():
        # 빈 문자열은 허용한다 — "비어 있어야 한다"를 적을 수 있어야 하기 때문이다.
        if not isinstance(expected, str):
            raise GoldenSetError(f"{source}의 {where} 필드 '{name}'의 기대값이 문자열이 아니다")
    return GoldenRecord(record_id=record_id, source=record_source, fields=dict(fields))
