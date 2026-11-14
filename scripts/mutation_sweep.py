"""검색 조합의 보호장치가 **실제로 막는지** 결함을 심어 확인한다.

실행: `python scripts/mutation_sweep.py` (저장소 루트에서)

## 왜 이것이 필요한가

시험이 초록인 것은 "시험이 돈다"는 뜻이고 "그 시험이 무엇을 막는다"는 뜻이 아니다. 이 저장소에서
실제로 두 번 일어났다 — 청크 ID의 전략 칸에 지금 전략의 이름을 박아도, 분류 모델에게 보여 주는
상태에서 구절 ID를 빼도, **모든 시험·타입·린트가 통과했다.** 그래서 결함을 심어 보고 빨간불이
되는지 센다.

**관문도 검사기도 아니다** — 이름을 `check_`로 두지 않은 이유이기도 하다.
CI에 넣지 않는 이유: 돌리는 데 오래 걸리고(묶음마다 시험을 다시 돈다), 여기
적힌 문자열은 코드가 바뀌면 자연히 어긋나 "심을 자리를 찾지 못했다"로 건너뛴다 — 그 건너뜀을
실패로 보면 손대는 사람이 이 파일을 지우는 쪽으로 간다. 보호장치를 손볼 때 사람이 돌린다.

**심은 결함은 반드시 되돌린다.** 각 묶음마다 원본을 복사해 두고 시험 뒤에 되돌리며, 끝난 뒤
`git status`가 깨끗한지 사람이 확인한다.
"""

import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

ROOT = Path.cwd()
BACKUP = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/mutate-backup")

MUTATIONS = [
    (
        "실패한 요청을 기록하지 않는다",
        "src/api/services/ai_search_service.py",
        '                status="failed",',
        '                status="ok-mutant",',
        "tests/unit/test_search_trace.py",
    ),
    (
        "기록 실패를 삼키지 않는다",
        "src/api/services/ai_search_service.py",
        '            logger.warning("검색 기록 실패 request_id=%s"',
        '            raise RuntimeError("mutated")  # (',
        "tests/unit/test_search_trace.py",
    ),
    (
        "기록의 출처를 늘 운영으로 적는다",
        "src/api/services/ai_search_service.py",
        "                    source=self.trace_source,",
        '                    source="operational",',
        "tests/unit/test_search_trace.py",
    ),
    (
        "쓰기 경로가 세대 정체를 대조하지 않는다",
        "src/infra/repositories/search_index_repository.py",
        "            if previous and previous != self.identity:",
        "            if False:",
        "tests/unit/test_search_index_contracts.py",
    ),
    (
        "세대 행에 전략을 적지 않는다",
        "src/infra/repositories/search_index_repository.py",
        "                (self.generation, self.model, self.dimension, self.chunk_strategy),",
        '                (self.generation, self.model, self.dimension, "char-v1"),',
        "tests/unit/test_search_index_contracts.py",
    ),
    (
        "칸을 더하는 문장을 내보내지 않는다",
        "src/infra/repositories/search_index_repository.py",
        '                "ALTER TABLE rag_generations ADD COLUMN IF NOT EXISTS "',
        '                "SELECT 1 -- "',
        "tests/unit/test_search_index_schema.py",
    ),
    (
        "선택지 밖의 답을 통과시킨다",
        "src/infra/ai_decision.py",
        "            if not isinstance(value, str) or value not in question.options:",
        "            if not isinstance(value, str):",
        "tests/unit/test_ai_decision_adapter.py",
    ),
    (
        "O/X 판정이 근거를 댈 수 있다고 선언한다",
        "src/core/services/search_relevance_decision.py",
        "        return RelevanceSelection(selected, grounded=False)",
        "        return RelevanceSelection(selected)",
        "tests/unit/test_relevance_decision.py tests/unit/test_ai_search.py",
    ),
    (
        "낱말 추출이 빈 목록을 돌려준다",
        "src/core/services/search_interpretation_decision.py",
        "    if not words:",
        "    if False:",
        "tests/unit/test_interpretation_decision.py",
    ),
    (
        "낱말 일치 방식을 무시하고 늘 전문 검색을 쓴다",
        "src/infra/repositories/activity_search_repository.py",
        '        if match == "substring":',
        "        if False:",
        "tests/unit/test_keyword_matching.py",
    ),
    (
        "모르는 청킹 전략 이름을 조립이 통과시킨다",
        "src/api/deps.py",
        "            build_chunker(variant.index.chunker)",
        "            pass",
        "tests/unit/test_search_variants.py",
    ),
    (
        "청크 ID의 전략 칸을 고정 문자열로 박는다",
        "src/core/services/search_indexing.py",
        "{chunker.name}",
        "char-v1",
        "tests/unit/test_chunking_contract.py",
    ),
]


def run(tests: str) -> int:
    return subprocess.run(
        [sys.executable, "-m", "pytest", *tests.split(), "-q", "--no-cov"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    ).returncode


def main() -> int:
    BACKUP.mkdir(parents=True, exist_ok=True)
    caught: list[str] = []
    missed: list[str] = []
    for label, path, old, new, tests in MUTATIONS:
        target = ROOT / path
        backup = BACKUP / path.replace("/", "__")
        shutil.copy2(target, backup)
        source = target.read_text(encoding="utf-8")
        if source.count(old) < 1:
            print(f"[건너뜀] {label}: 심을 자리를 찾지 못했다 — {old[:40]!r}")
            continue
        target.write_text(source.replace(old, new, 1), encoding="utf-8")
        code = run(tests)
        shutil.copy2(backup, target)
        (caught if code != 0 else missed).append(label)
        print(f"[{'잡힘' if code else '놓침'}] {label} (exit={code})")
    print(f"\n잡힘 {len(caught)} / 놓침 {len(missed)}")
    for label in missed:
        print(f"  놓친 자리: {label}")
    return 1 if missed else 0


if __name__ == "__main__":
    raise SystemExit(main())
