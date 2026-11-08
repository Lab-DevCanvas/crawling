"""
질문과 후보를 담고 읽는 추상 인터페이스 — 정답집을 **만드는 쪽**의 저장 계약.

같은 목적·근거는 `src/core/ports/judgement_repository.py`와 같다(`docs/architecture.md`).

## 왜 질문은 고칠 수 있고 판정은 못 고치는가

판정은 **의견**이라 덮어쓰면 갈렸다는 사실이 사라진다. 질문은 **기준**이고, 올라가기 전의 초안은
아직 아무도 그것으로 판정하지 않았으므로 고치는 것이 옳다. 올라간 뒤에는 고치지 못하게 막는
일을 규칙(`src/core/services/evaluation/questions.py`)이 한다 — 문구가 바뀌면 그 질문에 매긴
판정의 뜻이 함께 바뀐다.

## 후보는 지울 수 없다

사람이 담은 후보를 지우면 "그 사람이 이것을 정답이라 보았다"는 기록이 사라진다. 잘못 담았으면
X로 판정하면 된다 — 그쪽이 기록을 남기면서 같은 일을 한다.
"""

from typing import Protocol

from src.core.services.evaluation.candidate_terms import RawMatch
from src.core.types.golden import Candidate, GoldenQuestion, Question, QuestionStatus


class QuestionRepositoryPort(Protocol):
    def add(self, question: Question) -> None: ...

    def replace(self, question: Question) -> None:
        """질문 하나를 바뀐 값으로 덮는다. 전이가 옳은지는 규칙이 판정한 뒤에 부른다."""
        ...

    def get(self, question_id: str) -> Question | None: ...

    def list_by_status(self, *statuses: QuestionStatus) -> list[Question]:
        """상태로 고른 질문. 인자가 없으면 전부."""
        ...


class CandidateRepositoryPort(Protocol):
    def add(self, candidate: Candidate) -> None:
        """후보 하나를 담는다. 같은 (질문, 항목)이 이미 있으면 **아무 일도 하지 않는다** —
        기계가 뽑은 뒤 사람이 같은 항목을 담는 일이 정상이고, 그때 먼저 담긴 출처를 지우면
        "기계가 찾았는가"를 나중에 가릴 수 없다."""
        ...

    def list_for_question(self, question_id: str) -> list[Candidate]: ...

    def count_for_question(self, question_id: str) -> int: ...


class RawSweepPort(Protocol):
    """원본 수집문서를 어휘로 훑는 자리.

    색인이 아니라 **원장**을 훑는 이유는 `candidate_terms.py` 머리말에 있다 — 색인으로 뽑으면
    기계가 못 찾는 것은 후보가 되지 못하고, 그러면 그 결함이 정답집에서 구조적으로 보이지 않는다.
    """

    def sweep(self, terms: list[str], *, limit_per_source: int) -> list[RawMatch]:
        """용어 하나라도 맞는 문서. **읽기만** 한다."""
        ...


class GoldenSetPort(Protocol):
    """평가가 **읽는** 정답집 — 품질로 올라간 질문과 접힌 판정.

    왜 Port인가: 회차는 정답집이 어디에 사는지 몰라야 한다. 파일에서 데이터베이스로 옮기는
    동안에도 지표 코드는 바뀌지 않았고, 그것이 이 경계를 둔 값이다.

    **폐기된 질문과 초안은 돌려주지 않는다.** 초안은 아직 아무도 보지 않은 것이고, 폐기된 질문은
    지표에서 빠진다(판정은 남는다 — 왜 버렸는지 되짚을 수 있어야 하므로).
    """

    def rag_questions(self) -> tuple[GoldenQuestion, ...]: ...
