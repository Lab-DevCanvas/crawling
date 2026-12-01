"""그 기계가 **지금 쓰는** 검색 조합·세대를 한 줄 JSON으로 내보낸다.

실행:
    python scripts/print_search_choice.py

로직: 이 파일(세 줄이다). 값의 단일 진입점은 `src/shared/config`의 `Settings`이고, 조합 이름이
비었을 때의 뜻("선언 기본 조합")은 `src/shared/config/variants.py`가 소유한다.

## 왜 이런 진입점이 필요한가

전수 색인 회차는 조합·세대를 **환경 덮어쓰기**로 그 기계에 넘긴다. 회차 설정이 비어 있을 때
덮어쓰기를 빈 값으로 보내면 그 기계의 설정이 빈 값으로 가려지고, 배치는 가려진 자리에서
**코드 기본값**을 읽어 그 이름의 세대를 만든다 — 운영 세대는 다시 만들어지지 않은 채 이름 없는
세대가 하나 생기고, 회차는 초록으로 끝난다.

그래서 비어 있을 때 쓸 값을 **그 기계에서 읽는다.** 환경파일을 직접 파싱하지 않는 이유: 그 값의
기본값과 우선순위(환경변수가 `.env`를 이긴다)는 `Settings`가 소유한다. 파일을 읽으면 "파일에
없으면 무엇인가"를 읽는 쪽에서 또 정해야 하고, 두 벌이 된 그 판단은 한쪽만 고쳐진다.

## 왜 한 줄 JSON인가

읽는 쪽은 오케스트레이터 환경이라 이 저장소의 의존성을 쓸 수 없다. 사람이 읽는 글을 해석하게
두면 그 글이 바뀌는 날 읽는 쪽이 조용히 빈 값을 읽는다. 한 줄 JSON을 계약으로 둔다 — 같은
이유로 색인 회차의 요약도 그 모양이다.

**마지막 JSON 줄을 읽게 한다.** 이 묶음의 원장 계정이 기동 때 권한 경고를 표준 출력에 남기는
일이 있어, 첫 줄을 읽는 쪽은 그 경고를 값으로 착각한다.
"""

import json
import sys
from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

from src.shared.config import get_settings  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    settings = get_settings()
    print(
        json.dumps(
            {
                "variant": settings.search_variant,
                "generation": settings.search_index_generation,
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
