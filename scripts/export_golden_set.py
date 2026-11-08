"""데이터베이스의 판정을 접어 `pipelines/golden/rag.toml`로 내보낸다.

실행:
    python scripts/export_golden_set.py [--dry-run]

## 흐름은 한 방향이다: 데이터베이스 -> 저장소 파일

진행 중인 판정은 여러 사람이 동시에 쓰므로 데이터베이스에 모이고, 확정된 정답집만 커밋된 파일로
얼린다(`docs/evaluation-platform.md` 2절). **거꾸로는 없다.** 커밋된 파일을 손으로 고치면
데이터베이스가 그것을 모르고, 다음 내보내기가 고친 내용을 조용히 덮어쓴다. 판정을 바꾸려면
표시 화면에서 새 판정을 덧붙인다. 이 스크립트도 파일을 쓸 뿐 커밋하지 않는다 — 커밋은 사람이 한다.

## 충돌은 `unjudged`로 쓰고 머리말에 적는다

사람 사이에 갈린 항목은 `label = "unjudged"`로 쓰고, 파일 머리의 생성 블록에 질문 id와 항목 id를
나열한다. 빼 버리면 의견이 갈렸다는 사실이 보이지 않게 되고, O나 X 중 하나로 쓰면 정해지지 않은
것을 정해진 것처럼 채점한다. `unjudged`는 "정해진 답이 없다"는 사실 그대로다. 파일을 읽는 사람은
머리말에서 무엇을 결정해야 하는지 바로 본다.

## 질문 정의는 기존 파일에서 가져온다

판정은 항목의 라벨만 갖는다. 질문의 `text`, `expects_empty`, `gating`은 커밋된 파일이 소유하므로
그대로 옮긴다. 판정이 있는 질문이 파일에 없으면 문구를 지어내지 않고 멈춘다.

## 거절하는 경우 (종료 코드 1)

- 사유가 빈 판정이 있다: 확인할 수 없는 정답을 얼리지 않는다. 판정을 이름으로 가리킨다.
- 판정이 있는 질문이 기존 파일에 없다.
- **이번 내보내기가 이미 확정된 판정을 지운다**: 흐름이 한 방향이라 데이터베이스가 곧 출처지만,
  데이터베이스가 비거나 엉뚱한 곳에 붙은 경우 그 손실이 정답집으로 번진다. 정답집은 모든 지표의
  밑바닥이라 **되돌릴 수 없는 손실**이다. 그래서 지우는 내보내기는 `--allow-removals`로 사람이
  의도를 말해야 성립한다 — 판정을 실제로 지웠을 때만 쓰는 손잡이다.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterable
from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

from scripts.env_file import load_env_file  # noqa: E402
from src.core.services.evaluation.judgements import (  # noqa: E402
    FoldedQuestion,
    fold,
    missing_rationale,
)
from src.infra.db import get_batch_db  # noqa: E402
from src.infra.repositories.judgement_repository import JudgementRepository  # noqa: E402
from src.shared.config.golden_set import (  # noqa: E402
    DEFAULT_GOLDEN_DIR,
    LABEL_IRRELEVANT,
    LABEL_RELEVANT,
    LABEL_UNJUDGED,
    GoldenQuestion,
    GoldenSetError,
    load_rag_golden_set,
)
from src.shared.config.judgement_scales import active_scale  # noqa: E402

DEFAULT_OUTPUT = DEFAULT_GOLDEN_DIR / "rag.toml"

#: 생성 블록의 경계. 다시 내보낼 때 이 사이만 갈아 끼우고 사람이 쓴 머리 설명은 보존한다.
_BEGIN = "# >>> 자동 생성 (export_golden_set.py) — 손으로 고치지 않는다"
_END = "# <<< 자동 생성 끝"


def _preserved_header(path: Path) -> list[str]:
    """기존 파일의 첫 질문 앞 머리 주석에서 생성 블록을 뺀 나머지."""
    if not path.exists():
        return []
    header: list[str] = []
    skipping = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("[[questions"):
            break
        if line == _BEGIN:
            skipping = True
        elif skipping:
            skipping = line != _END
        else:
            header.append(line)
    while header and not header[-1].strip():
        header.pop()
    return header


def _quote(value: str) -> str:
    # JSON 문자열은 TOML 기본 문자열의 부분집합이라 따옴표·줄바꿈 이스케이프가 그대로 통한다.
    return json.dumps(value, ensure_ascii=False)


def render(
    existing: Iterable[GoldenQuestion],
    folded: Iterable[FoldedQuestion],
    *,
    header: list[str],
) -> str:
    """정답집 파일 본문. 질문 순서는 기존 파일을 따르고, 판정만 새로 채운다."""
    by_id = {entry.question_id: entry for entry in folded}
    conflicts = [
        (entry.question_id, item) for entry in by_id.values() for item in sorted(entry.conflicted)
    ]

    lines = list(header)
    if lines:
        lines.append("")
    lines.append(_BEGIN)
    if conflicts:
        lines.append(
            "# 판정이 갈려 `unjudged`로 쓴 항목 — 질문이 모호한지 판단이 다른지 정해야 한다:"
        )
        lines.extend(f"#   {_quote(q)} / {_quote(i)}" for q, i in conflicts)
    else:
        lines.append("# 판정이 갈린 항목 없음")
    lines.append(_END)

    for question in existing:
        lines.append("")
        lines.append("[[questions]]")
        lines.append(f"id = {_quote(question.id)}")
        lines.append(f"text = {_quote(question.text)}")
        if question.expects_empty:
            lines.append("expects_empty = true")
        if not question.gating:
            lines.append("gating = false")
        entry = by_id.get(question.id)
        if entry is None:
            continue
        labelled = (
            [(item, LABEL_RELEVANT) for item in entry.relevant]
            + [(item, LABEL_IRRELEVANT) for item in entry.irrelevant]
            + [(item, LABEL_UNJUDGED) for item in entry.conflicted]
        )
        for item, label in sorted(labelled):
            lines.append("[[questions.items]]")
            lines.append(f"id = {_quote(item)}")
            lines.append(f'label = "{label}"')
    return "\n".join(lines) + "\n"


def _overwritten_labels(existing, folded) -> list[str]:
    """이번 내보내기로 **확정 판정이 사라지거나 뒤집히는** 자리.

    미판정이 없어지는 것은 세지 않는다 — 미판정은 확정된 적이 없어서 잃을 것이 없다. 세는 것은
    사람이 실제로 매긴 적합·부적합이 사라지거나 반대로 바뀌는 경우다.

    뒤집힘을 함께 세는 이유: 사라짐만 막으면 **O였던 항목이 X로 바뀌는 것은 소리 없이 지나간다.**
    둘 다 사람이 매긴 것을 코드가 덮는 일이고, 정답집은 모든 지표의 밑바닥이라 되돌릴 수 없는
    손실이 된다. 파일을 손으로 고쳤고 데이터베이스가 그것을 모르는 경우가 정확히 이 모양이다.
    """
    now = {entry.question_id: entry for entry in folded}
    changed: list[str] = []
    for question in existing:
        entry = now.get(question.id)
        after_relevant = entry.relevant if entry else frozenset()
        after_irrelevant = entry.irrelevant if entry else frozenset()
        after_settled = after_relevant | after_irrelevant
        for item_id in sorted(question.relevant | question.irrelevant):
            if item_id not in after_settled:
                changed.append(f"질문 {question.id} / 항목 {item_id}: 확정이 사라진다")
            elif (item_id in question.relevant) != (item_id in after_relevant):
                before = "O" if item_id in question.relevant else "X"
                changed.append(
                    f"질문 {question.id} / 항목 {item_id}: {before} -> "
                    f"{'O' if item_id in after_relevant else 'X'}로 뒤집힌다"
                )
    return changed


def main(argv: list[str] | None = None) -> int:
    load_env_file()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--allow-removals",
        action="store_true",
        help="이미 확정된 판정이 사라지거나 뒤집히는 내보내기를 허용한다(머리말 참고)",
    )
    args = parser.parse_args(argv)

    judgements = JudgementRepository(get_batch_db()).list_all()

    offenders = missing_rationale(judgements)
    if offenders:
        print("[export_golden_set] 사유가 빈 판정이 있어 내보내지 않았다:", file=sys.stderr)
        for judgement in offenders:
            print(
                f"  질문 {judgement.question_id} / 항목 {judgement.item_id} / "
                f"판정자 {judgement.judged_by}",
                file=sys.stderr,
            )
        return 1

    try:
        existing = load_rag_golden_set(args.output)
    except GoldenSetError as exc:
        print(f"[export_golden_set] 기존 정답집을 읽을 수 없다: {exc}", file=sys.stderr)
        return 1

    folded = fold(judgements, scale=active_scale())
    known = {question.id for question in existing}
    absent = sorted(entry.question_id for entry in folded if entry.question_id not in known)
    if absent:
        print(
            f"[export_golden_set] 판정이 있는 질문이 {args.output}에 없다: {', '.join(absent)} — "
            "질문 문구를 지어내지 않는다. 파일에 질문을 먼저 추가할 것",
            file=sys.stderr,
        )
        return 1

    overwritten = _overwritten_labels(existing, folded)
    if overwritten and not args.allow_removals:
        print(
            f"[export_golden_set] 이미 확정된 판정 {len(overwritten)}개가 사라지거나 뒤집히는 "
            "내보내기다 — 데이터베이스가 비었거나 엉뚱한 곳에 붙었거나, 파일을 손으로 고쳤을 수 "
            "있다. 실제로 그렇게 바꾼 것이라면 --allow-removals로 의도를 말할 것",
            file=sys.stderr,
        )
        for line in overwritten[:10]:
            print(f"  {line}", file=sys.stderr)
        return 1

    text = render(existing, folded, header=_preserved_header(args.output))
    settled = sum(len(entry.settled()) for entry in folded)
    conflicted = sum(len(entry.conflicted) for entry in folded)
    summary = f"질문 {len(folded)}개, 확정 {settled}개, 충돌 {conflicted}개"

    if args.dry_run:
        print(text)
        print(f"[export_golden_set] --dry-run: 파일을 쓰지 않았다 ({summary})")
        return 0

    args.output.write_text(text, encoding="utf-8")
    print(f"[export_golden_set] {args.output}에 썼다 ({summary}) — 검토 후 커밋할 것")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
