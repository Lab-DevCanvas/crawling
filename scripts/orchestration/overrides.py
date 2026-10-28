"""
오케스트레이터가 **겹쳐 쓸 수 있는 값**과 그 경계.

역할/범위: 한 회차에만 다른 조합으로 돌려 보고 싶을 때 쓰는 값을 정한다. 그 값이 어디로 가는지는
`containers.py`가, 원격으로 보낼 때의 울타리는 `remote.py`가 안다.

## 왜 겹침만 보내는가

이 저장소의 설정은 **서버가 비밀값 저장소에서 받아 반영한다.** 오케스트레이터는 그 값을 들고
있지 않고, 들고 있어서도 안 된다 — 들고 있으면 **그 기계의 디스크에 비밀이 남는다.** 그래서
오케스트레이터는 바탕값을 보내지 않고, 그 위에 덮을 **몇 개만** 보낸다.

덮는 값이 바탕값보다 뒤에 놓이는 것이 중요하다. 앞에 놓으면 파일이 그것을 다시 덮어, 겹쳐
썼다고 믿는데 실제로는 바탕값으로 도는 상태가 된다 — 그 회차는 성공으로 끝나고 결과만 틀리다.

## 왜 목록으로 막는가

이름을 제한하지 않으면 이 통로로 **무엇이든** 보낼 수 있고, 그중에는 비밀값 이름도 있다. 그러면
"오케스트레이터는 비밀을 들고 있지 않다"는 성질이 코드가 아니라 사람의 주의에 의존하게 된다.

목록을 쓰면서도 이 저장소가 싫어하는 "등록을 빠뜨려 조용히 통과하는" 문제가 생기지 않는 이유:
등록하지 않은 이름은 **거절된다.** 빠뜨린 결과가 통과가 아니라 실패이므로, 그 자리에서 드러난다.
"""

from __future__ import annotations

from collections.abc import Mapping

#: 한 회차만 덮어 쓸 수 있는 값과, 그것이 **비밀이 아닌 이유**.
#:
#: 전부 "어느 조합으로 돌릴 것인가"를 고르는 이름이다. 값 자체는 공개돼도 손해가 없고, 선언
#: 파일(`pipelines/variants.toml`)이나 공개 설정에 이미 적혀 있다.
OVERRIDABLE: dict[str, str] = {
    "SEARCH_VARIANT": (
        "어느 조합으로 검색할지 고르는 이름이다. 선언 파일에 적힌 이름 중 하나이고, "
        "비밀이 아니다 — 이 값을 바꿔 가며 비교하는 것이 오케스트레이터를 들인 이유 중 하나다"
    ),
    "AI_SEARCH_PER_DAY": "하루 호출 상한. 숫자이고 비밀이 아니다",
    "AI_SEARCH_PER_MINUTE": "분당 호출 상한. 숫자이고 비밀이 아니다",
    "AI_SEARCH_CONCURRENCY": "동시 호출 수. 숫자이고 비밀이 아니다",
    "SEARCH_INDEX_GENERATION": (
        "어느 세대에 쓰고 읽을지 고르는 이름. 비교할 때 세대를 갈라 두지 않으면 "
        "두 조합이 같은 벡터를 덮어쓴다"
    ),
}


class OverrideRefused(ValueError):
    """덮어 쓸 수 없는 이름이라 거절했다.

    조용히 빼지 않는 이유: 빼면 부르는 쪽은 덮었다고 믿는데 바탕값으로 돈다 — 그 회차는 성공으로
    끝나고 **결과만 틀리다.** 비교 실험에서 그것은 가장 나쁜 실패다(틀린 비교표를 믿게 된다).
    """


def checked(overrides: Mapping[str, str]) -> tuple[tuple[str, str], ...]:
    """덮어 쓸 값을 확인하고 순서가 정해진 쌍으로 바꾼다.

    이름을 정렬하는 이유: 같은 입력이 항상 같은 명령을 만들어야 한다. 그러지 않으면 "지금 쓰는
    경로와 같은 명령을 띄우는가"를 보는 확인이 순서 때문에 흔들린다.
    """
    unknown = sorted(set(overrides) - set(OVERRIDABLE))
    if unknown:
        raise OverrideRefused(
            f"덮어 쓸 수 없는 이름이다: {unknown} — 오케스트레이터는 바탕값을 들고 있지 않고 "
            f"몇 개만 덮는다. 덮어도 되는 이름은 scripts/orchestration/overrides.py가 소유한다"
        )
    for name, value in overrides.items():
        if "\n" in value or "\r" in value:
            raise OverrideRefused(f"`{name}`의 값에 줄바꿈이 있다 — 환경값 하나가 둘로 갈린다")
    return tuple(sorted(overrides.items()))


def parse(raw: str) -> tuple[tuple[str, str], ...]:
    """`NAME=VALUE,NAME=VALUE` 꼴을 읽어 확인까지 마친다. 비어 있으면 아무것도 덮지 않는다.

    **여기 두는 이유**: 이 판단이 오케스트레이터 배선(`dags/`)에 있으면 그 코드는 어느 검사도
    닿지 않는 자리가 된다 — 그 환경에는 이 저장소의 의존성이 없어 단위 확인을 돌릴 수 없다.

    모양이 틀린 조각은 **거절한다.** 조용히 버리면 덮었다고 믿는데 바탕값으로 돌고, 그 회차는
    성공으로 끝나면서 결과만 틀리다 — 비교 실험에서 그것이 가장 나쁜 실패다.
    """
    pairs: dict[str, str] = {}
    for piece in raw.split(","):
        piece = piece.strip()
        if not piece:
            continue
        name, separator, value = piece.partition("=")
        if not separator or not name.strip():
            raise OverrideRefused(
                f"덮어 쓸 값의 모양이 틀렸다: {piece!r} — `NAME=VALUE` 꼴이어야 한다"
            )
        pairs[name.strip()] = value
    return checked(pairs)
