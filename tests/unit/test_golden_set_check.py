"""정답집 자리 규칙이 실제로 잡는지.

후보 파일은 정답집과 **같은 모양**이다(사람이 행을 옮기는 일이 복사로 끝나도록). 같은 모양이면
그대로 정답집으로 읽히므로, 둘을 가르는 것은 모양이 아니라 자리다. 이 파일은 그 자리 규칙이
공회전하지 않는지 고정한다.
"""

from __future__ import annotations

from pathlib import Path

from scripts.checks.golden_set import (
    RULES,
    declaration_points_at_candidates,
    judged_candidates,
    missing_panel_only_questions,
)

_DECLARATION = """[pipelines]
order = ["rag"]

[metrics."rag.recall_at_k"]
pipeline = "rag"
direction = "higher_is_better"
min_sample_size = 2
noise_floor = 0.0
block_relative = 0.0
block_absolute = 0.1
"""


def _repo(tmp_path: Path, *, declaration: str = _DECLARATION) -> Path:
    (tmp_path / "pipelines" / "golden" / "_candidates").mkdir(parents=True)
    (tmp_path / "pipelines" / "evaluation_metrics.toml").write_text(declaration, encoding="utf-8")
    return tmp_path


def _questions(*blocks: str) -> str:
    return "\n".join(blocks)


def _question(name: str, *, gating: bool = True, items: str = "") -> str:
    return (
        f'[[questions]]\nid = "{name}"\ntext = "{name} 질문"\n'
        f"gating = {'true' if gating else 'false'}\n{items}"
    )


def test_a_judgement_made_inside_the_candidate_folder_is_caught(tmp_path: Path):
    """옮기지 않고 그 자리에서 매기면, 그 판정은 평가가 읽지 않는 자리에 산다."""
    repo = _repo(tmp_path)
    (repo / "pipelines" / "golden" / "_candidates" / "rag.toml").write_text(
        _question("q1", items='[[questions.items]]\nid = "a:1"\nlabel = "O"\n'),
        encoding="utf-8",
    )

    violations = judged_candidates(repo)

    assert len(violations) == 1
    assert "판정이 매겨져 있다" in violations[0]


def test_unjudged_candidates_are_fine(tmp_path: Path):
    """후보가 후보로 있는 것은 정상 상태다 — 그것까지 막으면 생성기를 돌릴 수 없다."""
    repo = _repo(tmp_path)
    (repo / "pipelines" / "golden" / "_candidates" / "rag.toml").write_text(
        _question("q1", items='[[questions.items]]\nid = "a:1"\nlabel = "unjudged"\n'),
        encoding="utf-8",
    )

    assert judged_candidates(repo) == []


def test_a_declaration_pointing_at_the_candidate_folder_is_caught(tmp_path: Path):
    """가리키면 기계가 낸 후보가 그대로 정답이 되고, 평가가 자기 출력을 자기 정답으로 채점한다."""
    repo = _repo(tmp_path, declaration=_DECLARATION + '\ngolden = "pipelines/golden/_candidates"\n')

    violations = declaration_points_at_candidates(repo)

    assert len(violations) == 1
    assert "_candidates" in violations[0]


def test_a_comment_explaining_the_candidate_folder_is_not_pointing_at_it(tmp_path: Path):
    """설명을 막으면 '왜 이 폴더가 정답집이 아닌가'를 파일 안에 쓸 수 없게 된다."""
    repo = _repo(tmp_path, declaration="# _candidates는 정답집이 아니다\n" + _DECLARATION)

    assert declaration_points_at_candidates(repo) == []


def test_panel_only_questions_are_required_once_the_gate_can_stand(tmp_path: Path):
    """집합 전부가 조합 선택에 쓰이면 관문을 통과시키는 모든 변경이 채택된다."""
    repo = _repo(tmp_path)
    golden = repo / "pipelines" / "golden" / "rag.toml"
    golden.write_text(_questions(_question("q1"), _question("q2")), encoding="utf-8")

    violations = missing_panel_only_questions(repo)

    assert len(violations) == 1
    assert "지표판 전용 질문이 없다" in violations[0]

    golden.write_text(
        _questions(_question("q1"), _question("q2"), _question("q3", gating=False)),
        encoding="utf-8",
    )
    assert missing_panel_only_questions(repo) == []


def test_a_thin_set_is_not_asked_for_a_panel_split(tmp_path: Path):
    """질문이 모자랄 때는 관문 자체가 서지 않으므로 요구하지 않는다."""
    repo = _repo(tmp_path)
    (repo / "pipelines" / "golden" / "rag.toml").write_text(_question("q1"), encoding="utf-8")

    assert missing_panel_only_questions(repo) == []


def test_every_rule_actually_looks_at_something():
    """대상이 0개인 규칙은 아무것도 막지 않는다. 그 상태도 통과이므로 아무도 모른다."""
    empty = Path(__file__).resolve().parents[2] / "존재하지-않는-경로"

    for label, rule in RULES.items():
        assert rule(empty), f"`{label}` 규칙이 빈 저장소에서도 통과한다 — 공회전한다"
