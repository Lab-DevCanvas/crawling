"""
fixture 갱신용 원문 덤프 — URL 하나를 받아 응답 **원문 그대로**를 파일로 저장한다.

역할/범위: `tests/unit/test_<source>_parsing.py`가 먹는 것은 파싱 결과가 아니라 사이트가 돌려준
원문 문자열(HTML/JSON/XML)이다. 그런데 collector를 그냥 실행하면 남는 것은 파싱이 끝난 items뿐이라
(`src/collectors/base.py`의 `save()`), 사이트 구조가 바뀌어 fixture를 새로 받아야 할 때 쓸 수단이
없다. 이 스크립트가 그 한 가지만 한다 — 받아서 그대로 쓴다. 파싱도 저장도 하지 않는다.

어떤 URL을 받아야 하는지는 그 소스의 `client.py`(패키지로 쪼갠 collector) 또는 `<source>.py`의
`_fetch_*_raw`가 갖고 있다 — 엔드포인트는 거기가 단일 출처이므로 여기에 다시 적지 않는다.
헤더와 타임아웃은 collector가 실제로 쓰는 것(`src/collectors/http.py`)을 그대로 쓴다. 헤더가
다르면 사이트가 다른 HTML을 돌려주기 때문에, 그러지 않으면 저장한 원문이 collector가 실제로 보는
것과 달라진다.

실행법:
    cd <저장소 루트>
    python scripts/dump_fixture.py <URL> <저장 경로> [--source <소스명>] [--headers <프리셋>]

    # 예: 잡코리아 달력 HTML을 fixture 자리에 덮어쓴다
    python scripts/dump_fixture.py "https://..." tests/fixtures/jobkorea_calendar.html \
        --source jobkorea --headers calendar-html

`--source`는 타임아웃·소스별 예외를 고를 때만 쓴다(`Settings.collector_source_overrides`).
`--headers`는 `default`(정적 HTML/JSON) / `calendar-html` / `calendar-json` 중 하나이며,
`src/collectors/http.py`의 같은 이름 상수에 대응한다.

필요 환경변수: 없음(공개 페이지/엔드포인트). 인증키가 필요한 OpenAPI 소스는 URL 쿼리에 키가
들어가므로, 받은 원문을 fixture로 커밋하기 전에 키 문자열이 응답 안에 남아 있지 않은지 확인한다.
출력: 인자로 준 경로 하나. 부모 디렉터리가 없으면 만든다.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from src.collectors import http  # noqa: E402 (sys.path 조정 후에 import해야 한다)

# Windows 기본 콘솔 코드페이지에서 한글 print가 UnicodeEncodeError로 죽는 것을 방지
for _stream in (sys.stdout, sys.stderr):
    _reconfigure = getattr(_stream, "reconfigure", None)
    if _reconfigure is not None:
        _reconfigure(encoding="utf-8")

HEADER_PRESETS = {
    "default": http.DEFAULT_HEADERS,
    "calendar-html": http.CALENDAR_HTML_HEADERS,
    "calendar-json": http.CALENDAR_JSON_HEADERS,
}


def dump(url: str, destination: Path, *, source: str, headers_preset: str) -> int:
    """`url`을 받아 응답 원문을 `destination`에 쓰고, 쓴 바이트 수를 반환한다."""
    response = http.get(url, source=source, headers=HEADER_PRESETS[headers_preset])
    response.raise_for_status()
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(response.text, encoding="utf-8")
    return len(response.text)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description="응답 원문을 그대로 파일로 저장한다(fixture 갱신용)."
    )
    parser.add_argument(
        "url", help="받을 주소 — 해당 소스의 client.py/_fetch_*_raw가 쓰는 것과 같은 URL"
    )
    parser.add_argument(
        "destination", type=Path, help="저장 경로(예: tests/fixtures/<source>_list.html)"
    )
    parser.add_argument(
        "--source",
        default="default",
        help="타임아웃·요청 정책을 고를 소스명(Settings.collector_source_overrides의 키)",
    )
    parser.add_argument(
        "--headers",
        default="default",
        choices=sorted(HEADER_PRESETS),
        help="보낼 헤더 프리셋 — src/collectors/http.py의 같은 이름 상수",
    )
    args = parser.parse_args(argv)

    written = dump(args.url, args.destination, source=args.source, headers_preset=args.headers)
    print(f"[dump_fixture] {args.destination} 에 {written}자 저장")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
