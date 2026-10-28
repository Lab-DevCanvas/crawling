"""
쿠키로 인증되는 요청이 **다른 사이트에서 시작되지 않았는지** 본다.

역할/범위: 안전하지 않은 메서드(POST·PUT·PATCH·DELETE)의 요청 출처만 판정한다. 누구인지,
무엇을 할 수 있는지는 전혀 모른다.

## 왜 필요해졌는가

토큰을 헤더로만 받던 때에는 이 공격이 **구조적으로 불가능했다.** 다른 사이트의 화면은 우리
헤더를 붙일 수 없기 때문이다. 쿠키로 옮기면서 그 전제가 사라졌다 — 브라우저는 쿠키를 **자동으로**
싣는다.

그래서 공격자의 화면에 있는 `<form method="post">` 하나가 사용자의 쿠키를 달고 우리 서버에
도착할 수 있다. 응답은 읽지 못하지만 **일어난 일은 되돌릴 수 없다**(예: 모든 기기 로그아웃,
프로필 변경).

## 무엇을 보는가

브라우저가 **스스로 붙이는** 두 값만 본다. 화면의 코드는 이 둘을 바꿀 수 없다.

| 값 | 무엇을 말하나 |
|---|---|
| `Sec-Fetch-Site` | 이 요청이 같은 출처인지, 다른 사이트인지 |
| `Origin` | 요청을 시작한 출처 |

`Sec-Fetch-Site`를 먼저 보는 이유: 그 값은 브라우저가 판정해 준 결과라 우리가 출처 목록을 들고
비교할 필요가 없다. 없을 때만 `Origin`을 본다.

## 둘 다 없으면 통과시킨다

브라우저가 아닌 호출자(진단 명령, 서버 간 호출, 시험)는 그 두 값을 붙이지 않는다. 거기서 막으면
**그 호출자들이 전부 막힌다.** 그리고 그 경로는 쿠키가 아니라 헤더로 인증하므로 이 공격의 대상이
아니다 — 공격자가 피해자의 헤더를 만들 수 없기 때문이다.

막는 것은 "브라우저가 다른 사이트에서 보냈다고 **스스로 말한** 요청"뿐이다.
"""

from __future__ import annotations

from fastapi import Request

from src.shared.errors.base import ForbiddenError

#: 몸통을 바꾸는 메서드. 조회는 보지 않는다 — 조회가 상태를 바꾸면 그것이 더 큰 문제다.
UNSAFE_METHODS: frozenset[str] = frozenset({"POST", "PUT", "PATCH", "DELETE"})

#: 브라우저가 "다른 사이트에서 왔다"고 말하는 값.
CROSS_SITE = "cross-site"

#: 브라우저가 붙이는 판정 결과와 출처.
SITE_HEADER = "Sec-Fetch-Site"
ORIGIN_HEADER = "Origin"


def refuse_cross_site_writes(request: Request, *, allowed_origins: list[str]) -> None:
    """다른 사이트에서 시작된 쓰기 요청이면 거절한다.

    `allowed_origins`에 `*`가 있으면 **출처로는 판정하지 않는다** — 모든 출처를 허용한다고
    선언한 상태이므로 그 목록으로 막을 근거가 없다. 그래도 `Sec-Fetch-Site`는 본다: 그 값은
    우리 목록과 무관하게 브라우저가 판정해 준 결과다.
    """
    if request.method.upper() not in UNSAFE_METHODS:
        return

    site = request.headers.get(SITE_HEADER, "").strip().lower()
    if site:
        if site == CROSS_SITE:
            raise ForbiddenError("다른 사이트에서 시작된 요청은 처리하지 않습니다.")
        return

    origin = request.headers.get(ORIGIN_HEADER, "").strip()
    if not origin:
        # 브라우저가 아닌 호출자다 — 머리말 참고.
        return
    if "*" in allowed_origins:
        return
    if origin not in allowed_origins:
        raise ForbiddenError("다른 사이트에서 시작된 요청은 처리하지 않습니다.")
