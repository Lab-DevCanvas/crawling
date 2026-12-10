"""관측·감사 정책 문서를 선언에서 만든다.

실행:
    python scripts/gen_observability_policy.py         # docs/observability-policy.md를 다시 쓴다
    python scripts/gen_observability_policy.py --check # 어긋났는지만 본다(CI가 쓰는 길)

로직: 이 파일. 읽는 것은 `deploy/observability.toml`이다.

## 왜 생성물인가

이 정책의 숫자들은 **코드에도 있다**(보존 기간, 첨부 길이 상한, 다시 보내는 횟수). 문서에 손으로
적으면 두 벌이 되고, 어긋나면 문서 쪽이 믿긴다 — 그러면 사람이 **없는 기록을 찾는다**("30일
보관이라던데 2주 전 것이 없다").

그래서 숫자는 코드가 소유하고, 선언이 같은 값을 적고, 둘이 같은지는 시험이 대조한다
(`tests/unit/test_observability_policy.py`). 이 생성기는 그 선언을 **읽는 순서로 풀어 놓는다.**

사람도 에이전트도 같은 글을 읽는다. 에이전트가 쓰기 좋은 것은 선언 자체이고, 이 문서는 그것을
"무엇이 왜 그렇게 정해졌는가"로 풀어 놓은 것이다.
"""

from __future__ import annotations

import argparse
import sys
import tomllib
from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

DECLARATION = CRAWLING_ROOT / "deploy" / "observability.toml"
#: 생성 대상. 선언이 같은 경로를 적고 있는지는 시험이 본다.
OUTPUT = CRAWLING_ROOT / "docs" / "observability-policy.md"

_HEADER = """# 관측·감사 정책 — 무엇을 남기고, 알림에 무엇을 싣는가

> 버전: {version} · 최종 갱신: {updated}
> 역할/범위: **자동 생성 문서다**(`python scripts/gen_observability_policy.py`). 손으로 고치지
> 않는다 — 정책의 단일 출처는 [`deploy/observability.toml`](../deploy/observability.toml)이고,
> 그 숫자가 코드와 같은지는 시험이 대조한다. 어디에 어떤 기계가 있는지는
> [배포 구조](./deployment-overview.md)가, 로그를 어떻게 남기는 관례인지는
> [에러 처리와 로깅](./error-handling-and-logging.md)이 갖는다.

이 정책이 답하려는 질문은 하나다: **서버를 뒤지지 않고 알림만으로 상황을 파악할 수 있는가.**

그 전에는 알림이 "색인 실행이 종료 코드 1로 끝났다"까지만 말했다. 그 글로 할 수 있는 일은
"그 기계의 로그를 보러 가라"뿐이어서, 알림이 하는 일이 깨우기밖에 없었다 — 그러면 사람은 알림을
보고도 미룬다. 아래의 모든 결정은 그 한 문장을 되돌리기 위한 것이다.
"""


def _declaration() -> dict[str, object]:
    if not DECLARATION.is_file():
        raise SystemExit(f"정책 선언이 없다: {DECLARATION}")
    return tomllib.loads(DECLARATION.read_text(encoding="utf-8"))


def _table(name: str, raw: dict[str, object]) -> dict[str, object]:
    section = raw.get(name)
    if not isinstance(section, dict):
        raise SystemExit(f"선언에 `[{name}]`이 없다")
    return section


def _text(section: dict[str, object], key: str) -> str:
    value = section.get(key)
    if not isinstance(value, str) or not value.strip():
        raise SystemExit(f"선언의 `{key}`가 비어 있다")
    return " ".join(value.split())


def _items(section: dict[str, object], key: str) -> list[str]:
    value = section.get(key)
    if not isinstance(value, list) or not value:
        raise SystemExit(f"선언의 `{key}`가 비어 있다")
    return [" ".join(str(one).split()) for one in value]


def boundaries(raw: dict[str, object]) -> list[dict[str, object]]:
    """선언된 경계들. 시험이 이 목록과 코드의 열거형을 대조하므로 밖에서도 부를 수 있게 둔다."""
    section = _table("scope", raw)
    found = section.get("boundary")
    if not isinstance(found, list) or not found:
        raise SystemExit("선언에 `[[scope.boundary]]`가 없다")
    for one in found:
        if not isinstance(one, dict):
            raise SystemExit(f"경계 선언이 표가 아니다: {one!r}")
        for key in ("kind", "what", "why"):
            if not isinstance(one.get(key), str) or not str(one[key]).strip():
                raise SystemExit(f"경계 선언의 `{key}`가 비어 있다: {one!r}")
        if not isinstance(one.get("records_start"), bool):
            raise SystemExit(f"경계 선언의 `records_start`가 참·거짓이 아니다: {one!r}")
    return list(found)


def _scope(raw: dict[str, object]) -> list[str]:
    section = _table("scope", raw)
    declared = boundaries(raw)
    lines = [
        "## 1. 무엇을 남기는가 — 경계와 실패",
        "",
        "남기는 것은 **경계**와 **모든 실패**다. 경계란 일이 시작하고 끝나는 자리를 말한다.",
        "",
        "**쓰는 자리가 있는 경계만 적는다.** 쓰지 않는 경계를 적으면 하루 요약에 영원히",
        "나타나지 않는 줄을 약속하고, 그것을 읽은 사람은 없는 기록을 찾는다 — 그래서 이 표와",
        "코드의 종류 열거형이 같은지는 시험이 대조한다.",
        "",
        "| 경계 | 시작도 남기나 | 왜 |",
        "|---|---|---|",
    ]
    lines += [
        f"| {' '.join(str(one['what']).split())}"
        f" | {'남긴다' if one['records_start'] else '남기지 않는다'}"
        f" | {' '.join(str(one['why']).split())} |"
        for one in declared
    ]
    lines += ["", f"실패: {_text(section, 'failures')}", "", "남기지 않는 것:", ""]
    lines += [f"- {one}" for one in _items(section, "excluded")]
    lines += [
        "",
        f"읽지 못한 종류는 `{_text(section, 'unreadable_kind')}`"
        ' 한 가지로 읽는다 — 흔히 쓰이는 종류를 기본값으로 두면 "읽지',
        '못했다"는 사실이 그 종류에 섞여 사라지고, 요약이 그 기록을 엉뚱한 줄에 센다. 이 값을',
        "쓰는 자리는 **읽는 쪽 하나**이고, 그래서 요약에 이 줄이 보이면 저장된 종류를 알아보지",
        "못한 기록이 있다는 뜻이다.",
        "",
    ]
    return lines


def _trace(raw: dict[str, object]) -> list[str]:
    section = _table("trace", raw)
    return [
        "## 2. 한 사건을 어떻게 엮는가 — 추적 식별자",
        "",
        "일이 세 기계에 걸쳐 있다. 식별자가 없으면 한 사건의 로그가 기계마다 따로 쌓이고, 사람이",
        "시각을 눈으로 맞춰 두 로그를 잇는다 — 그 맞추기는 회차가 겹치면 틀린다.",
        "",
        f"- 나르는 환경변수: `{_text(section, 'environment_variable')}`",
        f"- 어떻게: {_text(section, 'how')}",
        f"- 같은 회차면 같은 값: {_text(section, 'deterministic')}",
        "",
        "알림의 꼬리말에 이 글자가 적힌다. **알림만으로 상황을 파악한다는 목표는 찾아갈 손잡이가",
        "함께 와야 성립한다** — 요약을 읽고 더 봐야 할 때, 그 글자로 기계 안의 로그와 감사 기록을",
        "한 번에 거른다.",
        "",
    ]


def _retention(raw: dict[str, object]) -> list[str]:
    section = _table("retention", raw)
    days = section.get("ledger_days")
    owner = _text(section, "machine_owner")
    return [
        "## 3. 어디에 얼마나 — 보존",
        "",
        "두 겹으로 둔다. 기계 쪽은 디스크를 지키고, 되돌아보기는 원장이 책임진다.",
        "",
        "| 자리 | 보관 | 왜 |",
        "|---|---|---|",
        f"| 컨테이너 출력 | `{_text(section, 'machine_retention')}`와"
        f" `{_text(section, 'machine_size_cap')}` (`{owner}`가 소유) |"
        f" {_text(section, 'machine_logs')} |",
        f"| 배치 컨테이너 출력 | 같은 장치. 다만 **띄우는 자리가 로그 체계를 지정한다**"
        f" — 꼬리표 `{_text(section, 'batch_tag')}`"
        f" (`{_text(section, 'batch_owner')}`가 소유) |"
        f" {_text(section, 'batch_logs')} |",
        f"| 감사 원장 `{_text(section, 'ledger_collection')}` | {days}일 | {_text(section, 'ledger_expiry')} |",
        f"| 발행 이력 `{_text(section, 'posts_collection')}` | 지우지 않는다 |"
        f" {_text(section, 'posts_expiry')} |",
        f"| 사고 이력 `{_text(section, 'incident_file')}` |"
        f" {section.get('incident_days')}일 (`{_text(section, 'incident_owner')}`가 소유) |"
        f" {_text(section, 'incident_expiry')} |",
        "",
        "**기계 쪽 보관을 날짜로 환산해 적지 않는다.** 그 두 값의 소유자는 위 스크립트이고, 이",
        "문서는 그 글자를 그대로 옮긴다 — 환산한 숫자를 적어 두면 환산이 어긋난 것을 아무",
        f'검사도 보지 못한다. "며칠 전까지 되돌아본다"는 약속은 **원장이** 지킨다({days}일).',
        "",
    ]


def _alerting(raw: dict[str, object]) -> list[str]:
    section = _table("alerting", raw)
    lines = [
        "## 4. 알림에 무엇을 싣는가",
        "",
        "본문(요약)에 싣는 것:",
        "",
    ]
    lines += [f"- {one}" for one in _items(section, "summary")]
    lines += [
        "",
        f"반복 여부: {_text(section, 'recurrence')}",
        "",
        f"첨부: {_text(section, 'attachment')} 상한은"
        f" {section.get('attachment_limit_characters')}자다.",
        "",
        f"묶기: {_text(section, 'dedupe')} 다시 보내는 횟수는 {section.get('retry_limit')}번이다.",
        "",
        f"하루 요약: {_text(section, 'daily_digest')}",
        "",
        "본문과 상자에 **같은 글을 두 번 적지 않는다.** 전에는 평문과 상자가 같은 제목을 각각",
        '들고 있어 화면에 같은 줄이 두 번 찍혔고, 그 반복은 읽는 사람에게 "내용이 없다"는',
        "인상을 준다. 지금은 제목이 평문 한 줄에만 있고 상자는 알맹이만 갖는다.",
        "",
    ]
    return lines


def _masking(raw: dict[str, object]) -> list[str]:
    section = _table("masking", raw)
    return [
        "## 5. 비밀값 — 가리되 지우지 않는다",
        "",
        f"{_text(section, 'rule')}",
        "",
        f"{_text(section, 'single_owner')}",
        "",
        "**가리기는 보안 경계가 아니다.** 빠뜨릴 수 있고, 그래서 받는 채널을 공개된 곳에 두어서는",
        '안 된다. 이 체계는 "비밀값이 넘어가도 된다"는 판단 위에서 사고를 줄이는 장치다 — 그',
        "판단이 바뀌면 채널이 아니라 이 정책을 먼저 고쳐야 한다.",
        "",
    ]


def render() -> str:
    raw = _declaration()
    meta = _table("meta", raw)
    lines = [
        _HEADER.format(
            version=_text(meta, "version"),
            updated=_text(meta, "updated"),
        ).rstrip(),
        "",
    ]
    lines += _scope(raw)
    lines += _trace(raw)
    lines += _retention(raw)
    lines += _alerting(raw)
    lines += _masking(raw)
    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="관측·감사 정책 문서를 선언에서 만든다")
    parser.add_argument("--check", action="store_true", help="다시 쓰지 않고 어긋났는지만 본다")
    args = parser.parse_args(argv)

    rendered = render()
    if args.check:
        current = OUTPUT.read_text(encoding="utf-8") if OUTPUT.is_file() else ""
        if current == rendered:
            print("[gen_observability_policy] 문서가 선언과 같다")
            return 0
        print(
            "[gen_observability_policy] 문서가 선언과 어긋났다 — "
            "`python scripts/gen_observability_policy.py`로 다시 생성할 것",
            file=sys.stderr,
        )
        return 1
    OUTPUT.write_text(rendered, encoding="utf-8")
    print(f"[gen_observability_policy] {OUTPUT.name}을 다시 썼다")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
