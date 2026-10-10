"""`scripts/check_*.py` CLI 껍데기의 종료 코드·출력 스트림 계약 테스트.

왜 필요한가: 이 껍데기들은 커버리지 하한의 측정 대상이 아니다(`pyproject.toml`의
`[tool.coverage.run] omit` — 판정은 `scripts/checks/`가 갖고 커버리지도 그쪽에서 측정된다).
그래서 숫자만으로는 껍데기가 썩는 것을 알 수 없다. 종료 코드가 뒤집히거나, 위반을 stdout에만
찍거나(CI 로그에서 묻힌다), `main()`의 반환값을 프로세스 종료 코드로 내보내지 않아도 하한은
그대로다. 그 셋을 여기서 막는다 — 제외와 이 테스트는 모순이 아니다. 테스트가 계약을 지키고,
제외는 import 보일러플레이트로 하한이 부풀지 않게 한다.

대상 목록은 손으로 적지 않고 `scripts/check_*.py`를 glob으로 모은다 — 검사기를 새로 만들면
자동으로 이 계약에 들어오고, 판정 함수의 반환 모양이 기존과 다르면 통과가 아니라 실패한다.

판정 로직 자체는 여기서 보지 않는다(그쪽 테스트는 `tests/unit/test_layer_imports.py` 등 검사기별
파일이 갖는다) — 여기서는 "판정 결과를 어떻게 바깥으로 내보내는가"만 고정한다.
"""

from __future__ import annotations

import importlib.util
import inspect
import sys
from pathlib import Path

import pytest

from src.shared.config import Settings

CRAWLING_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = CRAWLING_ROOT / "scripts"

#: 검사 대상. 손으로 적지 않는다 — 적으면 새 검사기가 조용히 빠진다.
SHELLS = sorted(path.name for path in SCRIPTS_DIR.glob("check_*.py"))

#: 판정 함수가 돌려줄 "위반 없음" / "위반 있음" 값. 대부분 위반 문자열 리스트다.
DEFAULT_RETURNS = ([], ["위반 샘플"])

#: 반환 모양이 리스트가 아닌 검사기만 적는다. 준비 상태 보고는 (출력할 줄, 빠뜨린 기능)을 준다.
RETURNS: dict[str, tuple[object, object]] = {
    "check_env_readiness.py": (
        (["  - ai_search: 켜짐"], []),
        (["  - ai_search: 꺼짐"], ["ai_search"]),
    ),
}

#: 자격증명이 없으면 "건너뜀"으로 0을 돌려주는 검사기는, 그 경로를 피해야 계약을 볼 수 있다.
#: 부분 구현 더블이 아니라 실제 `Settings`를 쓴다 — 더블은 필드가 늘어날 때 조용히 어긋난다.
SETTINGS: dict[str, Settings] = {
    "check_infisical_parity.py": Settings(
        _env_file=None,
        infisical_project_id="proj",
        infisical_client_id="client",
        infisical_client_secret="secret",
    ),
}


def _load(name: str):
    """`scripts/`는 패키지가 아니라 파일 경로로 직접 로드한다(`scripts/checks/`만 패키지다)."""
    path = SCRIPTS_DIR / name
    spec = importlib.util.spec_from_file_location(f"{path.stem}_cli_under_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _delegate_names(module) -> list[str]:
    """껍데기가 `scripts/checks/`에서 가져온 판정 함수 이름들."""
    names = [
        name
        for name, value in vars(module).items()
        if callable(value) and getattr(value, "__module__", "").startswith("scripts.checks")
    ]
    assert names, f"{module.__name__}: `scripts/checks/`의 판정 함수를 import하지 않았다"
    return names


#: 위반 값을 출력에 **그대로** 싣는 검사기 — 그것만 "내용이 stderr에 있는지"를 볼 수 있다.
#:
#: 기본값을 "본다"로 두는 이유: 검사기를 새로 만들면 여기 적지 않아도 검사 대상에 들어오고,
#: 출력 모양이 다르면 그 자리에서 실패해 사람이 판단하게 된다. 반대로 두면 빠뜨린 검사기가
#: 조용히 검사 밖에 남는다.
_VIOLATION_NOT_PRINTED_VERBATIM = frozenset({"check_env_readiness.py"})
_VIOLATION_IS_PRINTED = frozenset(SHELLS) - _VIOLATION_NOT_PRINTED_VERBATIM


def _violation_marker(name: str) -> str | None:
    """그 검사기의 위반 값 안에서 출력에 그대로 실리는 문자열.

    출력 모양이 검사기마다 달라 한 문자열로 못 정하는 경우가 있어, 찾을 수 없으면 `None`을
    돌려주고 그 검사기는 이 검사를 건너뛴다 — 틀린 문자열로 비교하면 통과도 실패도 뜻이 없다.
    """
    # 준비 상태 보고는 꺼진 기능의 **개수**만 stderr에 찍고 이름은 찍지 않는다 — 이름은 위쪽
    # 목록에 이미 있다. 값과 출력이 1:1이 아니므로 이 검사의 대상이 아니다.
    if name not in _VIOLATION_IS_PRINTED:
        return None
    violating = RETURNS.get(name, DEFAULT_RETURNS)[1]
    items = violating[1] if isinstance(violating, tuple) else violating
    if isinstance(items, list) and items and isinstance(items[0], str):
        return items[0]
    return None


def _run(name: str, monkeypatch: pytest.MonkeyPatch, *, violating: bool) -> int:
    module = _load(name)
    value = RETURNS.get(name, DEFAULT_RETURNS)[1 if violating else 0]
    for attr in _delegate_names(module):
        monkeypatch.setattr(module, attr, lambda *args, _value=value, **kwargs: _value)
    if name in SETTINGS:
        monkeypatch.setattr(module, "get_settings", lambda _s=SETTINGS[name]: _s)
    takes_argv = bool(inspect.signature(module.main).parameters)
    return module.main([]) if takes_argv else module.main()


def test_glob_finds_the_checkers():
    """glob이 비면 아래 파라미터화가 조용히 0건이 되어 계약이 사라진다."""
    assert len(SHELLS) >= 11, SHELLS


@pytest.mark.parametrize("name", SHELLS)
def test_main_return_value_becomes_the_process_exit_code(name: str):
    """`main()`이 1을 돌려줘도 그것을 종료 코드로 내보내지 않으면 CI는 초록불이 된다."""
    source = (SCRIPTS_DIR / name).read_text(encoding="utf-8")

    assert "raise SystemExit(main(" in source, name


@pytest.mark.parametrize("name", SHELLS)
def test_no_violation_exits_zero_and_reports_on_stdout(name: str, monkeypatch, capsys):
    code = _run(name, monkeypatch, violating=False)
    captured = capsys.readouterr()

    assert code == 0
    # 침묵은 "위반 없음"과 "애초에 안 돌았다"를 구분하지 못한다.
    assert captured.out.strip(), name
    assert captured.err == "", name


@pytest.mark.parametrize("name", SHELLS)
def test_violation_exits_one_and_writes_to_stderr(name: str, monkeypatch, capsys):
    code = _run(name, monkeypatch, violating=True)
    captured = capsys.readouterr()

    assert code == 1, name
    # stdout에만 찍으면 CI 로그에서 정상 출력에 묻힌다.
    assert captured.err.strip(), name
    # "stderr에 뭐라도 있다"로는 **일부만 새는 것**을 못 잡는다 — 머리글만 stderr로 가고 위반
    # 내용은 stdout으로 가면 위 검사를 통과한다. 실제로 그 상태를 만들어 봤더니 통과했다.
    # 그래서 위반 내용 자체가 stderr에 있고 stdout에는 없는지를 본다.
    marker = _violation_marker(name)
    if marker is not None:
        assert marker in captured.err, f"{name}: 위반 내용이 stderr에 없다"
        assert marker not in captured.out, f"{name}: 위반 내용이 stdout으로 샜다"
