"""
정답집이 정답집인지 검사한다.

역할/범위: `pipelines/golden/`의 파일들이 **사람의 판정**을 담고 있는지, 기계가 낸 후보가
판정으로 둔갑하지 않았는지 본다. 판정의 서식 자체(판정 값, 중복 id, 빠진 열)는
`src/shared/config/golden_set.py`가 읽는 시점에 거절하므로 여기서 다시 보지 않는다 — 여기서
보는 것은 **파일이 어디에 있는가**에 걸린 규칙이다. 설계는 docs/evaluation-design.md 3절과 8절.

## 왜 필요한가

후보 파일은 정답집과 **같은 모양**이다. 같은 모양이어야 사람이 행을 옮기는 일이 복사로 끝나기
때문인데, 같은 모양이라는 것은 곧 **후보 파일이 정답집으로 읽힌다**는 뜻이다. 그래서 둘을
가르는 것은 모양이 아니라 자리이고, 자리는 사람이 지키지 않으면 지켜지지 않는다.

막는 것 셋:

1. **후보 폴더에 판정이 들어온 것.** 거기서 O/X를 매기면 판정이 "정답집이 아니다"라고 선언된
   폴더에 살고, 그 판정은 평가에 쓰이지 않으면서 쓰인다고 믿게 된다. 후보는 전부 미판정이어야
   한다.
2. **지표 선언이 후보 폴더를 가리키는 것.** 가리키면 기계가 낸 후보가 그대로 정답이 되고,
   평가가 자기 출력을 자기 정답으로 채점한다.
3. **관문이 설 만큼 질문이 모였는데 지표판 전용 질문이 하나도 없는 것.** 그 상태에서는 집합
   전부가 조합 선택에 쓰이므로, 관문을 통과시키는 모든 변경이 채택된다 — 그 중에는 정답에
   맞추는 변경도 있다. 질문이 그보다 적을 때는 관문 자체가 서지 않으므로 요구하지 않는다.

CI 연결은 `.github/workflows/ci.yml`과 `.pre-commit-config.yaml`에 있다.
"""

from __future__ import annotations

from pathlib import Path

#: 기계가 낸 후보가 사는 자리. 정답집이 아니다.
CANDIDATES_DIRNAME = "_candidates"

#: 지표 선언 파일. 후보 폴더를 가리키는지 본다.
METRICS_DECLARATION = Path("pipelines") / "evaluation_metrics.toml"


def _golden_dir(repo_root: Path) -> Path:
    return repo_root / "pipelines" / "golden"


def _candidate_files(repo_root: Path) -> list[Path]:
    directory = _golden_dir(repo_root) / CANDIDATES_DIRNAME
    if not directory.is_dir():
        return []
    return sorted(directory.glob("*.toml"))


def judged_candidates(repo_root: Path) -> list[str]:
    """후보 폴더에서 매겨진 판정.

    옮기지 않고 그 자리에서 매기면, 그 판정은 평가가 읽지 않는 자리에 산다.
    """
    from src.shared.config.golden_set import GoldenSetError, load_rag_golden_set

    violations: list[str] = []
    # 정답집 폴더 자체가 없는 것은 "볼 것이 없다"가 아니다. 사람의 판정이 사는 유일한 자리가
    # 사라진 것이고, 그러면 정답집을 요구하는 지표 전부가 빈 집합 위에서 돈다. 후보 폴더가
    # 없는 것은 반대로 정상이다 — 생성기를 아직 돌리지 않았을 뿐이다.
    if not _golden_dir(repo_root).is_dir():
        return [
            f"정답집 폴더 `{_golden_dir(repo_root).as_posix()}`가 없다 — 사람의 판정이 살 자리가 없다"
        ]
    for file in _candidate_files(repo_root):
        try:
            questions = load_rag_golden_set(file)
        except GoldenSetError as error:
            violations.append(f"후보 파일 `{file.as_posix()}`을 읽을 수 없다 — {error}")
            continue
        for question in questions:
            marked = sorted(question.relevant | question.irrelevant)
            if marked:
                violations.append(
                    f"후보 파일 `{file.as_posix()}`의 질문 '{question.id}'에 판정이 매겨져 있다"
                    f"({', '.join(marked[:3])}) — 판정은 `pipelines/golden/`의 정답집으로"
                    f" 옮겨야 평가가 읽는다"
                )
    return violations


def declaration_points_at_candidates(repo_root: Path) -> list[str]:
    """지표 선언이 후보 폴더를 가리키는 것."""
    declaration = repo_root / METRICS_DECLARATION
    if not declaration.is_file():
        return [f"지표 선언 `{METRICS_DECLARATION.as_posix()}`이 없다"]
    body = declaration.read_text(encoding="utf-8")
    # 주석에서 후보 폴더를 **설명하는 것**은 가리키는 것이 아니다. 그래서 주석을 뺀 뒤 본다.
    code = "\n".join(
        line.split("#", 1)[0] for line in body.splitlines() if not line.lstrip().startswith("#")
    )
    if CANDIDATES_DIRNAME in code:
        return [
            f"지표 선언이 `{CANDIDATES_DIRNAME}`를 가리킨다 — 기계가 낸 후보가 그대로 정답이"
            f" 되고, 평가가 자기 출력을 자기 정답으로 채점한다"
        ]
    return []


def missing_panel_only_questions(repo_root: Path) -> list[str]:
    """관문이 설 만큼 모였는데 지표판 전용 질문이 없는 것."""
    from src.shared.config.evaluation_metrics import EvaluationMetricsError, load_declaration
    from src.shared.config.golden_set import GoldenSetError, load_rag_golden_set

    try:
        declaration = load_declaration(repo_root / METRICS_DECLARATION)
    except EvaluationMetricsError as error:
        return [str(error)]
    try:
        questions = load_rag_golden_set(_golden_dir(repo_root) / "rag.toml")
    except GoldenSetError as error:
        return [f"정답집을 읽을 수 없다 — {error}"]

    gating = [question for question in questions if question.gating]
    # 관문이 요구하는 표본 수는 선언이 갖는다. 여기서 숫자를 다시 적으면 둘이 어긋난다.
    required = max(
        (spec.min_sample_size for spec in declaration.for_pipeline("rag").values()),
        default=0,
    )
    if len(gating) < required:
        return []
    if any(not question.gating for question in questions):
        return []
    return [
        f"관문용 질문이 {len(gating)}개로 관문이 설 만큼 모였는데 지표판 전용 질문이 없다"
        f" — 집합 전부가 조합 선택에 쓰이면 관문을 통과시키는 모든 변경이 채택된다"
    ]


#: 규칙 이름 → 판정 함수. 부류를 더하면 여기 한 줄을 더한다.
RULES = {
    "후보 폴더의 판정": judged_candidates,
    "선언이 후보를 가리킴": declaration_points_at_candidates,
    "지표판 전용 질문 부재": missing_panel_only_questions,
}


def check_repo(repo_root: Path) -> list[str]:
    """위반 목록. 비어 있으면 통과."""
    violations: list[str] = []
    for label, rule in RULES.items():
        violations += [f"[{label}] {message}" for message in rule(repo_root)]
    return violations
