"""감사 기록 한 건 — **누가 언제 무엇을 어떻게** 했는가.

## 왜 로그만으로 부족한가

기계 안의 로그는 그 기계가 살아 있는 동안, 그 기계의 보관 정책만큼만 남는다. 기계를 바꾸거나
컨테이너를 갈아 끼우면 사라지고, 무엇보다 **기계마다 따로 쌓인다** — 수집은 한 기계, 색인은 다른
기계, 검색 요청은 또 다른 기계다. 한 사건을 좇으려면 세 곳을 열어야 한다.

감사 기록은 그 셋을 **한 곳에 같은 모양으로** 모은다. 알림이 들고 온 추적 식별자로 한 번에 꺼낼
수 있고, 하루 요약이 그것을 세어 "어제 무슨 일이 있었는가"를 만든다.

## 무엇을 남기는가 — 경계와 실패

남기는 것은 **경계**(요청 하나와 배치 회차)와 **모든 실패**다. 메서드 호출 하나하나를
남기지 않는 이유: 그 사슬은 실패한 순간의 역추적이 이미 들고 있고(알림 첨부로 나간다), 호출마다
쓰면 기록의 양이 일의 양에 비례해 커진다 — 그러면 보존 기간을 줄이게 되고, 줄이면 **지난주
사건을 못 보는** 쪽으로 기울어진다. 경계만 남기면 양이 사건 수에 비례한다.

## 왜 본문을 남기지 않는가

질문 글, 응답 본문, 공고 원문을 담지 않는다. 사람이 쓴 글이 섞이고, 그것이 보존 기간 동안
쌓이면 지우기 어려운 자리가 된다. 좇는 데 필요한 것은 "무엇을 했는가"이고 그것은 경로·대상
식별자·결과로 충분하다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


class AuditKind(Enum):
    """무엇의 경계인가.

    종류를 열거형으로 두는 이유: 글자로 두면 자리마다 다른 말이 들어가고(`request`/`http`/`api`),
    그러면 하루 요약이 세는 수가 종류를 놓친다 — 세다가 빠진 줄은 아무것도 실패시키지 않는다.

    **쓰는 자리가 없는 종류를 두지 않는다.** 하루 요약은 이 열거형을 순회해 줄을 만들므로, 아무도
    쓰지 않는 값은 요약에 **영원히 나타나지 않는 줄**을 약속한다. 그 약속을 읽은 사람은 그 경계가
    기록된다고 믿고 없는 기록을 찾는다. 선언(`deploy/observability.toml`)의 경계 목록과 이 열거형이
    같은지는 시험이 대조한다(`tests/unit/test_observability_policy.py`).
    """

    #: 공개 API가 받은 요청 하나. 끝만 남긴다 — 그 이유는 `src/api/services/request_audit.py`.
    REQUEST = "request"
    #: 배치 회차 하나(수집·색인·전수 색인·검색 동기화). 시작과 끝을 남긴다.
    ROUND = "round"
    #: 자동 수정 고리가 돈 회차 하나. 시작과 끝을 남긴다 — 끝을 적지 못하고 죽은 회차가
    #: 눈에 보여야 한다. 사람이 한 일과 가리는 수단이 이 종류와 `actor`다
    #: (`src/core/services/repair/ledger.py`).
    REPAIR = "repair"
    #: **읽지 못한 종류.** 쓰는 자리가 없다 — 저장된 문서의 종류 값을 알아보지 못했을 때만 이
    #: 값이 된다(`src/infra/repositories/audit_repository.py`). 흔히 쓰이는 종류를 기본값으로
    #: 두면 읽지 못했다는 사실이 그 종류에 섞여 사라지고, 요약은 그 기록을 요청으로 센다.
    UNKNOWN = "unknown"


class AuditOutcome(Enum):
    """그 경계가 어떻게 끝났는가."""

    STARTED = "started"
    OK = "ok"
    FAILED = "failed"


@dataclass(frozen=True)
class AuditEvent:
    """감사 기록 한 건."""

    at: datetime
    #: 한 사건을 기계 경계 넘어 엮는 글자. 비면 좇을 수 없다 — 그래서 빈 값도 "없음"으로
    #: 적어 남긴다(`scripts/orchestration/trace.py`의 `UNKNOWN`).
    trace_id: str
    kind: AuditKind
    #: 무엇을 했는가 — `GET /ai/search`, `index_changes.index` 같은 **짧고 고정된** 이름.
    #: 식별자나 질문 글을 여기 섞지 않는다(세는 쪽이 종류를 잃는다).
    action: str
    outcome: AuditOutcome
    #: 누가. 사람 요청이면 그 호출자, 기계가 스스로 한 일이면 비운다.
    actor: str = ""
    #: 어디서 돌았는가(기계 역할 이름). 세 기계가 한 곳에 쓰므로 이것이 없으면 섞인다.
    machine: str = ""
    duration_ms: int | None = None
    #: 수치와 짧은 사유. 본문·원문을 담지 않는다.
    detail: dict[str, object] = field(default_factory=dict)

    @property
    def failed(self) -> bool:
        return self.outcome is AuditOutcome.FAILED

    def as_document(self) -> dict[str, object]:
        """저장할 모양. 열거형은 **값으로** 적는다 — 이름을 바꿔도 옛 기록이 읽힌다."""
        return {
            "at": self.at,
            "trace_id": self.trace_id,
            "kind": self.kind.value,
            "action": self.action,
            "outcome": self.outcome.value,
            "actor": self.actor,
            "machine": self.machine,
            "duration_ms": self.duration_ms,
            "detail": self.detail,
        }
