"""CLI 스크립트의 콘솔 출력 인코딩을 고정한다.

역할/범위: `scripts/`의 진입점들이 한국어를 출력하는데, Windows 기본 콘솔 코드페이지(cp949/gbk
등)에서는 그 출력이 `UnicodeEncodeError`로 죽는다. 리눅스/CI는 UTF-8이라 영향이 없어 **로컬에서만
조용히 깨진다** — 실제로 그렇게 깨진 훅이 둘 있었다. 하던 일은 이미 끝났는데 마지막 출력 한 줄
때문에 종료 코드가 1이 되므로, "정상인데도 빨간불"인 게이트가 된다. 그런 게이트는 사람을
`--no-verify` 습관으로 밀어내고, 그러면 **진짜 드리프트를 잡는 훅까지 함께 우회된다.**

같은 네 줄이 열 군데 복사돼 있었고 다섯 군데에 빠져 있었다. 복사가 빠뜨림의 원인이므로 한 곳으로
모은다. 빠뜨림을 사람 눈에 맡기지 않도록 `scripts/checks/console_encoding.py`가 기계적으로 검사한다.
"""

from __future__ import annotations

import sys

FUNCTION_NAME = "force_utf8_output"


def force_utf8_output() -> None:
    """표준 출력·오류를 UTF-8로 다시 연다. 이미 UTF-8이면 아무 일도 하지 않는다.

    `reconfigure`가 없는 스트림(파이프로 교체된 경우 등)도 있으므로 있을 때만 부른다 — 없다고
    해서 터뜨릴 이유가 없다. 출력 인코딩은 부수적인 관심사다.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")
