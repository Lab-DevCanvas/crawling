"""파일에 있던 평가 질문을 **데이터베이스로 옮긴다** — 한 번 돌리면 끝나는 이전 작업.

실행:
    python scripts/migrate_golden_set.py [--dry-run]

## 왜 이 스크립트가 있는가

질문의 자리가 저장소 파일에서 데이터베이스로 옮겨 간다(docs/evaluation-workbench-plan.md 3절).
옮기지 않으면 팀원이 작업대에 들어왔을 때 **빈 화면**을 보게 되고, 파일에 있던 질문은 지워질
때 함께 사라진다.

## 왜 초안으로 넣는가

파일에는 **쓴 사람도 의도도 적혀 있지 않다.** 그것 없이 품질로 올리면 "다른 사람이 보고
올렸다"는 사실을 꾸며 내는 것이 된다. 초안으로 들어가면 팀원이 보고 올리는 일이 남고, 그 일이
곧 이 질문들을 처음으로 **사람이 검토하는** 순간이 된다.

## 멱등하다

같은 식별자가 이미 있으면 건너뛴다. 두 번 돌려도 같은 결과이고, 그래야 중간에 끊겨도 다시
돌릴 수 있다.

## 판정이 적혀 있으면 멈춘다

파일의 `label`은 사람이 매긴 결과인데, **누가 언제 어떤 사유로** 매겼는지가 파일에는 없다. 그것
없이 판정으로 옮기면 사유 없는 판정이 정답집에 들어간다(그것은 틀렸는지 확인할 방법이 없는
정답이다). 그런 파일을 만나면 옮기지 않고 사람에게 말한다.
"""

from __future__ import annotations

import argparse
import sys
import tomllib
from datetime import UTC, datetime
from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

from scripts.env_file import load_env_file  # noqa: E402
from src.core.types.golden import Question  # noqa: E402
from src.infra.db import get_batch_db  # noqa: E402
from src.infra.repositories.golden_authoring_repository import (  # noqa: E402
    QuestionExists,
    QuestionRepository,
)

#: 옮길 파일. 둘 다 같은 질문을 담고 있었고(문구의 소유자가 갈려 있었다), 옮긴 뒤에는 하나가 된다.
SOURCES = (
    CRAWLING_ROOT / "pipelines" / "golden" / "rag.toml",
    CRAWLING_ROOT / "pipelines" / "evaluation_questions.toml",
)

#: 파일에서 온 질문의 작성자 자리. 사람 이름을 꾸며 넣지 않는다 — 꾸며 넣으면 "작성자가 아닌
#: 사람이 올린다"는 규칙이 그 가짜 이름에 걸린다.
FILE_AUTHOR = "이전(파일)"
MISSING_INTENT = "이전 전에는 의도를 적는 자리가 없었다 — 올리는 사람이 채운다"


def read_questions(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    entries = tomllib.loads(path.read_text(encoding="utf-8")).get("questions", [])
    return [entry for entry in entries if entry.get("id") and entry.get("text")]


def labelled(entries: list[dict]) -> list[str]:
    """판정이 적혀 있는 질문 — 옮기면 사유 없는 판정이 된다(머리말 참고)."""
    return [
        str(entry["id"])
        for entry in entries
        if any(item.get("label") in {"O", "X"} for item in entry.get("items", []))
    ]


def main(argv: list[str] | None = None) -> int:
    load_env_file()
    parser = argparse.ArgumentParser(description="파일의 평가 질문을 데이터베이스로 옮긴다.")
    parser.add_argument(
        "--dry-run", action="store_true", help="무엇을 옮길지만 찍는다. DB에 연결하지 않는다."
    )
    args = parser.parse_args(argv)

    merged: dict[str, dict] = {}
    blocked: list[str] = []
    for path in SOURCES:
        entries = read_questions(path)
        blocked.extend(labelled(entries))
        for entry in entries:
            # 먼저 읽은 파일이 이긴다 — 두 파일의 문구가 다르면 사람이 보고 고쳐야 한다.
            merged.setdefault(str(entry["id"]), entry)

    if blocked:
        print(
            "[migrate_golden_set] 판정이 적힌 질문이 있어 옮기지 않았다: "
            f"{', '.join(sorted(set(blocked)))}\n"
            "  누가 언제 어떤 사유로 매겼는지가 파일에 없어, 옮기면 사유 없는 판정이 된다.\n"
            "  그 판정을 버릴 것인지 사람이 정한 뒤에 다시 돌릴 것.",
            file=sys.stderr,
        )
        return 1

    if args.dry_run:
        for question_id, entry in sorted(merged.items()):
            print(f"{question_id}\t{entry['text']}")
        print(f"dry-run: 질문 {len(merged)}개를 옮길 것이다(초안으로)")
        return 0

    repository = QuestionRepository(get_batch_db())
    moved, skipped = 0, 0
    for question_id, entry in sorted(merged.items()):
        try:
            repository.add(
                Question(
                    question_id=question_id,
                    text=str(entry["text"]),
                    intent=MISSING_INTENT,
                    author=FILE_AUTHOR,
                    status="draft",
                    gating=bool(entry.get("gating", True)),
                    expects_empty=bool(entry.get("expects_empty", False)),
                    created_at=datetime.now(UTC),
                )
            )
            moved += 1
        except QuestionExists:
            skipped += 1
    print(f"[migrate_golden_set] 옮김 {moved}개, 이미 있어 건너뜀 {skipped}개 (전부 초안)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
