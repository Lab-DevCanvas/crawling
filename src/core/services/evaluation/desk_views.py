"""
판정 화면이 주고받는 값의 모양 — 질문별 진행과 항목별 상태.

역할/범위: 모양만 정의한다. 만드는 쪽(서비스)과 응답 모델로 옮기는 쪽(presenter)이 둘 다 이것을
알아야 하는데, presenter가 service를 import하지 못하므로(`scripts/check_layer_imports.py`) 둘
사이의 값은 여기 둔다.

**판정 화면과 평가 작업대가 같은 모양을 쓴다.** 둘이 하는 일이 같기 때문이다 — 질문마다 후보를
늘어놓고 사람이 값을 매긴다. 모양을 따로 두면 한쪽만 고쳐진다.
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


@dataclass(frozen=True)
class QuestionRow:
    """작업대의 질문 목록 한 줄.

    진행 수 셋(확정·충돌·미표시)을 함께 담는 이유: 그것이 **일이 남은 곳**이고, 그것 없이는
    팀원이 무엇을 해야 하는지 알 수 없다.
    """

    question_id: str
    text: str
    intent: str
    status: str
    author: str
    gating: bool
    expects_empty: bool
    candidates: int
    settled: int
    conflicted: int
    unmarked: int
    #: 보는 사람이 이 질문을 올릴 수 있는가(작성자가 아닌 한 사람).
    promotable: bool


@dataclass(frozen=True)
class Overview:
    """첫 화면의 진행도. 목표 대비 어디까지 왔는가."""

    #: 관문에 쓰이는(품질로 올라간) 질문 수.
    gating_approved: int
    #: 지표판 전용으로 올라간 질문 수. 하나도 없으면 회차가 거절한다.
    panel_only_approved: int
    drafts: int
    #: 내가 올려 줄 차례인 초안 수(작성자가 내가 아닌 것).
    promotion_queue: int
    #: 두 사람이 다르게 매겨 갈린 항목 수. 질문을 고쳐야 하는 신호다.
    conflicts: int
    #: 정답집의 목표 규모(docs/evaluation-design.md 2.1절).
    target: int
