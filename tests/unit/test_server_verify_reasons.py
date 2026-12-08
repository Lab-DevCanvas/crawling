"""서버 검증이 **왜** 실패했는지가 알림까지 닿는지.

이 검사가 지키는 하나: 멈추는 자리는 이유를 `verification.log`에 남긴다. 이슈와 알림이 싣는
글이 그 파일에서 오기 때문이다. 남기지 않으면 받는 사람은 "검증이 실패했다"만 읽고, 그 글은
아무 행동도 부르지 못한다.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "server-verify.yml"
LEDGER = "verification.log"


def _steps() -> list[dict[str, object]]:
    document = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return list(document["jobs"]["verify"]["steps"])


def _scripts() -> list[tuple[str, str]]:
    return [
        (str(step.get("name", "이름 없는 단계")), str(step["run"]))
        for step in _steps()
        if isinstance(step.get("run"), str)
    ]


@pytest.mark.parametrize(("name", "script"), _scripts(), ids=lambda value: str(value)[:40])
def test_every_place_that_stops_says_why(name: str, script: str):
    """`exit 1` 옆에 이유가 없으면, 그 회차의 알림은 빈 글로 나간다."""
    if "exit 1" not in script:
        pytest.skip(f"{name}은 스스로 멈추지 않는다")

    stops = [line for line in script.splitlines() if line.strip() == "exit 1"]
    reasons = [line for line in script.splitlines() if LEDGER in line and "echo" in line]

    assert len(reasons) >= len(stops), (
        f"{name}: 멈추는 자리 {len(stops)}곳 가운데 {len(reasons)}곳만 이유를 남긴다"
    )


def test_the_report_survives_a_missing_log():
    """검증 단계 전에 멈춘 회차에는 그 파일이 없다 — 그때 보고 단계가 깨지면 이유가 사라진다."""
    report = next(script for name, script in _scripts() if "REPORT_EOF" in script)

    assert f"! -s {LEDGER}" in report, "파일이 없는 경우를 먼저 보지 않는다"
    assert report.index(f"! -s {LEDGER}") < report.index("REPORT_EOF"), (
        "여는 표시를 쓴 뒤에 검사하면 이미 늦다"
    )


def test_the_deployed_revision_is_read_through_a_marker():
    """`gcloud compute ssh`는 열쇠를 만드는 회차에 수다를 표준출력으로 쏟는다. 그 수다가
    리비전에 들러붙으면 멀쩡한 배포가 "손으로 올린 코드"로 읽힌다."""
    script = next(script for name, script in _scripts() if "deployed-revision" in script)

    assert "sed -n 's/^deployed-revision=//p'" in script, "표시로 골라내지 않는다"
    assert '-z "$deployed"' in script, "빈 값을 그대로 넘기면 비교가 뜻을 잃는다"


def test_the_history_is_fetched_whole():
    """얕은 복제에서는 '배포된 리비전이 저장소에 있는가'가 언제나 거짓이 된다 — 배포된
    리비전은 보통 main의 끝이 아니기 때문이다. 깊이를 돌려놓으면 그 판정이 조용히
    뒤집힌다."""
    checkout = next(step for step in _steps() if "checkout" in str(step.get("uses", "")))

    assert checkout.get("with", {}).get("fetch-depth") == 0, (
        "역사를 다 가져오지 않으면 리비전 비교가 늘 실패한다"
    )
