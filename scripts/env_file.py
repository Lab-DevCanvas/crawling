"""스크립트가 로컬 `.env`를 **불러오는 시점**을 한 곳에서 정한다.

왜 이 모듈이 있는가: 이 호출을 모듈 바닥(import 시점)에 두면, 그 스크립트를 **불러오기만 해도**
`.env`의 값이 프로세스 환경에 들어앉는다. 그 환경은 되돌려지지 않으므로 같은 프로세스에서 나중에
도는 코드가 자기가 주지 않은 설정을 보게 되고, 운영 자격증명을 쓰는 `.env`에서는 시험이
운영 저장소를 가리키게 된다. 그래서 불러오는 자리는 `main()` 안이다 — 사람이 스크립트를
**실행할 때만** 환경이 바뀐다.
"""

from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv

CRAWLING_ROOT = Path(__file__).resolve().parents[1]


def load_env_file() -> None:
    """저장소 루트의 `.env`를 프로세스 환경에 올린다. 실행 진입점(`main()`)에서만 부른다."""
    load_dotenv(CRAWLING_ROOT / ".env")
