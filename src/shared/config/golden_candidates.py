"""정답집 후보 파일(`pipelines/golden/_candidates/` 아래)을 읽는다.

역할/범위: 후보를 **읽기만** 한다. 후보를 만드는 것은 `scripts/propose_golden_candidates.py`이고,
후보가 정답이 아니라는 규칙은 `pipelines/golden/_candidates/README.md`가 소유한다. 판정 화면이
"무엇을 놓고 O/X를 매길 것인가"를 알기 위해서만 쓴다.

파일이 없으면 빈 결과다 — 후보를 아직 만들지 않은 상태와 파일이 깨진 상태를 구분해야 하므로, 깨진
파일은 `GoldenSetError`로 올린다(정답집 읽기와 같은 기준).
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from src.shared.config.golden_set import GoldenSetError
from src.shared.config.settings import CRAWLING_ROOT

DEFAULT_CANDIDATES_PATH: Final = CRAWLING_ROOT / "pipelines" / "golden" / "_candidates" / "rag.toml"


@dataclass(frozen=True)
class Candidate:
    """판정을 기다리는 항목 하나."""

    id: str
    source: str
    title: str


@dataclass(frozen=True)
class CandidateQuestion:
    """후보 파일 속 질문 하나와 그 후보들."""

    id: str
    text: str
    candidates: tuple[Candidate, ...]


def load_candidates(path: Path | None = None) -> tuple[CandidateQuestion, ...]:
    source = path or DEFAULT_CANDIDATES_PATH
    try:
        raw = tomllib.loads(source.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return ()
    except tomllib.TOMLDecodeError as exc:
        raise GoldenSetError(f"후보 파일을 읽을 수 없다({source}): {exc}") from exc

    questions: list[CandidateQuestion] = []
    for entry in raw.get("questions", []):
        items = entry.get("items", [])
        questions.append(
            CandidateQuestion(
                id=str(entry["id"]),
                text=str(entry.get("text", "")),
                candidates=tuple(
                    Candidate(
                        id=str(item["id"]),
                        source=str(item.get("source", "")),
                        title=str(item.get("title", "")),
                    )
                    for item in items
                ),
            )
        )
    return tuple(questions)
