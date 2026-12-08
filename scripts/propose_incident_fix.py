"""고장 하나를 받아 **수정안을 만들고, 받을 수 있는지 판정해서 파일로 남긴다.**

실행법:
    cd <저장소 루트>
    python scripts/propose_incident_fix.py --traceback <파일>
    python scripts/propose_incident_fix.py --traceback <파일> --out proposal.patch

자동 수정 루프의 3단계 **그림자 모드**다(`docs/self-healing-plan.md`). 그림자 모드가 뜻하는
것은 하나다: **적용하지 않는다.** 이 스크립트는 고치지도, 머지하지도, 배포하지도 않는다 —
수정안을 글로 남기고 그 수정안이 경계를 지켰는지 말한다. 사람이 그 글을 보고 "이 루프에게
머지를 맡겨도 되는가"를 판단할 근거를 쌓는 것이 이 단계의 전부다.

종료 코드:

- `0` — 받을 수 있는 수정안을 만들었다.
- `3` — 수정안이 없다(키가 없어 꺼져 있거나, 모델이 "못 고친다"고 했거나, 손댈 파일이 없다).
- `4` — 수정안을 만들었지만 **경계를 넘었다.** 그 이유를 전부 적는다.

0과 나머지를 가르는 이유: 이 출력을 사람이 읽고, 나중에는 루프가 읽는다. "만들었다"와 "만들지
못했다"와 "만들었지만 버렸다"는 손 쓸 곳이 서로 다르다.
"""

import argparse
import sys
from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

from scripts.env_file import load_env_file  # noqa: E402
from scripts.selfheal import guard, locate, propose  # noqa: E402
from src.shared.config import get_settings  # noqa: E402

#: 수정안을 적어 두는 기본 자리. 적용하지 않으므로 저장소를 더럽히지 않는 자리에 둔다.
DEFAULT_OUT = "incident-proposal.patch"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--traceback", required=True, help="역추적이 담긴 파일")
    parser.add_argument("--out", default=DEFAULT_OUT, help="수정안을 적어 둘 파일")
    args = parser.parse_args(argv)

    load_env_file()
    settings = get_settings()
    text = Path(args.traceback).read_text(encoding="utf-8", errors="replace")
    suspects = locate.suspects(text, CRAWLING_ROOT)

    print(f"[propose] 손댈 자리 {len(suspects)}곳: {', '.join(suspects) or '없음'}")
    proposal = propose.propose(
        traceback_text=text, suspects=suspects, repo_root=CRAWLING_ROOT, settings=settings
    )
    if not proposal.usable:
        print(f"[propose] 수정안을 만들지 않았다 — {proposal.note}")
        return 3

    verdict = guard.judge(proposal.diff)
    Path(args.out).write_text(proposal.diff, encoding="utf-8")
    print(f"[propose] 수정안을 {args.out}에 적었다 (모델 {proposal.model})")
    print(f"[propose] 손대는 파일 {len(verdict.files)}개: {', '.join(verdict.files)}")

    if not verdict.allowed:
        print("[propose] **경계를 넘었다 — 적용하지 않는다:**", file=sys.stderr)
        for reason in verdict.reasons:
            print(f"  - {reason}", file=sys.stderr)
        return 4

    print("[propose] 경계 안이다. **적용하지 않았다** — 그림자 모드다(사람이 보고 판단한다).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
