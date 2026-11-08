"""
JudgementRepositoryPort — 사람이 매긴 판정을 담고 읽는 추상 인터페이스.
`src/core/ports/activity_repository.py`와 동일한 목적/설계 근거(`docs/architecture.md` 참고).

## 왜 추가만 하는가

저장소는 판정을 **고치거나 지우는 메서드를 갖지 않는다.** 같은 항목을 두 사람이 다르게 매겼을 때
나중 판정이 앞 판정을 덮어쓰면 "의견이 갈렸다"는 기록 자체가 사라지고, 그 갈림이 질문이 모호하다는
신호라는 점(`docs/evaluation-platform.md` 3.3절)도 함께 사라진다. 같은 사람이 생각을 바꾼 경우는
접는 쪽(`fold`)이 사람별 마지막 판정만 세므로 지울 필요가 없다.
"""

from typing import Protocol

from src.core.services.evaluation.judgements import Judgement


class JudgementRepositoryPort(Protocol):
    def add(self, judgement: Judgement) -> None: ...

    def list_for_question(self, question_id: str) -> list[Judgement]: ...

    def list_all(self) -> list[Judgement]: ...

    def question_ids(self) -> list[str]: ...
