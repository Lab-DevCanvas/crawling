"""
연기 이미지 진입점의 계약 — **오케스트레이터 없이도 돈다.**

역할/범위: `tests/dags/stub/`의 두 진입점이 진짜 진입점의 출력 모양을 지키는지 본다. 회차 연기
테스트(`tests/dags/test_dag_run_smoke.py`)는 오케스트레이터와 컨테이너 실행 수단이 있는 환경에서만
도는데, 연기 이미지가 그 계약을 어기면 **그 테스트가 진짜 결함을 흉내내지 못한다.** 그 확인은
언제나 돌아야 하므로 여기 둔다.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from scripts.orchestration.containers import ENCODED_SUMMARY_FLAG, encode_summary

STUB_DIR = Path(__file__).resolve().parents[1] / "dags" / "stub"

#: 연기 기록기를 배선과 같은 모양으로 부르는 인자. 뒤에 부호화한 요약이 온다.
RECORD = (str(STUB_DIR / "record_pipeline_run.py"), ENCODED_SUMMARY_FLAG)

#: 연기 수집기가 내보내는 소스 이름. 이미지 안의 기본값과 같아야 한다.
STUB_SOURCES = ("alpha", "beta", "gamma")

#: 요약을 읽을 수 없을 때의 종료 코드 — 진짜 진입점과 같아야 한다.
MALFORMED_EXIT = 2


def test_the_stub_lists_only_names_on_the_list_channel():
    """연기 이미지가 그 경계를 어기면 테스트가 진짜 결함을 흉내내지 못한다."""
    result = subprocess.run(  # noqa: S603
        [sys.executable, str(STUB_DIR / "run_collectors.py"), "--list"],
        capture_output=True,
        check=True,
        encoding="utf-8",
        errors="replace",
    )

    assert result.stdout.split() == list(STUB_SOURCES)
    assert "stub" in result.stderr


def test_the_stub_record_refuses_a_summary_without_sources():
    """진짜 진입점과 같은 종료 코드로 거절해야 배선의 분기가 같은 모양으로 돈다."""
    result = subprocess.run(  # noqa: S603
        [sys.executable, *RECORD, encode_summary({"total": 1})],
        capture_output=True,
        check=False,
        encoding="utf-8",
        errors="replace",
    )

    assert result.returncode == 2


def test_the_stub_reports_a_count_on_the_output_the_wiring_reads():
    """배선은 성공한 수집의 출력에서 **건수**를 읽어 작업 로그로 내보낸다.

    연기 이미지가 건수를 적지 않으면 "0건이 보이는가"를 확인하는 회차 테스트가 아무것도
    확인하지 못한다.
    """
    result = subprocess.run(  # noqa: S603
        [sys.executable, str(STUB_DIR / "run_collectors.py"), "alpha"],
        capture_output=True,
        check=True,
        encoding="utf-8",
        errors="replace",
    )

    assert "건 수집 완료" in result.stdout


def test_a_source_can_be_made_to_collect_nothing():
    result = subprocess.run(  # noqa: S603
        [sys.executable, str(STUB_DIR / "run_collectors.py"), "beta"],
        capture_output=True,
        check=True,
        encoding="utf-8",
        errors="replace",
        env={"STUB_EMPTY_SOURCES": "beta", "PATH": ""},
    )

    assert "[beta] 0건 수집 완료" in result.stdout


def test_a_source_can_be_made_to_fail():
    """실패를 만들 수 없으면 "빨간불이 되는가"를 확인할 수 없다."""
    result = subprocess.run(  # noqa: S603
        [sys.executable, str(STUB_DIR / "run_collectors.py"), "beta"],
        capture_output=True,
        check=False,
        encoding="utf-8",
        errors="replace",
        env={"STUB_FAIL_SOURCES": "beta", "PATH": ""},
    )

    assert result.returncode == 1


def test_the_stub_record_accepts_a_summary_with_sources():
    summary = {"sources": [{"source": "alpha", "ok": True}], "total": 1}
    result = subprocess.run(  # noqa: S603
        [sys.executable, *RECORD, encode_summary(summary)],
        capture_output=True,
        check=True,
        encoding="utf-8",
        errors="replace",
    )

    assert "1건 기록" in result.stdout


def test_the_stub_record_refuses_text_that_is_not_a_summary():
    result = subprocess.run(  # noqa: S603
        [sys.executable, *RECORD, "요약아님"],
        capture_output=True,
        check=False,
        encoding="utf-8",
        errors="replace",
    )

    assert result.returncode == MALFORMED_EXIT
