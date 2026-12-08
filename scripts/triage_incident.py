"""역추적 하나를 받아 **어디를 보고 무엇을 돌릴지** 말한다 — 모델 없이, 0원으로.

실행법:
    cd <저장소 루트>
    python scripts/triage_incident.py --traceback <파일>     # 알림 첨부를 그대로 넣는다
    cat 로그 | python scripts/triage_incident.py             # 표준 입력도 받는다
    python scripts/triage_incident.py --traceback x --json   # 기계가 읽을 꼴

이 스크립트는 자동 수정 루프의 2단계이고(`docs/self-healing-plan.md`), 사람도 그대로 쓴다 —
사고 알림을 받았을 때 "어디부터 볼까"와 "무엇을 돌려 볼까"에 답한다.

종료 코드는 언제나 0이다. **판정하지 않는다** — 역추적에 이 저장소의 파일이 없는 것도 답의
하나다(바깥 라이브러리나 인프라에서 터졌다는 뜻이고, 그때는 자동 수정 대상이 아니다).
"""

import argparse
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

from scripts.selfheal import impact, locate  # noqa: E402


def _read(source: str) -> str:
    """파일이 주어지면 그 파일, 아니면 표준 입력. 둘 다 없으면 빈 글."""
    if source:
        return Path(source).read_text(encoding="utf-8", errors="replace")
    if sys.stdin is None or sys.stdin.isatty():
        return ""
    return sys.stdin.read()


@dataclass(frozen=True)
class Triage:
    """역추적 하나에서 나온 답. 사전이 아니라 자료형으로 두는 이유는 **읽는 쪽이 칸 이름을
    틀릴 수 없게** 하기 위함이다 — 이 값을 다음 단계(수정안 만들기)가 그대로 받는다."""

    frames: list[str]
    suspects: list[str]
    keywords: list[str]
    touched: list[str]
    truncated: bool
    tests: list[str]


def triage(text: str, repo_root: Path) -> Triage:
    """역추적 → 볼 자리·검색어·돌릴 시험."""
    found = locate.frames(text, repo_root)
    files = locate.suspects(text, repo_root)
    reach = impact.spread(files, repo_root) if files else impact.Spread(frozenset(), False)
    return Triage(
        frames=[frame.label for frame in found],
        suspects=files,
        keywords=locate.keywords(text, repo_root),
        touched=sorted(reach.files),
        truncated=reach.truncated,
        tests=impact.tests_for(files, repo_root) if files else [],
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--traceback", default="", help="역추적이 담긴 파일. 없으면 표준 입력")
    parser.add_argument("--json", action="store_true", help="기계가 읽을 꼴로 낸다")
    args = parser.parse_args(argv)

    outcome = triage(_read(args.traceback), CRAWLING_ROOT)
    if args.json:
        print(json.dumps(asdict(outcome), ensure_ascii=False, indent=2))
        return 0

    if not outcome.suspects:
        print("[triage] 이 저장소의 파일이 역추적에 없다 — 자동 수정 대상이 아니다.")
        if outcome.frames:
            print(f"[triage] 읽은 칸 {len(outcome.frames)}개(모두 이 저장소 밖).")
        return 0

    print(f"[triage] 손댈 자리 {len(outcome.suspects)}곳 — 터진 자리부터")
    for one in outcome.suspects:
        print(f"  - {one}")
    print(f"[triage] 검색어: {', '.join(outcome.keywords) or '없음'}")
    print(f"[triage] 번진 파일 {len(outcome.touched)}개 → 돌릴 시험 {len(outcome.tests)}개")
    for one in outcome.tests:
        print(f"  - {one}")
    if outcome.truncated:
        print("[triage] 번지는 끝까지 보지 못했다(깊이 상한) — 선발이 좁을 수 있다.")
    if outcome.tests:
        print(f"[triage] 그대로 돌리려면: python -m pytest {' '.join(outcome.tests)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
