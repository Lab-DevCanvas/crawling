"""
받지 않기로 한 프로필 값이 **어느 계층에도** 자리를 얻지 못하게 검사한다.

역할/범위: 주민등록번호·계좌·증빙서류처럼 자격 판정에 쓰이지 않으면서 보관·삭제 책임만 만드는
값은 입력 자리에서 거절한다(docs/accounts-and-auth.md). 금지 이름의 단일 출처는
`src/core/services/account/profile.py`의 `FORBIDDEN_INPUT_FRAGMENTS`이고, 이 검사는 그 목록을
**읽어서** 선언을 훑는다 — 목록을 여기 베껴 적으면 두 벌이 되어 어긋난다.

## 왜 테스트로는 부족한가

도메인 타입 두 개(`EligibilityFacts`·`Preferences`)에 그런 필드가 없다는 것은 단위 테스트가
이미 고정한다. 그런데 프로필이 사는 자리는 그 둘이 아니다.

| 계층 | 자리 | 테스트가 보고 있었나 |
|---|---|---|
| 도메인 타입 | `src/core/types/account/models.py` | 본다 |
| 요청·응답 모델 | `src/api/schemas/account.py` | **보지 않았다** |
| 관계형 테이블 | `src/infra/postgres/account_tables.py` | **보지 않았다** |

즉 지금 상태에서 누군가 테이블에 `phone_number` 열을 더하거나 요청 모델에 `birth_date`를 더해도
아무것도 막지 못한다. 입력 거절(값 검사)은 **들어온 이름**을 보는 것이고, 애초에 그런 자리를
만드는 것은 막지 못한다 — 자리가 생기면 거기에 값을 넣는 경로도 곧 생긴다.

그 실패는 조용하다. 저장은 성공하고 응답도 정상이며, 드러나는 시점은 "그 데이터를 지워 달라"는
요구를 받았을 때다.

## 무엇을 위반으로 보는가

위 자리들의 **선언된 이름**에 금지 조각이 들어 있으면 위반이다. 부분 일치로 본다 — 완전 일치로만
보면 `resident_number_2` 같은 이름으로 빠져나간다(값 검사와 같은 기준이다).

클래스 본문과 모듈 수준의 애너테이션 할당(`age_band: ... = ...`)과 할당 대상 이름을 본다.

## 마이그레이션을 직접 훑지 않는 이유

마이그레이션은 **위 테이블 선언에서 생성되고**, 그 둘이 어긋나지 않는지는 CI가 실제 데이터베이스에
적용해 `alembic check`로 확인한다(docs/ci-cd.md). 그래서 금지 열이 마이그레이션에만 있을 수는
없다 — 선언에 없는 열이 마이그레이션에 있으면 그 검증이 먼저 실패한다.

처음에는 마이그레이션 파일도 훑게 써 뒀는데, 그 파일들은 열을 `sa.Column(...)`이 아니라 **생 SQL
문자열**로 적는다. 즉 그 규칙은 한 건도 걸러내지 못하면서 "마이그레이션도 본다"고 주장하고
있었다. 아무것도 검사하지 않는 규칙은 없는 규칙보다 나쁘다 — 덮고 있다고 믿게 만든다.

## 대상이 아닌 것

**계정 계열 선언만 본다.** 수집한 공고에는 기관 전화번호·주소처럼 이름이 겹치는 필드가 정당하게
있다 — 그것은 사용자에게서 받는 값이 아니라 공개된 공고의 내용이고, 이 규칙이 말하는 보관 책임과
무관하다. 대상을 넓히면 그 필드들 때문에 늘 빨간불이 되고, 그러면 사람이 이 보고를 읽지 않게 된다.
"""

from __future__ import annotations

import ast
from pathlib import Path

from scripts.checks.scope import iter_files

PY_SUFFIXES: frozenset[str] = frozenset({".py"})

#: 검사 대상 — 계정·프로필 선언이 사는 자리. 넓히지 않는 이유는 모듈 docstring에 있다.
DEFAULT_ROOTS: tuple[str, ...] = (
    "src/core/types/account",
    "src/api/schemas/account.py",
    "src/infra/postgres/account_tables.py",
)

#: 금지 이름 목록이 사는 파일. 이 검사는 그것을 읽을 뿐 갖지 않는다.
FRAGMENTS_SOURCE = "src/core/services/account/profile.py"
FRAGMENTS_NAME = "FORBIDDEN_INPUT_FRAGMENTS"


class FragmentsUnavailable(RuntimeError):
    """금지 목록을 읽을 수 없다 — 조용히 통과시키지 않는다.

    목록을 못 읽었을 때 "위반 없음"으로 끝내면, 이름이 바뀌거나 파일이 옮겨진 순간 이 검사가
    **아무것도 검사하지 않는 상태로** 초록불이 된다. 그 상태는 영원히 유지된다.
    """


def _string_elements(value: ast.expr | None) -> tuple[str, ...]:
    """목록 꼴에서 문자열만 뽑는다. 꼴이 다르면 빈 결과다 — 호출부가 그것을 실패로 다룬다."""
    if not isinstance(value, ast.Tuple | ast.List | ast.Set):
        return ()
    return tuple(
        element.value
        for element in value.elts
        if isinstance(element, ast.Constant) and isinstance(element.value, str)
    )


def forbidden_fragments(repo_root: Path) -> tuple[str, ...]:
    """단일 출처에서 금지 조각 목록을 읽는다.

    import하지 않고 `ast`로 읽는 이유: 이 검사기는 배치 경로에서 돌고, 도메인 모듈을 import하면
    그 모듈의 의존 전부가 검사기의 실행 조건이 된다.
    """
    path = repo_root / FRAGMENTS_SOURCE
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (OSError, SyntaxError) as exc:
        raise FragmentsUnavailable(f"{FRAGMENTS_SOURCE}를 읽을 수 없다: {exc}") from exc

    for node in ast.walk(tree):
        # 두 노드 종류를 각자의 분기에서 다룬다 — 공통 분기로 합치면 `node`가 좁혀지지 않아
        # `.value`를 읽는 것이 타입 검사에서 걸린다(합쳐 두었다가 mypy가 잡았다).
        if isinstance(node, ast.AnnAssign):
            if not isinstance(node.target, ast.Name) or node.target.id != FRAGMENTS_NAME:
                continue
            value = node.value
        elif isinstance(node, ast.Assign):
            names = [t.id for t in node.targets if isinstance(t, ast.Name)]
            if FRAGMENTS_NAME not in names:
                continue
            value = node.value
        else:
            continue

        fragments = _string_elements(value)
        if fragments:
            return fragments
        # 이름은 찾았는데 읽을 수 있는 문자열이 없다 — 더 찾지 않고 아래에서 실패한다.
        break

    raise FragmentsUnavailable(
        f"{FRAGMENTS_SOURCE}에서 {FRAGMENTS_NAME}을 찾지 못했다 — 이름이 바뀌었으면 "
        f"scripts/checks/profile_minimization.py의 FRAGMENTS_NAME도 함께 고칠 것"
    )


def _offending(name: str, fragments: tuple[str, ...]) -> str | None:
    lowered = name.lower()
    return next((fragment for fragment in fragments if fragment in lowered), None)


def _declared_names(tree: ast.AST) -> list[tuple[str, int]]:
    """선언된 필드 이름과 줄번호.

    클래스 본문만 보지 않고 모듈 수준 할당도 본다 — 열 묶음을 모듈 상수로 빼 두는 모양이 있다.
    """
    names: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.append((node.target.id, node.lineno))
        elif isinstance(node, ast.Assign):
            names.extend(
                (target.id, node.lineno) for target in node.targets if isinstance(target, ast.Name)
            )
    return names


def check_file(path: Path, *, display: str, fragments: tuple[str, ...]) -> list[str]:
    """파일 하나의 선언에 금지 이름이 있는지 검사한다."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except SyntaxError as exc:
        return [f"{display}: 파싱 실패({exc})"]

    violations: list[str] = []
    for name, lineno in _declared_names(tree):
        fragment = _offending(name, fragments)
        if fragment is None:
            continue
        violations.append(
            f"{display}:{lineno}: `{name}`에 받지 않는 값의 이름(`{fragment}`)이 들어 있다 — "
            f"자격 판정에 쓰이지 않고 보관·삭제 책임만 생긴다"
            f"(목록은 {FRAGMENTS_SOURCE}의 {FRAGMENTS_NAME})"
        )
    return sorted(set(violations))


def check_repo(repo_root: Path, roots: tuple[str, ...] = DEFAULT_ROOTS) -> list[str]:
    """`roots` 아래의 계정 선언 전체를 검사해 위반 메시지 목록을 반환한다."""
    fragments = forbidden_fragments(repo_root)
    violations: list[str] = []
    for path, relative in iter_files(repo_root, roots, PY_SUFFIXES):
        violations.extend(check_file(path, display=relative, fragments=fragments))
    return violations
