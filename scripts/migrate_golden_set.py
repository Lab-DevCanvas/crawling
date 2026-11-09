"""파일에 있던 평가 질문 다섯을 **데이터베이스로 옮긴다** — 한 번 돌리면 끝나는 이전 작업.

실행:
    python scripts/migrate_golden_set.py [--dry-run]

## 왜 질문이 이 파일 안에 적혀 있는가

원래는 `pipelines/`의 질문 선언 파일 둘을 읽게 돼 있었다. 그런데 그 파일들을 **옮기기 전에
지웠고**(3단계 커밋), 그래서 읽을 것이 없는 스크립트가 "옮김 0개"를 성공으로 보고하고 있었다.
지운 내용은 git 이력에만 남아 있다.

그 상태를 고치는 방법은 둘이었다 — git 이력을 읽게 하거나, 옮길 것을 여기에 적거나. 앞은
배포된 이미지 안에서 성립하지 않는다(이미지에는 `.git`이 없다). 그래서 **옮길 다섯 질문을 이
파일이 들고 있다.** 한 번 돌고 나면 이 스크립트는 할 일이 없어진다.

## 왜 초안으로 넣는가

지워진 파일에는 **쓴 사람도 의도도 적혀 있지 않았다.** 그것 없이 품질로 올리면 "다른 사람이
보고 올렸다"는 사실을 꾸며 내는 것이 된다. 초안으로 들어가면 팀원이 보고 올리는 일이 남고, 그
일이 곧 이 질문들을 처음으로 **사람이 검토하는** 순간이 된다.

의도 자리에는 그 질문이 무엇을 드러내려는지를 적는다 — 질문 문구에서 읽히는 것만 적고, 없던
사람의 의도를 지어내지 않는다. 올린 뒤에도 의도는 고칠 수 있다(문구는 고칠 수 없다).

## 멱등하다

같은 식별자가 이미 있으면 건너뛴다. 두 번 돌려도 같은 결과이고, 그래야 중간에 끊겨도 다시
돌릴 수 있다.
"""

from __future__ import annotations

import argparse
import sys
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

#: 파일에서 온 질문의 작성자 자리. 사람 이름을 꾸며 넣지 않는다 — 꾸며 넣으면 "작성자가 아닌
#: 사람이 올린다"는 규칙이 그 가짜 이름에 걸린다.
FILE_AUTHOR = "이전(파일)"

#: 옮길 질문. `(id, 문구, 의도, 빈 결과가 정답인가)`.
MOVED: tuple[tuple[str, str, str, bool], ...] = (
    (
        "it-newcomer",
        "IT 분야 신입으로 취업하고 싶은데 지원할 수 있는 공고를 찾아줘",
        "경력을 요구하는 공고가 신입 질문의 답으로 섞이지 않는지 본다",
        False,
    ),
    (
        "design-contest",
        "대학생이 참가할 수 있는 디자인 공모전 알려줘",
        "분야(디자인)와 자격(대학생)을 함께 만족하는 것만 남는지 본다",
        False,
    ),
    (
        "housing-policy",
        "청년 주택 청약이나 전세 지원 정책이 있어?",
        "주거 지원을 묻는 질문에서 주택 정책이 빠지지 않는지 본다",
        False,
    ),
    (
        "quantum-security",
        "양자내성암호 관련 연구 인턴이나 프로젝트 있어?",
        "좁은 주제어가 흔한 낱말로 뭉개져 엉뚱한 공고를 끌어오지 않는지 본다",
        False,
    ),
    (
        "no-match",
        "남극 기지 요리사 모집 공고 있어?",
        "맞는 답이 없을 때 빈 결과를 내놓는지 본다 — 무언가를 내놓으면 그 자체가 실패다",
        True,
    ),
)


def main(argv: list[str] | None = None) -> int:
    load_env_file()
    parser = argparse.ArgumentParser(description="파일에 있던 평가 질문을 데이터베이스로 옮긴다.")
    parser.add_argument(
        "--dry-run", action="store_true", help="무엇을 옮길지만 찍는다. DB에 연결하지 않는다."
    )
    args = parser.parse_args(argv)

    if args.dry_run:
        for question_id, text, _intent, _empty in MOVED:
            print(f"{question_id}\t{text}")
        print(f"dry-run: 질문 {len(MOVED)}개를 옮길 것이다(초안으로)")
        return 0

    repository = QuestionRepository(get_batch_db())
    moved, skipped = 0, 0
    for question_id, text, intent, expects_empty in MOVED:
        try:
            repository.add(
                Question(
                    question_id=question_id,
                    text=text,
                    intent=intent,
                    author=FILE_AUTHOR,
                    status="draft",
                    gating=True,
                    expects_empty=expects_empty,
                    created_at=datetime.now(UTC),
                )
            )
            moved += 1
        except QuestionExists:
            skipped += 1
    print(f"[migrate_golden_set] 옮김 {moved}개, 이미 있어 건너뜀 {skipped}개 (전부 초안)")
    if moved + skipped != len(MOVED):
        print("[migrate_golden_set] 옮긴 수가 맞지 않는다 — 사람이 확인할 것", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
