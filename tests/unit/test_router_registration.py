"""
라우터 모듈이 앱에 **전부 등록됐는지** 검증한다.

## 왜 이 파일이 있는가

루트 `AGENTS.md`의 작업 종료 체크리스트가 이 실패 모드를 스스로 적고 있다 — 라우터를 만들고
`src/api/main.py`에 등록하지 않으면 엔드포인트가 앱에 없고, 앱에 없으면 생성물도 바뀌지 않아
**드리프트 검사가 조용히 통과한다.** 즉 다른 어떤 검사도 이것을 잡지 못한다.

그런데도 이 규칙은 오래 사람 체크리스트에만 걸려 있었다. 체크리스트는 지치고, 지친 체크리스트는
규칙이 아니다.

## 무엇을 견주는가

`src/api/routers/`의 라우터 모듈 집합과, **이 저장소의 앱들**에 실제로 붙은 라우트의 출처 집합을
비교한다. 파일이 있는데 어느 앱에도 없으면 등록 누락이고, 반대로 앱에만 있으면 그 라우터는 이
폴더 밖에 산다는 뜻이라 계층 규칙 쪽 문제다 — 양쪽 다 실패로 본다.

앱이 **둘**이다: 운영 API와 평가 작업대(별도 앱 객체·포트·컨테이너,
docs/evaluation-workbench-plan.md 4.1절). 한쪽만 보면 작업대 라우터가 "등록 누락"으로 보이거나,
반대로 운영 앱에만 등록된 것이 통과한다. 앱 목록을 여기 적어 두는 이유: 앱을 더하는 일은 드물고,
더할 때 이 목록을 고치지 않으면 그 앱의 라우터가 검사 밖에 있게 된다.
"""

import importlib
import pkgutil

import src.api.routers as routers_package
from src.api.main import app as operations_app
from src.api.workbench import app as workbench_app

#: 이 저장소의 ASGI 앱 전부.
APPS = (operations_app, workbench_app)


def _router_modules() -> set[str]:
    """`src/api/routers/` 아래의 라우터 모듈 이름 — 목록을 손으로 적지 않는다."""
    return {
        name
        for _, name, is_package in pkgutil.iter_modules(routers_package.__path__)
        if not is_package and not name.startswith("_")
    }


def _endpoint_modules() -> set[str]:
    """앱에 붙은 모든 엔드포인트가 정의된 모듈의 전체 이름.

    `app.include_router()` 호출을 AST로 읽지 않고 **실제로 조립된 앱**을 본다 — 등록 코드가
    있어도 조건문 안에 있거나 예외로 건너뛰면 앱에는 없을 수 있고, 확인하려는 것은 코드가
    아니라 결과다.

    라우트를 두 자리에서 모은다. FastAPI 버전에 따라 `include_router()`가 라우트를 앱의 목록에
    평탄하게 펼치기도 하고, 원본 라우터를 감싼 항목 하나로 두기도 한다 — 한쪽만 보면 버전이
    바뀔 때 이 테스트가 조용히 아무것도 검사하지 않게 된다.
    """
    modules: set[str] = set()

    def collect(routes) -> None:
        for route in routes:
            endpoint = getattr(route, "endpoint", None)
            module = getattr(endpoint, "__module__", "")
            if module:
                modules.add(module)
            wrapped = getattr(route, "original_router", None)
            if wrapped is not None:
                collect(getattr(wrapped, "routes", []))

    for app in APPS:
        collect(app.routes)
    return modules


def _registered_modules() -> set[str]:
    """`src/api/routers/` 아래에서 온 엔드포인트 모듈의 짧은 이름."""
    prefix = "src.api.routers."
    return {m[len(prefix) :] for m in _endpoint_modules() if m.startswith(prefix)}


def test_router_modules_exist():
    """모듈을 하나도 못 찾으면 아래 비교가 공회전한다 — 그 함정을 먼저 막는다."""
    assert len(_router_modules()) >= 5


def test_every_router_module_is_registered_in_the_app():
    """라우터를 만들고 앱에 등록하지 않으면 여기서 실패한다.

    드리프트 검사가 잡지 못하는 종류의 누락이라, 이 테스트가 없으면 엔드포인트가 조용히 사라진
    상태로 배포된다.
    """
    unregistered = sorted(_router_modules() - _registered_modules())

    assert unregistered == [], (
        f"src/api/routers/에 있으나 어느 앱에도 등록되지 않은 라우터: {unregistered} — "
        "src/api/main.py(운영) 또는 src/api/workbench.py(작업대)에 "
        "app.include_router(...)로 등록할 것"
    )


def test_every_registered_router_lives_in_the_routers_package():
    """반대 방향 — 엔드포인트가 `src/api/routers/` 밖에 있으면 라우터 규칙 검사가 그 파일을
    보지 못한다(그 검사는 그 폴더를 대상으로 삼는다)."""
    stray = sorted(
        module
        for module in _endpoint_modules()
        if module.startswith("src.api") and not module.startswith("src.api.routers.")
    )

    assert stray == [], (
        f"라우터 패키지 밖에 있는 엔드포인트 모듈: {stray} — "
        "src/api/routers/로 옮기고 app.include_router(...)로 등록할 것"
    )


def test_router_modules_each_define_a_router_object():
    """파일은 있는데 `router`가 없으면 등록할 것이 없다 — 이름만 맞춘 빈 파일을 막는다."""
    for name in _router_modules():
        module = importlib.import_module(f"src.api.routers.{name}")
        assert hasattr(module, "router"), f"src/api/routers/{name}.py에 `router`가 없다"
