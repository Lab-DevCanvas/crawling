"""
fixture 갱신용 원문 덤프 — URL 하나를 받아 응답 **원문 그대로**를 파일로 저장한다.

역할/범위: `tests/unit/test_<source>_parsing.py`가 먹는 것은 파싱 결과가 아니라 사이트가 돌려준
원문 문자열(HTML/JSON/XML)이다. 그런데 collector를 그냥 실행하면 남는 것은 파싱이 끝난 items뿐이라
(`src/collectors/base.py`의 `save()`), 사이트 구조가 바뀌어 fixture를 새로 받아야 할 때 쓸 수단이
없다. 이 스크립트가 그 한 가지만 한다 — 받아서 그대로 쓴다. 파싱도 저장도 하지 않는다.

어떤 URL을 어떤 방식으로 받아야 하는지는 그 소스의 `client.py`(패키지로 쪼갠 collector) 또는
`<source>.py`의 `_fetch_*_raw`가 갖고 있다 — 엔드포인트·폼 데이터·추가 헤더·요청 옵션은 거기가
단일 출처이므로 여기에 다시 적지 않는다. 헤더와 타임아웃은 collector가 실제로 쓰는 것
(`src/collectors/http.py`)을 그대로 쓴다. 헤더가 다르면 사이트가 다른 HTML을 돌려주기 때문에,
그러지 않으면 저장한 원문이 collector가 실제로 보는 것과 달라진다.

GET으로 받는 소스와 POST로 받는 소스가 둘 다 있어 두 방식을 모두 지원한다. POST 폼 필드는 스무 개가
넘는 소스가 있으므로 명령줄에 나열하지 않고 JSON 파일로 준다(`--form-data`).

실행법:
    cd <저장소 루트>
    python scripts/dump_fixture.py <URL> <저장 경로> [옵션]

    # 예 1: GET으로 받는 소스(목록 HTML)
    python scripts/dump_fixture.py "https://..." tests/fixtures/<source>_list.html \
        --source <소스명> --headers default

    # 예 2: POST로 받는 소스 — 폼 필드를 JSON 파일에 담아 넘긴다
    python scripts/dump_fixture.py "https://..." tests/fixtures/<source>_list.json \
        --source <소스명> --method post --form-data <폼 데이터 JSON 경로> \
        --header "X-Requested-With: XMLHttpRequest" --insecure

`--source`는 타임아웃·소스별 예외를 고를 때만 쓴다(`Settings.collector_source_overrides`).
`--headers`는 `default`(정적 HTML/JSON) / `calendar-html` / `calendar-json` 중 하나이며,
`src/collectors/http.py`의 같은 이름 상수에 대응한다. 그 프리셋 위에 소스가 더 얹는 헤더는
`--header "이름: 값"`으로 하나씩 더한다.

`--insecure`(인증서 검증 끄기)와 `--follow-redirects`는 그 소스의 `_fetch_*_raw`가 같은 인자를 쓸
때만 켠다 — collector와 다르게 요청하면 저장한 원문이 collector가 보는 것과 달라진다.

필요 환경변수: 없음(공개 페이지/엔드포인트). 인증키가 필요한 OpenAPI 소스는 URL 쿼리에 키가
들어가므로, 받은 원문을 fixture로 커밋하기 전에 키 문자열이 응답 안에 남아 있지 않은지 확인한다.
출력: 인자로 준 경로 하나. 부모 디렉터리가 없으면 만든다.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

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


def parse_header(raw: str) -> tuple[str, str]:
    """`"이름: 값"` 한 줄을 (이름, 값)으로 나눈다. 콜론이 없으면 인자 오류로 본다."""
    name, separator, value = raw.partition(":")
    if not separator:
        raise argparse.ArgumentTypeError(f"헤더는 '이름: 값' 형식이어야 한다: {raw!r}")
    return name.strip(), value.strip()


def load_form_data(path: Path) -> dict[str, str]:
    """POST 폼 데이터 JSON 파일을 읽는다. 최상위가 `필드명 → 값` 객체여야 한다."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit(f"{path}: 폼 데이터는 JSON 객체여야 한다(필드명 → 값).")
    return {str(key): str(value) for key, value in data.items()}


def dump(
    url: str,
    destination: Path,
    *,
    source: str,
    headers: dict[str, str],
    method: str = "get",
    form_data: dict[str, str] | None = None,
    verify: bool = True,
    follow_redirects: bool = False,
) -> int:
    """`url`을 받아 응답 원문을 `destination`에 쓰고, 쓴 글자 수를 반환한다."""
    kwargs: dict[str, Any] = {
        "source": source,
        "headers": headers,
        "verify": verify,
        "follow_redirects": follow_redirects,
    }
    if method == "post":
        response = http.post(url, data=form_data or {}, **kwargs)
    else:
        response = http.get(url, **kwargs)
    response.raise_for_status()
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(response.text, encoding="utf-8")
    return len(response.text)


def build_parser() -> argparse.ArgumentParser:
    """CLI 인자 정의 — 옵션의 의미는 모듈 docstring의 "실행법"이 함께 설명한다."""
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
    parser.add_argument(
        "--header",
        action="append",
        default=[],
        type=parse_header,
        metavar="'이름: 값'",
        help="프리셋 위에 더할 헤더(여러 번 지정 가능) — 그 소스가 추가로 보내는 것만",
    )
    parser.add_argument(
        "--method",
        default="get",
        choices=("get", "post"),
        help="요청 방식 — 그 소스의 _fetch_*_raw가 쓰는 것과 같게",
    )
    parser.add_argument(
        "--form-data",
        type=Path,
        help="POST 폼 데이터 JSON 파일(필드명 → 값). --method post일 때만 쓴다",
    )
    parser.add_argument(
        "--insecure",
        action="store_true",
        help="TLS 인증서 검증을 끈다 — 그 소스가 verify=False로 요청할 때만",
    )
    parser.add_argument(
        "--follow-redirects",
        action="store_true",
        help="리다이렉트를 따라간다 — 그 소스가 follow_redirects=True로 요청할 때만",
    )
    return parser


def main(argv: list[str]) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.method == "post" and args.form_data is None:
        parser.error(
            "--method post에는 --form-data가 필요하다(폼 필드가 없으면 빈 JSON 객체 파일)."
        )
    if args.method == "get" and args.form_data is not None:
        parser.error("--form-data는 --method post에서만 쓴다.")

    written = dump(
        args.url,
        args.destination,
        source=args.source,
        headers={**HEADER_PRESETS[args.headers], **dict(args.header)},
        method=args.method,
        form_data=load_form_data(args.form_data) if args.form_data else None,
        verify=not args.insecure,
        follow_redirects=args.follow_redirects,
    )
    print(f"[dump_fixture] {args.destination} 에 {written}자 저장")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
