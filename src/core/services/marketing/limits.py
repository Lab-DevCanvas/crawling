"""한 달에 몇 편까지 올릴 것인가 — **선언한 상한을 실제로 세는 자리.**

## 왜 이 자리가 따로 필요한가

네 플랫폼 중 하나는 **건당 돈이 나간다.** 그 플랫폼의 상한은 `marketing/platforms.toml`에
적혀 있었지만 **그것을 읽는 코드가 없었다** — 선언만 있고 세는 쪽이 비어 있었다. 그 상태의
비용은 "켜는 날 알게 되는" 종류다: 시험 실행을 끄는 순간 상한 없이 돌고, 청구서가 와야
드러난다.

## 왜 올린 것을 기록으로 세는가

컨테이너는 회차마다 새로 뜨고 `--rm`으로 사라진다. 그래서 "이번 달에 몇 편 올렸는가"를
프로세스 안에 둘 수 없다. 기록(원장)에 남겨 세는 것이 유일하게 회차를 넘어 살아남는 방법이고,
그 기록은 **무엇이 언제 어디로 나갔는지**를 사람이 되짚는 자리로도 쓰인다.

## 왜 올린 뒤에 기록하는가

올리기 전에 기록하면 올리지 못한 글이 상한을 먹는다 — 그러면 아무것도 안 나간 달에 상한이
차는 일이 생긴다. 반대로 올린 뒤에 기록하다 기록이 실패하면 상한을 한 편 늦게 세는데, 그쪽이
싸다: 한 편 더 나가는 것과 한 달이 멈추는 것의 차이다.
"""

from __future__ import annotations

from datetime import date
from typing import Final

from src.core.ports.marketing_publisher import SKIP_PREFIX

#: 올린 글을 남기는 원장. 세는 일과 되짚는 일을 같은 기록이 맡는다.
POSTS_COLLECTION: Final = "marketing_posts"

#: 상한에 걸려 넘긴 것은 **실패가 아니다** — 기다리면 다음 달에 풀린다. 그래서 건너뜀으로
#: 읽히는 말머리를 쓴다. 그 말머리의 주인은 뜻을 정하는 자리다
#: (`src/core/ports/marketing_publisher.py`) — 여기서 한 벌 더 적으면 한쪽만 바뀌는 날
#: 건너뜀이 실패로 보고된다.


def month_key(day: date) -> str:
    """그 날이 속한 달의 이름. 상한은 **달 단위**라 세는 칸도 달이어야 한다."""
    return f"{day.year:04d}-{day.month:02d}"


def cap_of(declared: dict[str, object]) -> int:
    """그 플랫폼의 월 상한. 선언에 없으면 0 — **상한 없음**이다.

    없을 때 0으로 읽는 이유: 상한이 없는 것과 "0편까지"는 전혀 다른 뜻이고, 후자로 읽으면
    상한을 적지 않은 플랫폼이 통째로 멈춘다. 돈이 나가는 곳에는 선언이 있다.
    """
    raw = declared.get("monthly_post_cap")
    if not isinstance(raw, int | str):
        return 0
    try:
        cap = int(raw)
    except ValueError:
        return 0
    return max(cap, 0)


def cap_reason(platform: str, *, posted: int, cap: int) -> str:
    """상한 때문에 올리지 않을 이유. 올려도 되면 빈 문자열.

    사유에 숫자를 싣는 이유: "상한에 걸렸다"만 오면 사람이 상한을 올릴지 기다릴지 고를 수 없다.
    """
    if cap <= 0 or posted < cap:
        return ""
    return f"{SKIP_PREFIX}: {platform} 월 상한 {cap}편을 이미 채웠다(이번 달 {posted}편)"
