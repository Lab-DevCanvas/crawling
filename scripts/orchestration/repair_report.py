"""
자동 수정 고리가 고치지 못한 고장의 **진단 리포트** — 사람이 이어서 처리할 내용을 정리한다.

역할/범위: 고리를 깨운 이벤트와 고리가 멈춘 사유를 받아 "증상 / 확인한 것과 근거 / 모르는 것 /
시도한 것 / 다음 행동" 다섯 항목의 글을 만든다. 보내는 일은 `auto_repair.announce`가 한다.

## 복구를 자동으로 실행하지 않는 이유

고리가 멈추는 원인(결제, 한도, 외부 사이트 장애, 디스크, 토큰 만료)마다 확인했는데, 원인을
악화시키지 않는다고 확신할 수 있는 자동 작업이 없다. 컨테이너 재시작은 사용자 요청을 끊고, 디스크
정리는 되돌릴 이미지를 지울 수 있으며, 일시적인 장애는 다음 예약 회차가 다시 실행한다. 그래서
다음 행동을 글로만 적는다.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

NEWLINE = chr(10)

#: 환경 문제로 판정된 이벤트의 HTTP 상태별 다음 행동.
_BY_STATUS: dict[int, str] = {
    402: "외부 제공자의 결제 상태와 잔액을 확인한다.",
    408: "같은 작업의 다음 회차 결과를 본다. 이어서 실패하면 대상 서버의 응답 시간을 확인한다.",
    429: "외부 제공자의 사용 한도를 확인한다. 한도가 초기화된 뒤 실패한 작업을 다시 실행한다.",
    502: "외부 서비스의 상태를 확인한다. 복구됐으면 실패한 작업을 다시 실행한다.",
    503: "연결 대상(데이터베이스·검색 서버·외부 API)이 응답하는지 확인한다.",
    504: "외부 서비스의 상태를 확인한다. 복구됐으면 실패한 작업을 다시 실행한다.",
    507: "그 기계의 디스크 사용량을 확인한다(docs/deployment-gcp.md의 디스크 점검 절차).",
    511: "그 기계의 네트워크 인증 상태를 확인한다.",
}


@dataclass(frozen=True)
class _Guide:
    """멈춘 사유별로 정해져 있는 내용."""

    unknown: str
    tried: str
    next_action: str


_GUIDES: dict[str, _Guide] = {
    "environment": _Guide(
        "외부 원인이 언제 해소되는지, 같은 원인으로 실패한 다른 작업이 있는지",
        "수정하지 않았다. 코드를 고쳐서 해결되는 종류가 아니라고 규칙으로 판정했고 모형은 "
        "부르지 않았다.",
        "실패한 작업의 로그에서 어느 외부 서비스가 실패했는지 확인한다.",
    ),
    "refused": _Guide(
        "거절 뒤에 실제 결함이 있는지",
        "수정하지 않았다.",
        "위 사유를 읽고 사람이 고칠 것인지 판단한다.",
    ),
    "cannot_start": _Guide(
        "원래 고장의 원인 — 진단을 시작하지 못했다",
        "시작 조건만 확인했다. 수정하지 않았다.",
        "위에 적힌 조건을 갖춘다. 수집 서버의 준비는 배포가 하므로 CI 배포를 다시 실행하면 "
        "복구된다. 토큰 문제면 비밀값 저장소의 값을 먼저 바꾼다.",
    ),
    "crashed": _Guide(
        "회차가 어디까지 진행됐는지",
        "회차를 실행했으나 결과를 받지 못했다.",
        "위 출력에서 종료 원인을 확인한다. 종료 코드 124는 시간 초과, 137은 메모리 부족이다. "
        "`repair/`로 시작하는 열린 PR이 있는지도 확인한다.",
    ),
    "suite_dirty": _Guide(
        "원래 고장의 원인 — 기준이 되는 시험이 이미 실패해 수정 결과를 확인할 수 없다",
        "수정 전 전체 시험을 한 번 실행했다. 수정은 남기지 않았다.",
        "위 시험이 main의 CI에서도 실패하는지 확인한다. CI에서는 통과하면 고리 이미지의 환경이 "
        "CI와 다른 것이다.",
    ),
    "blocked": _Guide(
        "모형의 수정안이 맞았는지",
        "수정안을 만들었으나 허용 범위를 벗어나 적용하지 않았다.",
        "위 사유를 읽고 사람이 고친다.",
    ),
    "not_merged": _Guide(
        "수정안이 원래 고장을 해결했는지",
        "수정안을 만들고 시험했으나 병합 조건을 채우지 못해 되돌렸다.",
        "위 사유를 읽고 사람이 고친다.",
    ),
    "not_integrated": _Guide(
        "수정안이 원래 고장을 해결했는지",
        "수정안을 만들어 시험을 통과했으나 병합하지 않았다.",
        "PR이 있으면 CI 실패 내용을 확인하고 이어서 고치거나 닫는다.",
    ),
    "escalate": _Guide(
        "지금 실행 중인 커밋에서 원래 고장이 해소됐는지",
        "수정을 병합했고 배포·검증 결과를 확인했다.",
        "위 실행 기록을 열어 실패한 단계를 확인한다. 수정을 되돌려야 하면 PR 화면의 Revert로 "
        "되돌리는 PR을 만든다.",
    ),
    "reverted": _Guide(
        "원래 고장의 원인",
        "상한까지 수정을 병합했으나 검증을 통과하지 못해 모두 되돌렸고, 되돌린 상태는 검증을 "
        "통과했다.",
        "원래 고장을 사람이 고친다. 고리가 시도한 PR에 수정 내용이 남아 있다.",
    ),
}


def _symptom(event: dict[str, object]) -> str:
    where = ".".join(str(event[key]) for key in ("dag", "task") if event.get(key))
    what = " ".join(str(event[key]) for key in ("code", "exception") if event.get(key))
    status = event.get("http_status")
    line = f"{where or '(작업 이름 없음)'}에서 {what or '종류를 알 수 없는 오류'}가 발생했다"
    if status:
        line += f"(HTTP {status})"
    message = str(event.get("message") or "").strip()
    return f"{line}: {message[:300]}" if message else line


def diagnose(
    event: dict[str, object],
    stopped_by: str,
    evidence: Sequence[str],
) -> str:
    """다섯 항목의 글. `stopped_by`는 고리가 멈춘 사유의 이름이다."""
    guide = _GUIDES.get(stopped_by, _GUIDES["crashed"])
    next_action = guide.next_action
    status = event.get("http_status")
    if stopped_by == "environment" and isinstance(status, int):
        next_action = _BY_STATUS.get(status, next_action)
    confirmed = [f"- {line}" for line in evidence if line.strip()] or ["- 없음"]
    return NEWLINE.join(
        [
            f"**증상**: {_symptom(event)}",
            "**확인한 것과 근거**:",
            *confirmed,
            f"**모르는 것**: {guide.unknown}",
            f"**시도한 것**: {guide.tried}",
            f"**다음 행동**: {next_action}",
        ]
    )
