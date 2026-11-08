"""정답집을 파일로 **내려받는다** — 질문·후보·판정을 JSON 한 장으로.

실행:
    python scripts/dump_golden_set.py [--output <경로>]

## 왜 이것이 먼저 필요한가

정답집이 저장소 파일에서 데이터베이스로 옮겨 가면, 사람이 매긴 판정이 **그 클러스터 하나에만**
남는다. 지금 쓰는 무료 클러스터에는 자동 백업이 없다 — 클러스터를 잃으면 정답집이 사라지고,
그것은 모든 지표의 밑바닥이 되돌릴 수 없이 사라지는 일이다. 그래서 파일을 지우기 **전에** 이
수단이 서야 한다(docs/evaluation-workbench-plan.md 6.3절).

## 왜 되돌리는 쪽은 만들지 않는가

이 덤프는 **읽기 전용**이다. 되돌리는 명령을 함께 두면 "어느 쪽이 참인가"가 둘이 되고, 그러면
누군가 덤프를 되돌려 사람이 그 뒤에 매긴 판정을 덮는 일이 가능해진다. 복구가 필요한 날에는
파일을 손에 들고 **의도를 말하면서** 넣는 것이 옳다.

## 무엇이 들어 있나

질문·후보·판정 전부와 모은 시각. 지표는 담지 않는다 — 그것은 회차가 계산하는 것이고, 같은
정답집에서 다시 나온다.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sized
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

from scripts.env_file import load_env_file  # noqa: E402
from src.infra.db import get_batch_db  # noqa: E402
from src.infra.repositories.golden_authoring_repository import (  # noqa: E402
    CANDIDATES,
    QUESTIONS,
)
from src.infra.repositories.judgement_repository import JUDGEMENTS  # noqa: E402

#: 기본 자리. 커밋되지 않는다 — 이것은 산출물이고, 보관은 받는 사람의 몫이다.
DEFAULT_OUTPUT = CRAWLING_ROOT / "evaluation" / "dumps"


def dump(db) -> dict[str, Any]:
    """세 컬렉션을 그대로 담는다. 모양을 바꾸지 않는 이유: 복구할 때 해석이 끼면 그 해석이
    틀렸을 때 복구가 조용히 어긋난다."""
    return {
        "dumped_at": datetime.now(UTC).isoformat(),
        QUESTIONS: list(db[QUESTIONS].find({}, {"_id": 0})),
        CANDIDATES: list(db[CANDIDATES].find({}, {"_id": 0})),
        JUDGEMENTS: list(db[JUDGEMENTS].find({}, {"_id": 0})),
    }


def main(argv: list[str] | None = None) -> int:
    load_env_file()
    parser = argparse.ArgumentParser(description="정답집(질문·후보·판정)을 JSON으로 내려받는다.")
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)

    document = dump(get_batch_db())
    counts = {
        name: len(document[name]) if isinstance(document[name], Sized) else 0
        for name in (QUESTIONS, CANDIDATES, JUDGEMENTS)
    }
    if not any(counts.values()):
        # 비었다고 실패시키지 않는다 — 아직 아무도 쓰지 않은 상태가 정상이고, 그때도 덤프
        # 수단이 도는 것을 확인해야 한다. 다만 수를 찍어 비었다는 사실이 보이게 한다.
        print("[dump_golden_set] 담을 것이 아직 없다 — 수단은 돈다")

    output = args.output or (
        DEFAULT_OUTPUT / f"{datetime.now(UTC).strftime('%Y-%m-%dT%H%M%SZ')}-golden.json"
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    print(f"[dump_golden_set] {output} ({', '.join(f'{k} {v}건' for k, v in counts.items())})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
