"""카드뉴스가 쓰는 글꼴(Pretendard, SIL OFL)을 이미지에 설치한다.

실행: `python deploy/fonts/install_fonts.py <폴더>` — 이미지를 만들 때 `Dockerfile`이 부른다.

판을 고정하고 파일마다 지문을 확인한다. 다른 파일이 오면 **설치하지 않고 실패한다** — 조용히
다른 글꼴이 들어가면 카드의 글자 폭이 바뀌어 줄바꿈과 자리가 어긋난다. 어느 파일을 쓰는가는
`marketing/cards.toml`의 `[font]`가 소유하고, 이 표와 그 선언이 같은 이름을 쓰는지는 시험이 본다.
"""

from __future__ import annotations

import hashlib
import sys
import time
import urllib.request
from pathlib import Path

VERSION = "v1.3.9"
BASE = (
    "https://raw.githubusercontent.com/orioncactus/pretendard/"
    f"{VERSION}/packages/pretendard/dist/public/static/"
)
#: 파일 이름 → SHA-256.
FILES = {
    "Pretendard-Regular.otf": "3ffbacde6ab8411f1d2db54bb9b1f0b3ee2a738932033722cf0388c06aed1c93",
    "Pretendard-Medium.otf": "d39e50e4bb52b4993b6a4eeb821a171254745bd824446af01e1f616b89fface0",
    "Pretendard-Bold.otf": "2e91915fab54df71cc9598ebf608b2bdb54c6fe3c066ac61dff0bc44fca71cc7",
    "Pretendard-ExtraBold.otf": "c35fe941b7568d52a96010561540e47f9d3948dfde66ba25bc1908233e0a40cd",
}


#: 다시 받기 전에 쉬는 시간(초). 받는 곳이 잠깐 붐비면 배포 전체가 멈추므로 몇 번 더 해 본다.
WAITS = (3, 10, 30)


def _download(url: str) -> bytes:
    """파일 하나. 연결 실패와 잠깐의 거절(5xx·429)은 다시 받고, 없는 파일은 바로 실패한다."""
    for wait in (*WAITS, None):
        try:
            with urllib.request.urlopen(url, timeout=60) as response:  # noqa: S310
                return response.read()
        except OSError as error:
            code = getattr(error, "code", 503)
            if wait is None or (code < 500 and code != 429):
                raise
            sys.stderr.write(f"다시 받는다({type(error).__name__} {code}): {url}\n")
            time.sleep(wait)
    raise AssertionError("닿지 않는다")


def main(argv: list[str]) -> int:
    target = Path(argv[1])
    target.mkdir(parents=True, exist_ok=True)
    for name, digest in FILES.items():
        data = _download(BASE + name)
        if hashlib.sha256(data).hexdigest() != digest:
            sys.stderr.write(f"{name}의 지문이 다르다 — 설치하지 않는다\n")
            return 1
        (target / name).write_bytes(data)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
