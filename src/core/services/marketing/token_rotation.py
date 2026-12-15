"""갱신한 토큰이 **다음 갱신까지 버티는가**를 판정한다.

역할/범위: 숫자만 본다. 플랫폼도, 비밀값 저장소도 여기에 없다.

## 왜 이 판정이 따로 있는가

Threads의 긴 토큰은 60일이고, 갱신하면 다시 60일이 된다. 그래서 "주기적으로 갱신한다"는
규칙만으로 충분해 보인다 — 플랫폼이 수명을 줄이기 전까지는.

수명이 줄어드는 날, 겉으로 달라지는 것은 **아무것도 없다.** 갱신은 성공하고, 저장도 성공하고,
발행도 돈다. 그러다 어느 날 토큰이 만료된 채로 하루가 지나고 그날의 발행만 조용히 실패한다.
그 하루 전에 말하게 하려고 이 자리를 둔다.

## 왜 여유를 두 배로 보는가

갱신이 한 번 실패할 수 있다. 네트워크, 플랫폼 점검, 워크플로가 밀리는 날. 그래서 수명이 주기의
두 배는 되어야 **한 번 건너뛰어도** 토큰이 산다. 두 배가 못 되면 그 자체가 보고할 일이다.
"""

from __future__ import annotations

from typing import Final

#: 하루의 초. 수명은 초로 오고 사람은 일로 읽는다.
DAY_SECONDS: Final = 86_400

#: 수명이 주기의 몇 배는 되어야 하는가. 한 번 건너뛰어도 살아 있어야 한다.
SAFETY_MULTIPLE: Final = 2


def days_of(lifetime_seconds: int) -> int:
    """남은 수명을 일로. 내림한다 — 올리면 마지막 날을 있다고 세게 된다."""
    return max(0, int(lifetime_seconds) // DAY_SECONDS)


def rotation_warning(lifetime_seconds: int, *, every_days: int) -> str:
    """걱정할 일이 있으면 그 말을, 없으면 빈 글자를 돌려준다.

    빈 글자를 "괜찮다"로 쓰는 이유: 부르는 쪽이 참/거짓과 사유를 따로 들고 다니지 않아도 되고,
    사유 없는 경고가 생길 수 없다.
    """
    left = days_of(lifetime_seconds)
    if left <= 0:
        return "갱신했는데 남은 수명이 하루가 안 된다 — 플랫폼이 토큰을 이미 끊었을 수 있다"
    if left < every_days:
        return (
            f"갱신한 토큰이 {left}일짜리인데 다음 갱신은 {every_days}일 뒤다 — "
            "그 사이에 만료된다. 갱신 주기를 줄일 것"
        )
    if left < every_days * SAFETY_MULTIPLE:
        return (
            f"갱신한 토큰이 {left}일짜리다 — 주기({every_days}일)의 "
            f"{SAFETY_MULTIPLE}배가 못 된다. 갱신이 한 번만 밀려도 만료된다"
        )
    return ""
