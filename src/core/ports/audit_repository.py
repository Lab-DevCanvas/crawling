"""감사 기록을 담고 꺼내는 계약.

## 왜 기록 실패가 부르는 쪽을 실패시키지 않는가

감사 기록은 **일을 설명하는 것**이고 일 자체가 아니다. 원장이 느리거나 죽었다고 사용자 요청을
500으로 바꾸면, 고칠 곳이 아닌 곳에 빨간불이 켜지고 사용자는 멀쩡한 기능을 쓸 수 없게 된다.

그래서 구현은 예외를 올리지 않는다. 대신 **남기지 못했다는 사실을 로그에 남긴다** — 그마저
없으면 "조용한 원장"이 "일이 없었다"로 읽힌다.
"""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from src.core.types.audit_event import AuditEvent


class AuditRepositoryPort(Protocol):
    """감사 기록 한 벌."""

    def record(self, event: AuditEvent) -> None:
        """한 건을 남긴다. **예외를 올리지 않는다.**"""
        ...

    def since(self, moment: datetime, *, limit: int = 200) -> tuple[AuditEvent, ...]:
        """그 시각 이후의 기록 — 최근 것부터."""
        ...

    def tally(self, moment: datetime) -> dict[str, int]:
        """그 시각 이후를 `종류:결과`로 센 표.

        세는 일을 원장 쪽에 두는 이유: 하루 요약이 기록을 전부 끌어와 세면 하루치를 메모리에
        올린다. 세는 것은 저장소가 훨씬 잘하는 일이다.
        """
        ...
