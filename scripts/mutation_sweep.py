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

#: 되돌림 판정과 리비전 기록의 **순서**를 심는 자리. 한 줄로 쓰면 따옴표가 뒤섞이므로
#: 꼬리만 떼어 둔다.
_REVISION_RECORD = " '%s\\n' \"$REVISION\" > deployed-revision"


MUTATIONS = [
    (
        # 저장 장애가 검색을 깨뜨리면, 되짚기 위해 둔 기록이 **고장의 원인**이 된다.
        "기록 저장 장애를 검색으로 흘린다",
        "src/core/services/search_trace.py",
        "        except Exception as exc:  # noqa: BLE001",
        "        except ValueError as exc:  # noqa: BLE001",
        "tests/unit/test_search_trace.py",
    ),
    (
        # 꺼 두었는데 담는 자리가 만들어지면, "끌 수 있다"는 선택지가 있다고 믿는 상태가 된다.
        "기록 스위치를 무시한다",
        "src/api/deps.py",
        "    if not get_settings().ai_trace_enabled:",
        "    if False:",
        "tests/unit/test_search_trace.py",
    ),
    (
        # 출처를 구별하지 않으면 평가 회차(조합 × 질문 수)가 사람의 검색과 섞여 집계가 틀린다.
        "기록의 출처를 적지 않는다",
        "src/api/deps.py",
        '            "source": trace_source,',
        '            "source": "operational",',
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
        "        if value not in question.options:",
        "        if value is None:",
        "tests/unit/test_ai_decision_adapter.py",
    ),
    (
        "맞는 공고가 없어도 후보를 내놓는다",
        "src/core/services/search_rerank_decision.py",
        "        if not likelihoods or max(likelihoods) < _NOTHING_FITS:",
        "        if not likelihoods:",
        "tests/unit/test_rerank_decision.py",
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
        "    if not words:\n        # 토큰조차",
        "    if False:\n        # 토큰조차",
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
        "기동 검증 실패가 health를 통과한다",
        "src/api/routers/meta.py",
        "    if error:",
        "    if False:",
        "tests/api/test_health.py",
    ),
    (
        "설정 오류가 프로세스를 죽인다",
        "src/api/main.py",
        "    except SearchVariantSetupError as error:",
        "    except ValueError as error:",
        "tests/api/test_health.py",
    ),
    (
        "지문이 꺼진 단계를 무시한다",
        "src/shared/config/variants.py",
        '*(f"off={stage}" for stage in dropped),',
        "",
        "tests/unit/test_search_variants.py",
    ),
    (
        "받은 설정이 컨테이너에 도달하지 않는다",
        "docker-compose.rag-gcp.yml",
        "env_file: [.env.rag-gcp, .env.rag-infisical]",
        "env_file: [.env.rag-gcp]",
        "tests/unit/test_rag_env_declaration.py",
    ),
    (
        "읽지 못한 지문으로 멀쩡한 배포를 되돌린다",
        "scripts/gcp_deploy_rag.sh",
        '  if [ -z "$fingerprint" ]; then',
        "  if false; then",
        "tests/unit/test_gcp_deploy_rag.py",
    ),
    (
        "되돌린 뒤에도 새 리비전을 기록한다",
        "scripts/gcp_deploy_rag.sh",
        "fi\nprintf" + _REVISION_RECORD,
        "printf" + _REVISION_RECORD + "\nfi",
        "tests/unit/test_gcp_deploy_rag.py",
    ),
    (
        "관문 값을 워크플로가 넘기지 않는다",
        ".github/workflows/deploy-gcp.yml",
        "          EXPECTED_SEARCH_VARIANT: ${{ env.EXPECTED_SEARCH_VARIANT }}",
        '          UNUSED_GATE_VALUE: ""',
        "tests/unit/test_gcp_deploy_rag.py",
    ),
    (
        "배포가 남아 있는 상시 워커를 그냥 둔다",
        "scripts/gcp_deploy_rag.sh",
        'if [ "$healthy" != true ] || [ -n "$worker_state" ]; then',
        'if [ "$healthy" != true ]; then',
        "tests/unit/test_gcp_deploy_rag.py",
    ),
    (
        "색인 DAG가 멈춘 상태로 태어난다",
        "dags/index_changes.py",
        "is_paused_upon_creation=False",
        "is_paused_upon_creation=True",
        "tests/unit/test_index_wakeup_owner.py",
    ),
    (
        # 이 헤더가 없으면 받는 쪽 앞단이 403으로 거절하고, 모든 알림이 조용히 사라진다.
        "보내는 쪽을 밝히지 않는다",
        "scripts/orchestration/notifications.py",
        '"User-Agent": USER_AGENT',
        '"X-Unused": USER_AGENT',
        "tests/unit/test_orchestration_notifications.py",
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


def verdict(code: int) -> bool:
    """시험이 그 결함을 **잡았는가.**

    따로 떼어 둔 이유: 이 판정이 뒤집히면 이 수단은 아무것도 심지 않고도 "전부 잡힌다"고
    보고한다 — 보호장치를 확인하는 수단이 거짓 초록을 내는 것이 가장 나쁜 고장이다. 그래서
    판정만 단위 시험으로 고정한다.
    """
    return code != 0


def main() -> int:
    BACKUP.mkdir(parents=True, exist_ok=True)
    caught: list[str] = []
    missed: list[str] = []
    stale: list[str] = []
    for label, path, old, new, tests in MUTATIONS:
        target = ROOT / path
        backup = BACKUP / path.replace("/", "__")
        shutil.copy2(target, backup)
        source = target.read_text(encoding="utf-8")
        if source.count(old) < 1:
            # **자리를 잃은 앵커는 실패다.** 조용히 넘기면 "놓침 0"이 그 사실을 덮는다 —
            # 실제로 포맷터가 줄을 바꾼 뒤 한 자리가 그렇게 덮였다. 코드가 바뀌어 자리가
            # 사라졌으면 앵커를 옮겨야 하고, 어디로 옮길지는 사람이 판단한다.
            print(f"[자리없음] {label}: 심을 자리를 찾지 못했다 — {old[:40]!r}")
            stale.append(label)
            continue
        # **반드시 되돌린다.** Ctrl-C나 중간 예외로 빠져나가면 심은 결함이 작업 트리에 남고,
        # 그 다음 사람은 자기가 만들지 않은 고장을 디버깅한다.
        try:
            target.write_text(source.replace(old, new, 1), encoding="utf-8")
            code = run(tests)
        finally:
            shutil.copy2(backup, target)
        (caught if verdict(code) else missed).append(label)
        print(f"[{'잡힘' if verdict(code) else '놓침'}] {label} (exit={code})")
    print(f"\n잡힘 {len(caught)} / 놓침 {len(missed)}")
    for label in missed:
        print(f"  놓친 자리: {label}")
    for label in stale:
        print(f"  앵커를 옮겨야 하는 자리: {label}")
    return 1 if missed or stale else 0


if __name__ == "__main__":
    raise SystemExit(main())
