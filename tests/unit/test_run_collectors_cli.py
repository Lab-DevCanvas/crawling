"""
`scripts/run_collectors.py`의 CLI 인자 처리와 종료 코드 계약 테스트.

역할/범위: 인자에 따라 어느 실행 함수를 부르고 어떤 종료 코드로 끝나는지만 검증한다. 실제 수집과
적재 동작은 `crawl_runner`의 몫이라 여기서는 monkeypatch로 대체한다(그쪽 검증은
tests/unit/test_crawl_runner.py).

종료 코드가 계약인 이유: 배포 서버의 `cron/collect_all.sh`가 소스별 컨테이너의 종료 코드로
성공/실패를 센다. 여기서 코드가 바뀌면 cron 로그의 실패 집계가 조용히 틀어진다.
"""

import importlib.util
import sys
from pathlib import Path

import pytest

from src.shared.errors.crawl import SourceDisabledError, UnknownSourceError

CRAWLING_ROOT = Path(__file__).resolve().parents[2]


def _load_module():
    """`scripts/`는 패키지가 아니라 파일 경로로 직접 로드한다(scripts/checks/만 패키지다)."""
    path = CRAWLING_ROOT / "scripts" / "run_collectors.py"
    spec = importlib.util.spec_from_file_location("run_collectors_under_test", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def cli(monkeypatch):
    module = _load_module()
    # DB에 붙지 않게 조립 지점을 전부 대체한다.
    monkeypatch.setattr(module, "get_batch_db", lambda: object())
    monkeypatch.setattr(module, "ensure_indexes", lambda db=None: None)
    monkeypatch.setattr(module, "MongoCrawlStorage", lambda db, retry=None: object())
    # 시험 프로세스의 신호 처리를 바꾸지 않는다.
    monkeypatch.setattr(module, "watch_limits", lambda: None)
    return module


def test_list_prints_source_names_without_touching_db(cli, monkeypatch, capsys):
    monkeypatch.setattr(cli, "build_collectors", lambda: {"saramin": object(), "allcon": object()})
    monkeypatch.setattr(cli, "get_batch_db", lambda: pytest.fail("--list는 DB에 연결하면 안 된다"))

    assert cli.main(["--list"]) == 0
    assert capsys.readouterr().out.split() == ["saramin", "allcon"]


def test_single_source_success_returns_zero(cli, monkeypatch, capsys):
    monkeypatch.setattr(
        cli, "run_source", lambda storage, source: {"raw_count": 3, "common_count": 2}
    )
    assert cli.main(["saramin"]) == 0
    assert "saramin: raw 3건, common 2건" in capsys.readouterr().out


def test_unknown_source_returns_two(cli, monkeypatch):
    def _raise(storage, source):
        raise UnknownSourceError(source)

    monkeypatch.setattr(cli, "run_source", _raise)
    assert cli.main(["nope"]) == 2


def test_disabled_source_is_not_a_failure(cli, monkeypatch, capsys):
    """운영자가 끈 소스는 고장이 아니다 — cron 로그에서 '깨진 소스'와 구분돼야 한다."""

    def _raise(storage, source):
        raise SourceDisabledError(source)

    monkeypatch.setattr(cli, "run_source", _raise)
    assert cli.main(["saramin"]) == 0
    assert "비활성화해 건너뜀" in capsys.readouterr().out


def test_single_source_failure_returns_one(cli, monkeypatch):
    def _raise(storage, source):
        raise RuntimeError("boom")

    monkeypatch.setattr(cli, "run_source", _raise)
    assert cli.main(["saramin"]) == 1


def test_run_all_returns_one_when_any_source_failed(cli, monkeypatch):
    monkeypatch.setattr(
        cli,
        "run_all",
        lambda storage, *, posters: {"results": {}, "failures": {"bokjiro": "429"}, "skipped": []},
    )
    assert cli.main([]) == 1


def test_run_all_returns_zero_when_all_succeeded(cli, monkeypatch):
    monkeypatch.setattr(
        cli,
        "run_all",
        lambda storage, *, posters: {
            "results": {"saramin": {"raw_count": 1, "common_count": 1}},
            "failures": {},
            "skipped": [],
        },
    )
    assert cli.main([]) == 0


@pytest.mark.parametrize("argv", [["--nope"], ["a", "b"]])
def test_bad_usage_returns_two(cli, argv):
    assert cli.main(argv) == 2


def test_disabled_sources_are_listed_separately_from_failures(cli, monkeypatch, capsys):
    """끈 소스를 성공 목록에 섞으면 cron 로그만 보고는 "왜 안 돌았는지"를 알 수 없다."""
    monkeypatch.setattr(
        cli,
        "run_all",
        lambda storage, *, posters: {
            "results": {"saramin": {"raw_count": 1, "common_count": 1}},
            "failures": {},
            "skipped": ["bokjiro", "applyhome"],
        },
    )

    assert cli.main([]) == 0
    out = capsys.readouterr().out

    assert "건너뛴 소스: bokjiro, applyhome" in out
    assert "전체 소스 성공(비활성화된 소스 제외)" in out


def test_a_crash_leaves_the_place_it_happened(cli, monkeypatch, capsys):
    """사유 한 줄만 남기면 자동 수정 고리가 어느 코드를 읽어야 하는지 알 수 없다."""

    def _raise(storage, source):
        raise ValueError("형식이 다르다")

    monkeypatch.setattr(cli, "run_source", _raise)
    assert cli.main(["saramin"]) == 1

    err = capsys.readouterr().err
    assert "Traceback (most recent call last)" in err
    assert "in _raise" in err


def test_request_addresses_are_not_logged(cli, monkeypatch):
    """공공 API는 인증키를 주소에 싣는다. HTTP 클라이언트의 요청 로그가 켜져 있으면 키가 남는다."""
    import logging

    monkeypatch.setattr(cli, "build_collectors", lambda: {})
    logging.getLogger("httpx").setLevel(logging.NOTSET)
    cli.main(["--list"])
    assert not logging.getLogger("httpx").isEnabledFor(logging.INFO)
