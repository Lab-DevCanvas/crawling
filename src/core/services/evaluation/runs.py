"""
작업대가 깨울 수 있는 **회차의 목록과 값** — 순수 로직.

역할/범위: 어느 DAG를 깨울 수 있고 그 회차가 어떤 값을 받는지 정한다. 깨우는 일은 Port 뒤에
있고(`src/core/ports/orchestrator.py`), 값의 뜻은 각 DAG의 머리말이 소유한다.

## 허용 목록을 두는 이유

작업대에는 **인증이 없다.** 어느 DAG든 깨울 수 있게 두면 주소를 아는 누구나 전수 재색인(몇
시간)이나 수집을 돌릴 수 있다. 그 둘은 이 화면이 하기로 한 일이 아니고, 돌면 운영 데이터와
공급자 한도에 바로 영향을 준다.

그래서 **평가 회차만** 허용한다. 목록에 없는 이름은 구현에 닿기 전에 거절한다 — 구현에서
거절하면 그 판단이 저장 기술 쪽에 생기고, 저장 기술을 바꿀 때 함께 옮겨야 한다.

## 값을 도메인이 거르는 이유

DAG의 `params`에 없는 열을 넘기면 Airflow는 조용히 무시한다. 그러면 사람은 한도를 5로 줄여
돌렸다고 믿는데 전체가 돈다 — 공급자 호출이 비용인 회차에서 그 오해는 바로 돈이다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from src.shared.errors.base import AppError


class RunNotAllowed(AppError):
    """작업대가 깨울 수 없는 회차다."""

    status_code = 400
    code = "RUN_NOT_ALLOWED"


class OrchestratorUnavailable(AppError):
    """오케스트레이터를 끼우지 못했다 — 주소나 자격증명이 없다."""

    status_code = 503
    code = "ORCHESTRATOR_UNAVAILABLE"


@dataclass(frozen=True)
class RunnableDag:
    """작업대에서 깨울 수 있는 회차 하나."""

    dag_id: str
    #: 사람이 읽는 이름.
    label: str
    #: 이 회차가 받는 값의 이름. 여기 없는 열은 버린다(머리말 참고).
    params: tuple[str, ...]
    #: 왜 이 회차를 화면에서 깨울 수 있게 두는가.
    why: str


#: 작업대가 깨울 수 있는 회차. **평가만** 있다 — 수집·전수 재색인·마케팅 게시는 여기 없다.
#:
#: 마케팅 회차가 빠진 것은 **빠뜨린 것이 아니다.** 그 회차는 바깥 플랫폼에 글을 올리고 그중
#: 하나는 건당 돈이 나간다. 인증 없는 화면에서 깨울 수 있게 두면 주소를 아는 누구나 게시를
#: 일으킬 수 있다 — 이 목록이 애초에 막기로 한 바로 그것이다. 사람이 손으로 돌려야 할 때는
#: Airflow 화면에서 깨운다(그쪽은 로그인이 걸려 있다).
RUNNABLE: Final[tuple[RunnableDag, ...]] = (
    RunnableDag(
        dag_id="build_golden_set",
        label="골든셋 생성",
        params=("limit", "candidates", "questions_only", "dry_run"),
        why="표의 행이 모자랄 때 사람이 같은 화면에서 더 만들 수 있어야 한다",
    ),
    RunnableDag(
        dag_id="gather_rag_evidence",
        label="RAG 검색 테스트",
        params=("variant", "limit", "gating_only"),
        why="조합을 갈아끼워 재 보는 일이 이 평가의 목적이고, 그 비교는 화면에서 본다",
    ),
    RunnableDag(
        dag_id="evaluate_pipelines",
        label="지표 측정·판정",
        params=("pipelines", "budget"),
        why="증거를 모은 뒤 숫자를 내는 일이라, 앞 단계와 같은 자리에서 눌러야 한다",
    ),
    RunnableDag(
        dag_id="evaluate_rag_suite",
        label="세 단계 이어서",
        params=(
            "stages",
            "variant",
            "limit",
            "candidates",
            "questions_only",
            "gating_only",
            "budget",
        ),
        why="개별로도 합쳐서도 돌릴 수 있어야 한다는 요구가 이 회차다",
    ),
    RunnableDag(
        dag_id="evaluate_variants",
        label="조합 둘 견주기",
        params=("variants", "dataset", "limit"),
        why="이미 있는 비교 회차다. 화면에 결과 탭이 있으므로 깨우는 자리도 같이 둔다",
    ),
)

_BY_ID: Final = {dag.dag_id: dag for dag in RUNNABLE}


def allowed(dag_id: str) -> RunnableDag:
    """깨울 수 있는 회차인지 보고 그 선언을 돌려준다. 아니면 거절한다."""
    found = _BY_ID.get(dag_id.strip())
    if found is None:
        raise RunNotAllowed(
            f"작업대에서 깨울 수 없는 회차다: '{dag_id}' —"
            f" 깨울 수 있는 회차: {', '.join(sorted(_BY_ID))}"
        )
    return found


def clean_conf(dag_id: str, conf: dict[str, object]) -> dict[str, object]:
    """그 회차가 받는 값만 남긴다.

    모르는 열을 **버리고 거절하지 않는** 이유: 화면이 모든 회차에 같은 양식을 쓰므로, 한
    회차에만 있는 열이 다른 회차에 함께 올 수 있다. 거절하면 양식을 회차마다 갈라야 하고,
    그러면 회차를 하나 더할 때 화면도 고쳐야 한다.

    다만 **버린 사실을 조용히 두지 않는다** — 돌려주는 표에 없는 열은 사람이 화면에서 그 회차의
    값 목록과 대조할 수 있다(`RunnableDag.params`를 함께 내보낸다).
    """
    declared = set(allowed(dag_id).params)
    return {name: value for name, value in conf.items() if name in declared}
