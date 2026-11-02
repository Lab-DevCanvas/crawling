"""`scripts/run_refinement.py`의 인자 처리·조립 분기·종료 코드 계약 테스트.

역할/범위: 정제 자체는 `run_refinement_batch()`의 몫이라 여기서는 monkeypatch로 대체한다
(그쪽 검증은 tests/unit/test_refinement_runner.py). 이 파일이 고정하는 것은 **사람이 터미널에서
준 인자가 배치에 어떤 값으로 전달되는지**와 **잘못 쓴 인자가 실패로 끝나는지**다.

왜 그게 계약인가: 모든 정제 단계가 AI 호출이라 건당 비용이 든다. `--force`가 전달되지 않으면
다시 정제해 달라는 요청이 조용히 무시되고, 반대로 오타 난 옵션이 소스 이름으로 읽히면 대상이
없는 채 배치가 성공으로 끝난다 — 둘 다 아무 경고 없이 일어난다. 구조화 저장소 분기도 같다:
접속 문자열이 없을 때 멈추면 안 되고, 있는데 기록을 건너뛰면 안 된다.
"""

from __future__ import annotations

import importlib.util
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

from src.core.services.refinement.refinement_runner import RefinementBatchSummary

CRAWLING_ROOT = Path(__file__).resolve().parents[2]


def _load_module():
    """`scripts/`는 패키지가 아니라 파일 경로로 직접 로드한다(scripts/checks/만 패키지다)."""
    path = CRAWLING_ROOT / "scripts" / "run_refinement.py"
    spec = importlib.util.spec_from_file_location("run_refinement_under_test", path)
    module = importlib.util.module_from_spec(spec)
    assert spec is not None and spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def cli(monkeypatch):
    """DB·AI·구조화 저장소 조립을 전부 대체한 상태의 모듈과, 배치에 전달된 인자 기록."""
    module = _load_module()
    calls: list[dict] = []

    def _fake_batch(activity_repo, raw_reader, **kwargs):
        calls.append(kwargs)
        return RefinementBatchSummary()

    monkeypatch.setattr(module, "get_batch_db", lambda: object())
    monkeypatch.setattr(module, "ActivityRepository", lambda db: object())
    monkeypatch.setattr(module, "MongoRawDocumentReader", lambda db: object())
    monkeypatch.setattr(module, "AnthropicSchemaGuidedText", lambda key, model: object())
    monkeypatch.setattr(module, "StructuredExtractor", lambda capability: object())
    monkeypatch.setattr(module, "run_refinement_batch", _fake_batch)
    monkeypatch.setattr(module.pg_engine, "is_configured", lambda: False)
    module.calls = calls
    return module


def _run(module, monkeypatch, argv: list[str]) -> None:
    monkeypatch.setattr(sys, "argv", ["run_refinement.py", *argv])
    module.main()


def test_force_flag_reaches_the_batch(cli, monkeypatch, capsys):
    """전달되지 않으면 "다시 정제해 달라"는 요청이 조용히 무시된다."""
    _run(cli, monkeypatch, ["--force"])

    assert cli.calls[0]["force"] is True
    assert cli.calls[0]["sources"] is None
    # 비용이 드는 실행이므로 사람이 그 사실을 보고 중단할 수 있어야 한다.
    assert "--force" in capsys.readouterr().out


def test_without_force_the_skip_judgement_stays_on(cli, monkeypatch, capsys):
    _run(cli, monkeypatch, [])

    assert cli.calls[0]["force"] is False
    assert "--force" not in capsys.readouterr().out


def test_source_names_are_passed_through_and_force_is_not_one_of_them(cli, monkeypatch):
    _run(cli, monkeypatch, ["--force", "saramin", "allcon"])

    assert cli.calls[0]["sources"] == ["saramin", "allcon"]
    assert cli.calls[0]["force"] is True


def test_unknown_option_fails_before_calling_the_batch(cli, monkeypatch, capsys):
    """오타 난 옵션이 소스 이름으로 읽히면 대상 0건으로 배치가 성공해 버린다."""
    monkeypatch.setattr(sys, "argv", ["run_refinement.py", "--froce"])

    with pytest.raises(SystemExit) as exit_info:
        cli.main()

    assert exit_info.value.code == 2
    assert cli.calls == []
    assert "--froce" in capsys.readouterr().err


def test_missing_database_url_skips_the_structured_store_without_stopping(cli, monkeypatch, capsys):
    """쓰지 않는 경로 때문에 정제 배치 전체가 멈추면 안 된다."""
    _run(cli, monkeypatch, [])

    assert "opportunity_repo" not in cli.calls[0]
    assert "DATABASE_URL이 없어" in capsys.readouterr().out


def test_configured_database_url_writes_to_the_structured_store(cli, monkeypatch, capsys):
    """접속 문자열이 있는데 기록을 건너뛰면 구조화 저장소가 조용히 비어 있게 된다."""
    session = object()
    repo = object()

    @contextmanager
    def _scope():
        yield session

    monkeypatch.setattr(cli.pg_engine, "is_configured", lambda: True)
    monkeypatch.setattr(cli.pg_engine, "session_scope", _scope)
    monkeypatch.setattr(cli, "PostgresOpportunityRepository", lambda given: repo)

    _run(cli, monkeypatch, [])

    assert cli.calls[0]["opportunity_repo"] is repo
    assert "DATABASE_URL이 없어" not in capsys.readouterr().out


def test_skip_reasons_are_reported_separately(cli, monkeypatch, capsys):
    """구조화 추출 실패와 카테고리 분류 실패를 합쳐 보고하면 운영 모니터링에 사각지대가 생긴다."""
    monkeypatch.setattr(
        cli,
        "run_refinement_batch",
        lambda *args, **kwargs: RefinementBatchSummary(
            processed=3,
            skipped_no_raw=["a"],
            skipped_no_text=["b"],
            skipped_parse_error=["c"],
            skipped_api_error=["d"],
            category_skipped_no_text=["e"],
            category_skipped_parse_error=["f"],
            category_skipped_api_error=["g"],
            skipped_unchanged=["h"],
            version_bumped=["i"],
        ),
    )

    _run(cli, monkeypatch, [])
    out = capsys.readouterr().out

    assert "raw 문서를 못 찾아 건너뜀: 1건" in out
    assert "정제할 텍스트가 없어 건너뜀: 1건" in out
    assert "AI 응답 파싱 실패로 건너뜀(REVIEW_REQUIRED 후보): 1건" in out
    assert "AI API 호출 자체가 실패해 건너뜀(재시도 대상): 1건" in out
    assert "카테고리 분류 실패로 건너뜀: 3건" in out
    assert "raw가 안 바뀌어 재추출 생략: 1건" in out
    assert "버전이 오름: 1건" in out


def test_quiet_summary_when_nothing_was_skipped(cli, monkeypatch, capsys):
    """건너뛴 것이 없으면 0건 줄을 늘어놓지 않는다 — 읽히지 않는 보고가 된다."""
    _run(cli, monkeypatch, [])
    out = capsys.readouterr().out

    assert "건너뜀" not in out
    assert "품질 게이트" in out
