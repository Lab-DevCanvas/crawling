"""
판정 화면이 주고받는 값의 모양 — 질문별 진행과 항목별 상태.

역할/범위: 모양만 정의한다. 만드는 쪽(`src/api/services/judgement_desk_service.py`)과 응답 모델로
옮기는 쪽(`src/api/presenters/judgement_desk_presenter.py`)이 둘 다 이것을 알아야 하는데,
presenter가 service를 import하지 못하므로(`scripts/check_layer_imports.py`) 둘 사이의 값은 여기 둔다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from src.core.services.evaluation.judgements import Judgement

State = Literal["unmarked", "settled", "conflicted"]


@dataclass(frozen=True)
class QuestionProgress:
    id: str
    text: str
    candidates: int
    settled: int
    conflicted: int
    unmarked: int


@dataclass(frozen=True)
class CandidateView:
    item_id: str
    source: str
    title: str
    state: State
    golden_label: str | None
    judgements: tuple[Judgement, ...]


@dataclass(frozen=True)
class QuestionView:
    id: str
    text: str
    candidates: tuple[CandidateView, ...]
