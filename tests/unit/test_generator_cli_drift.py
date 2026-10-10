"""생성물 CLI(`scripts/gen_source_enum.py`·`scripts/gen_openapi_spec.py`)를 실제로 돌려 본다.

역할/범위: 생성물의 **내용**이 코드와 맞는지는 이미 다른 테스트가 본다
(tests/unit/test_generated_source_enum.py, tests/unit/test_openapi_spec.py). 그 테스트들은 파싱한
값을 비교하므로 **생성 스크립트를 한 번도 실행하지 않는다** — 스크립트가 아예 터지거나, 같은
값을 다른 바이트로 쓰게 바뀌어도(정렬·들여쓰기·마지막 줄바꿈) 통과한다.

여기서는 스크립트를 임시 경로에 돌려 결과가 커밋된 파일과 **바이트 단위로** 같은지 본다.
어긋나면 드리프트 검사(CI·pre-commit의 `git diff --exit-code`)가 재생성할 때마다 커밋되지 않은
변경을 만들어 내는 상태라는 뜻이다. 커밋된 파일에는 쓰지 않는다 — 출력 경로만 바꿔 끼운다.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

CRAWLING_ROOT = Path(__file__).resolve().parents[2]


def _load(name: str):
    """`scripts/`는 패키지가 아니라 파일 경로로 직접 로드한다(scripts/checks/만 패키지다)."""
    path = CRAWLING_ROOT / "scripts" / name
    spec = importlib.util.spec_from_file_location(f"{path.stem}_under_test", path)
    module = importlib.util.module_from_spec(spec)
    assert spec is not None and spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------
# gen_source_enum.py
# ---------------------------------------------------------------------------
def test_source_enum_generator_reproduces_the_committed_file(monkeypatch, tmp_path, capsys):
    module = _load("gen_source_enum.py")
    produced = tmp_path / "raw_source_enum.py"
    monkeypatch.setattr(module, "OUTPUT_PATH", produced)

    module.main()

    committed = CRAWLING_ROOT / "src" / "shared" / "generated" / "raw_source_enum.py"
    assert produced.read_bytes() == committed.read_bytes()
    assert str(produced) in capsys.readouterr().out


def test_source_enum_members_are_sorted_so_registry_order_cannot_churn_the_diff(
    monkeypatch, tmp_path, capsys
):
    """레지스트리에 적은 순서가 생성물에 새면, 소스를 추가할 때마다 무관한 줄이 함께 바뀐다."""
    module = _load("gen_source_enum.py")
    produced = tmp_path / "raw_source_enum.py"
    monkeypatch.setattr(module, "OUTPUT_PATH", produced)
    monkeypatch.setattr(module, "SOURCE_REGISTRY", {"zebra": object(), "alpha": object()})

    module.main()
    capsys.readouterr()

    body = produced.read_text(encoding="utf-8")
    assert body.endswith('    alpha = "alpha"\n    zebra = "zebra"\n')
    assert "AUTO-GENERATED" in body


# ---------------------------------------------------------------------------
# gen_openapi_spec.py
# ---------------------------------------------------------------------------
def test_openapi_generator_reproduces_the_committed_file(monkeypatch, tmp_path, capsys):
    module = _load("gen_openapi_spec.py")
    produced = tmp_path / "openapi.json"
    monkeypatch.setattr(module, "OPENAPI_SPEC_PATH", produced)

    module.main()
    capsys.readouterr()

    committed = CRAWLING_ROOT / "openapi.json"
    assert produced.read_bytes() == committed.read_bytes()


def test_openapi_output_is_stable_across_runs(monkeypatch, tmp_path, capsys):
    """정렬이 고정돼 있지 않으면 재생성마다 diff가 생겨 드리프트 검사가 늘 빨간불이 된다."""
    module = _load("gen_openapi_spec.py")
    first = tmp_path / "first.json"
    second = tmp_path / "second.json"

    monkeypatch.setattr(module, "OPENAPI_SPEC_PATH", first)
    module.main()
    monkeypatch.setattr(module, "OPENAPI_SPEC_PATH", second)
    module.main()
    capsys.readouterr()

    assert first.read_bytes() == second.read_bytes()
    # 한글 설명이 `\uXXXX`로 escape되면 사람이 diff를 읽을 수 없다.
    assert json.loads(first.read_text(encoding="utf-8"))["openapi"]


@pytest.mark.parametrize("name", ["gen_source_enum.py", "gen_openapi_spec.py"])
def test_generators_report_what_they_wrote(name, monkeypatch, tmp_path, capsys):
    """침묵하면 "돌았는지" 알 수 없다 — 손으로 돌리는 명령이라 출력이 유일한 확인 수단이다."""
    module = _load(name)
    attribute = "OUTPUT_PATH" if name == "gen_source_enum.py" else "OPENAPI_SPEC_PATH"
    monkeypatch.setattr(module, attribute, tmp_path / "out")

    module.main()

    assert "재생성 완료" in capsys.readouterr().out
