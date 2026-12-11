"""
DAG 파일에 로직이 새지 않는 것을 고정한다 — **오케스트레이터 없이** 확인한다.

## 왜 이 확인이 필요한가

`dags/`는 레이어 검사기(`src/`만 본다)에도 걸리지 않고, 평소 테스트 환경에는 오케스트레이터가
없어 그 파일들이 실행되지도 않는다. 그래서 로직을 거기 두면 **어느 검사도 닿지 않는 코드**가
생긴다. 이 저장소는 그 모양으로 이미 한 번 다쳤다 — 조립 계층이 테스트에서 통째로 가짜로 바뀌어
한 번도 실행되지 않았던 일이다.

## 왜 파싱 테스트와 떼어 두는가

파싱 확인은 오케스트레이터가 설치된 환경에서만 돈다. 얇기 확인을 거기 함께 두면 평소에는 통째로
건너뛰어져, 로직이 새는 동안 아무도 모른다. 여기 있는 확인은 글자만 보므로 **항상 돈다.**
"""

from __future__ import annotations

import ast

import pytest

from src.shared.config import CRAWLING_ROOT

DAGS_DIR = CRAWLING_ROOT / "dags"

#: DAG 파일이 직접 다루면 안 되는 것 — 전부 "오케스트레이터 환경에 그 의존성이 필요해지는" 것이다.
#:
#: 오케스트레이터는 이 저장소와 환경을 공유할 수 없다(`requirements-airflow.txt` 참고). 여기
#: 적힌 것을 DAG가 직접 불러오면 그 환경에서 import가 실패하고, 그 실패는 작업이 처음 도는
#: 순간에 드러난다.
FORBIDDEN_IMPORT_ROOTS = ("src", "pymongo", "sqlalchemy", "psycopg", "bs4", "httpx", "anthropic")

#: 배선 한 파일이 가질 수 있는 문장 수의 상한.
#:
#: 정확한 숫자에 의미가 있는 것은 아니다 — **늘어나는 것을 눈에 띄게 하는 것**이 목적이다.
#: 넘겼다면 로직이 새고 있을 가능성이 높으니, 상한을 올리기 전에 옮길 곳이 없는지 먼저 본다.
#:
#: 45에서 올린 이유(2026-12-09): `daily_digest`가 하루 한 번 모아서 말하는 일 **셋**을 갖게
#: 됐다(요약·되돌아온 고장·발행의 침묵). 셋은 서로를 기다리지 않으므로 각자 배선과 컨테이너
#: 명세를 갖고, 그만큼 배선 문장이 는다 — 로직이 샌 것이 아니다(판정은 전부
#: `scripts/orchestration/`에 있고, DAG는 부르고 결과를 알린다). 다음 DAG가 또 넘기면 그때는
#: 올리기 전에 옮길 곳을 먼저 본다.
MAX_STATEMENTS = 55


#: DAG가 모듈 최상단에서 불러오는 실행 모듈들이 사는 곳.
#:
#: **금지 import 규칙은 여기까지 따라가야 한다.** 모든 DAG가 최상단에서 이 폴더를 불러오므로,
#: 여기에 저장소 코드나 저장 기술이 들어오면 **오케스트레이터 환경에서 DAG가 뜨지 않는다.**
#: `dags/`만 보던 때에는 그것이 어느 검사에도 걸리지 않았다 — 레이어 검사기는 `src/`만 보고,
#: 파싱 확인은 오케스트레이터가 있는 환경에서만 돈다.
ORCHESTRATION_DIR = CRAWLING_ROOT / "scripts" / "orchestration"


def _dag_files():
    # **재귀로** 본다. 오케스트레이터는 이 폴더를 재귀로 읽으므로 하위 디렉터리의 파일도
    # 실제로 올라간다 — 비재귀로 두면 하위 폴더에 로직을 숨길 수 있다(실제로 뚫렸다).
    files = sorted(DAGS_DIR.rglob("*.py"))
    assert files, "DAG 파일이 하나도 없다 — 이 확인이 아무것도 보지 않고 통과하고 있다"
    return files


def _import_closure_files():
    """오케스트레이터 환경이 실제로 불러오는 파일 전부 — DAG와 그것이 부르는 실행 모듈."""
    files = _dag_files() + sorted(ORCHESTRATION_DIR.rglob("*.py"))
    assert len(files) > len(_dag_files()), "실행 모듈을 하나도 찾지 못했다"
    return files


def test_the_dags_directory_exists():
    assert DAGS_DIR.is_dir()


@pytest.mark.parametrize("path", _import_closure_files(), ids=lambda p: p.name)
def test_a_dag_file_imports_no_repository_code(path):
    """저장소 코드나 저장 기술을 직접 불러오면 오케스트레이터 환경에서 DAG가 뜨지 않는다.

    **DAG 파일만 보지 않는다.** 모든 DAG가 최상단에서 `scripts/orchestration/`을 불러오므로
    그 모듈들도 같은 환경의 import 닫힘에 속한다. `dags/`에서 끊으면 거기에 `from src...`가
    들어와도 단위 테스트·타입 검사·검사기가 전부 초록이다.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))

    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            imported.add(node.module.split(".")[0])

    offending = sorted(imported & set(FORBIDDEN_IMPORT_ROOTS))
    assert not offending, f"{path.name}이 직접 불러오면 안 되는 것을 불러온다: {offending}"


@pytest.mark.parametrize("path", _dag_files(), ids=lambda p: p.name)
def test_a_dag_file_does_not_import_dynamically(path):
    """글자로 보는 검사는 **정적 import만** 본다. 그래서 모듈 이름을 글자로 조립해 불러오면
    비켜 갈 수 있고, 함수 본문이라 파싱 시점에도 실행되지 않아 파싱 관문도 잡지 못한다 —
    **첫 실제 실행에서만** 터진다. 실제로 그 방법으로 저장소 코드를 끌어올 수 있었다.

    배선에는 동적 적재가 필요하지 않으므로 아예 금지한다.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))

    offending = [
        node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
    ]
    for name in ("import_module", "__import__", "exec", "eval", "load_module"):
        assert name not in offending, f"{path.name}이 {name}으로 동적 적재를 한다"


def _defines_a_dag(path) -> bool:
    """그 파일이 DAG를 정의하는가 — `@dag`로 꾸민 함수가 있는가."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        for decorator in node.decorator_list:
            target = decorator.func if isinstance(decorator, ast.Call) else decorator
            if isinstance(target, ast.Name) and target.id == "dag":
                return True
    return False


def _wiring_files():
    """DAG를 정의하는 파일만. 크기 상한의 대상이다."""
    files = [path for path in _dag_files() if _defines_a_dag(path)]
    assert files, "DAG를 정의하는 파일이 없다 — 이 확인이 아무것도 보지 않고 통과하고 있다"
    return files


@pytest.mark.parametrize("path", _wiring_files(), ids=lambda p: p.name)
def test_a_dag_file_stays_small(path):
    """배선만 두는 규칙이 지켜지는지를 크기로 거칠게 본다.

    **대상은 DAG를 정의하는 파일이다.** 값과 자산 이름을 두는 파일(`_config.py`, `_assets.py`)은
    파이프라인이 늘 때마다 선언이 한 벌씩 늘어나는 자리라, 같은 상한으로 묶으면 **로직이 새지
    않았는데도 상한을 계속 올리게 된다.** 그러면 상한이 아무것도 말하지 않는 숫자가 된다.

    그 파일들도 검사 밖에 있는 것은 아니다 — 아래 다른 확인(저장소 코드 import 금지, 동적 적재
    금지, 분기·반복 상한, 업무 규칙 금지)은 `dags/` 전부를 본다. 로직이 새는 것을 막는 쪽은
    그것들이고, 크기는 거친 신호일 뿐이다.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    statements = sum(isinstance(node, ast.stmt) for node in ast.walk(tree))

    assert statements <= MAX_STATEMENTS, (
        f"{path.name}의 문장이 {statements}개다 — 로직이 샜는지 보고, 아니라면 상한을 올린다"
    )


def test_every_dag_id_is_unique():
    """같은 식별자를 쓰는 DAG가 둘이면 **뒤에 읽히는 쪽이 버려진다.**

    아무것도 실패하지 않고 그 DAG가 화면에서 사라진다 — 실제로 자산을 DAG 파일에 둔 탓에
    색인 DAG가 그렇게 버려졌고, 오케스트레이터 환경에서 읽어 보고서야 드러났다. 그 부류를
    **항상 도는 자리**에서 한 번 더 막는다.
    """
    seen: dict[str, str] = {}
    for path in _wiring_files():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if not (isinstance(func, ast.Name) and func.id == "dag"):
                continue
            for keyword in node.keywords:
                if keyword.arg == "dag_id" and isinstance(keyword.value, ast.Constant):
                    identifier = keyword.value.value
                    assert identifier not in seen, (
                        f"DAG 식별자 '{identifier}'가 {seen.get(identifier)}와 "
                        f"{path.name} 둘에 있다 — 뒤에 읽히는 쪽이 버려진다"
                    )
                    seen[identifier] = path.name
    assert seen, "DAG 식별자를 하나도 읽지 못했다"


@pytest.mark.parametrize("path", _dag_files(), ids=lambda p: p.name)
def test_a_dag_file_defines_no_business_rule(path):
    """조건·반복이 쌓이면 그것이 로직이다.

    배선에도 최소한의 흐름은 있으므로 0을 요구하지 않는다. 다만 늘어나는 것을 드러낸다 — 판단이
    DAG로 옮겨 오면 그 판단은 테스트도 타입 검사도 받지 못한다.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    branches = sum(
        isinstance(node, (ast.If, ast.For, ast.While, ast.Try)) for node in ast.walk(tree)
    )

    assert branches <= 2, f"{path.name}에 분기·반복이 {branches}개다 — 판단을 다른 모듈로 옮길 것"


# ---------------------------------------------------------------------------
# 작업에 넘기는 인자 수 — **두 번 같은 실수를 했다**
# ---------------------------------------------------------------------------
def _task_functions(tree):
    """`@task`로 꾸민 함수의 이름 → 받을 수 있는 위치 인자 수."""
    arities: dict[str, int] = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        for decorator in node.decorator_list:
            target = decorator.func if isinstance(decorator, ast.Call) else decorator
            if isinstance(target, ast.Name) and target.id == "task":
                arities[node.name] = len(node.args.posonlyargs) + len(node.args.args)
    return arities


@pytest.mark.parametrize("path", _wiring_files(), ids=lambda p: p.name)
def test_no_task_is_called_with_more_arguments_than_it_takes(path):
    """인자를 받지 않는 작업에 상위 작업을 인자로 넘기면 **DAG가 올라가지 않는다.**

    오케스트레이터가 그 파일을 읽는 순간 `too many positional arguments`로 실패하고, 그 DAG는
    화면에서 사라진다. 다른 DAG는 멀쩡히 올라오므로 **한 파일만 조용히 빠진 상태**가 된다.

    같은 실수를 두 번 했다(정제 DAG, 전수 색인 DAG). 둘 다 원격에서 DAG를 실제로 읽어 보고서야
    드러났다 — 평소 환경에는 오케스트레이터가 없어 파싱 확인이 통째로 건너뛰어지기 때문이다.
    그래서 **항상 도는 자리**에서 글자만 보고 막는다.

    순서만 필요할 때는 `>>`로 잇는다.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    arities = _task_functions(tree)
    if not arities:
        # **연산자만으로 된 DAG가 있다.** 전수 색인이 그렇다 — 긴 원격 작업을 분리해 띄우는
        # 연산자 하나뿐이라 `@task`가 없다. 그 경우를 "확인이 공회전한다"로 보면 작업을 억지로
        # 하나 두게 되고, 그것은 이 검사를 통과시키기 위한 코드다.
        #
        # 다만 **둘 다 없는 파일**은 거절한다: 작업도 연산자도 없으면 그 DAG는 아무것도 하지
        # 않고, 그 사실은 화면에서 "회차가 비었다"로만 보인다.
        operators = [
            node.func.id
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id.endswith("Operator")
        ]
        assert operators, f"{path.name}에 작업도 연산자도 없다 — 그 DAG는 아무것도 하지 않는다"
        return

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
            continue
        name = node.func.id
        if name not in arities:
            continue
        passed = len(node.args) + len(node.keywords)
        assert passed <= arities[name], (
            f"{path.name}의 `{name}`은 인자를 {arities[name]}개 받는데 {passed}개를 넘긴다 — "
            f"순서만 필요하면 `>>`로 이을 것"
        )


@pytest.mark.parametrize("path", _wiring_files(), ids=lambda p: p.name)
def test_every_dag_has_a_round_ceiling(path):
    """회차 상한이 없으면 끝나지 않는 회차 하나가 이후 예정을 영원히 막는다.

    작업별 제한 시간은 작업 프로세스 안에서 돌아 그 프로세스가 죽으면 함께 사라진다. 2026-10-31에
    실제로 그렇게 수집이 이틀 멈췄다. 스케줄러가 재는 상한만 그 경우에 살아 있다.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "dag"
    ]
    for call in calls:
        assert any(kw.arg == "dagrun_timeout" for kw in call.keywords), (
            f"{path.name}에 `dagrun_timeout`이 없다"
        )


@pytest.mark.parametrize("path", _wiring_files(), ids=lambda p: p.name)
def test_every_dag_alerts_when_a_task_crashes(path):
    """알림이 판정 작업 안에만 있으면 **판정이 돌지 않는 실패는 아무 알림도 내지 않는다.**

    앞 작업이 예외로 죽으면 판정은 기본 규칙에 따라 건너뛰어진다. 그 경로로 죽는 것이 오히려
    더 심한 실패다 — 접속 수단·인증·제한 시간 쪽이다. **가장 큰 실패 부류가 알림 밖에 있었다.**

    작업마다 적지 않고 `default_args`에 두는 이유: 작업마다 적으면 새 작업을 더할 때 빠뜨리고,
    빠뜨린 사실은 아무것도 실패시키지 않는다.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
            continue
        if node.func.id != "dag":
            continue
        defaults = next((kw.value for kw in node.keywords if kw.arg == "default_args"), None)
        assert isinstance(defaults, ast.Dict), f"{path.name}에 `default_args`가 없다"
        keys = [key.value for key in defaults.keys if isinstance(key, ast.Constant)]
        assert "on_failure_callback" in keys, (
            f"{path.name}이 작업 크래시를 알리지 않는다 — 판정이 건너뛰어지면 알림이 없다"
        )
        return
    raise AssertionError(f"{path.name}에서 DAG 선언을 찾지 못했다")


def test_no_dag_reaches_for_the_deprecated_exception_place():
    """예외를 `airflow.exceptions`에서 받지 않는다 — 그 자리는 사용 중단이고 다음 판에서
    없어진다.

    기계의 작업 로그가 매 회차 그 경고를 적고 있었다(2026-12-10에 확인). 경고는 조용한
    고장이다: 없어지는 날 그 DAG는 **파싱부터** 실패하고, 파싱이 실패한 DAG는 깨어나지
    않으므로 "아무 일도 일어나지 않는" 상태가 된다 — 그것을 말해 주는 알림은 없다.
    """
    offenders = [
        path.name
        for path in _dag_files()
        if "from airflow.exceptions import" in path.read_text(encoding="utf-8")
    ]

    assert not offenders, (
        f"{offenders}가 사용 중단된 자리에서 예외를 받는다 — `airflow.sdk.exceptions`로 바꿀 것"
    )
