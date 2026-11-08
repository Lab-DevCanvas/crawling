"""
등록 누락 검사를 고정한다.

이 검사기는 **반복된 결함의 공통 원인 하나**를 막는다: 새 구조물을 더할 때 등록할 자리가 여러
곳이고 그 등록을 사람이 기억해야 했다. 빠뜨려도 아무것도 실패하지 않아 오래 남았다.

그래서 이 검사기 자신이 **조용히 꺼지는 경로**를 막는 것이 중요하다. 읽지 못한 것을 통과로
처리하거나, 대상이 0개여도 통과하면 그 자리는 다시 검사 밖이 된다.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.checks.registration import (
    GATE_EXEMPT,
    RULES,
    RUNTIME_DIRS,
    STRUCTURE_EXEMPT,
    budget_free_default,
    check_repo,
    required_numeral,
    stale_exemptions,
    unbaselined_metrics,
    unregistered_checkers,
    unregistered_dags,
    unregistered_directories,
    unregistered_metrics,
    unregistered_runtime_dirs,
)

CRAWLING_ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# 저장소의 지금 상태
# ---------------------------------------------------------------------------
def test_the_real_repository_has_everything_registered():
    assert check_repo(CRAWLING_ROOT) == []


def test_every_rule_actually_looks_at_something():
    """대상이 0개인 규칙은 **아무것도 막지 않는다.** 그 상태도 통과이므로 아무도 모른다."""
    empty = Path(CRAWLING_ROOT) / "존재하지-않는-경로"

    for label, rule in RULES.items():
        if label == "낡은 예외":
            # 이 규칙은 "예외 목록이 실재를 가리키는가"라 빈 저장소에서 전부 위반이 된다.
            continue
        assert rule(empty), f"`{label}` 규칙이 빈 저장소에서도 통과한다 — 공회전한다"


# ---------------------------------------------------------------------------
# 읽지 못한 것을 통과로 처리하지 않는다
# ---------------------------------------------------------------------------
def test_an_unreadable_structure_document_is_a_violation(tmp_path):
    """읽지 못한 것을 "등록돼 있다"로 넘기면 검사가 조용히 꺼진다."""
    (tmp_path / "scripts").mkdir()
    violations = unregistered_directories(tmp_path)

    assert any("읽을 수 없다" in message for message in violations)


def test_an_unreadable_wiring_site_is_a_violation(tmp_path):
    assert any("공회전" in message for message in unregistered_checkers(tmp_path))


def test_no_checker_files_is_a_violation(tmp_path):
    """검사기를 하나도 못 찾았는데 통과하면, 폴더 이름이 바뀐 날 검사가 전부 꺼진다."""
    for relative in (".github/workflows", "scripts"):
        (tmp_path / relative).mkdir(parents=True)
    (tmp_path / ".github/workflows/ci.yml").write_text("있음", encoding="utf-8")
    (tmp_path / ".pre-commit-config.yaml").write_text("있음", encoding="utf-8")
    (tmp_path / "AGENTS.md").write_text("있음", encoding="utf-8")

    assert any("하나도 찾지 못했다" in m for m in unregistered_checkers(tmp_path))


def test_no_dag_ids_is_a_violation(tmp_path):
    (tmp_path / "dags").mkdir()
    (tmp_path / "tests/dags").mkdir(parents=True)
    (tmp_path / "tests/dags/test_dag_parsing.py").write_text("있음", encoding="utf-8")

    assert any("하나도 찾지 못했다" in m for m in unregistered_dags(tmp_path))


# ---------------------------------------------------------------------------
# 런타임 선언 — 배포되지 않거나 이미지에 없으면 둘 다 위반
# ---------------------------------------------------------------------------
def test_a_runtime_dir_missing_from_the_deploy_decision_is_a_violation(tmp_path):
    for name in RUNTIME_DIRS:
        (tmp_path / name).mkdir()
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/should_deploy.sh").write_text("grep -Eq '^(src/)'", encoding="utf-8")
    (tmp_path / ".dockerignore").write_text("", encoding="utf-8")

    assert any("배포 판정 경로에 없다" in m for m in unregistered_runtime_dirs(tmp_path))


def test_a_runtime_dir_excluded_from_the_image_is_a_violation(tmp_path):
    for name in RUNTIME_DIRS:
        (tmp_path / name).mkdir()
    (tmp_path / "scripts").mkdir()
    pattern = "|".join(f"{name}/" for name in RUNTIME_DIRS)
    (tmp_path / "scripts/should_deploy.sh").write_text(f"grep -Eq '^(|{pattern}'", encoding="utf-8")
    (tmp_path / ".dockerignore").write_text(
        "\n".join(f"{n}/" for n in RUNTIME_DIRS), encoding="utf-8"
    )

    assert any("서버에 없다" in m for m in unregistered_runtime_dirs(tmp_path))


def test_a_runtime_dir_that_vanished_is_a_violation(tmp_path):
    """목록이 사라진 폴더를 가리키면 그 규칙은 아무것도 보지 않는다."""
    (tmp_path / "scripts").mkdir()

    assert any("실재하지 않는다" in m for m in unregistered_runtime_dirs(tmp_path))


# ---------------------------------------------------------------------------
# 예외는 이유와 함께, 그리고 낡으면 지운다
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("exemptions", [STRUCTURE_EXEMPT, GATE_EXEMPT])
def test_every_exemption_states_a_reason(exemptions):
    """이유 없는 예외는 영구히 남아 그 자리를 다시 검사 밖으로 만든다."""
    for name, reason in exemptions.items():
        assert len(reason.strip()) >= 20, f"`{name}`의 예외 사유가 너무 짧다"


def test_a_stale_exemption_is_reported():
    assert stale_exemptions(CRAWLING_ROOT) == []


# ---------------------------------------------------------------------------
# 수사
# ---------------------------------------------------------------------------
def test_an_out_of_range_count_is_refused():
    """조용히 통과하면 개수 확인이 꺼진다."""
    with pytest.raises(ValueError, match="수사 목록에 없는"):
        required_numeral(99)


def test_the_numeral_for_the_current_dag_count_exists():
    from tests.unit.test_dag_count_in_docs import dag_count

    assert required_numeral(dag_count())


# ---------------------------------------------------------------------------
# 평가 지표 — 선언·구현·기준선이 어긋나면 각 규칙이 실제로 울린다
# ---------------------------------------------------------------------------
def _write_declaration(root: Path, metrics: dict[str, str]) -> None:
    """`pipelines/evaluation_metrics.toml`만 짓는다. `metrics`는 이름 → 추가 열(TOML 조각)."""
    body = ['[pipelines]\norder = ["collection"]\n']
    for name, extra in metrics.items():
        body.append(
            f'[metrics."{name}"]\npipeline = "collection"\ndirection = "higher_is_better"\n'
            f"min_sample_size = 1\nnoise_floor = 0.01\nblock_relative = 0.1\n"
            f"block_absolute = 0.05\n{extra}\n"
        )
    (root / "pipelines").mkdir(parents=True, exist_ok=True)
    (root / "pipelines/evaluation_metrics.toml").write_text("\n".join(body), encoding="utf-8")


def test_a_declared_metric_without_implementation_is_a_violation(tmp_path):
    """선언만 있고 구현이 없는 지표를 통과시키면, 돌지 않은 지표가 나빠지지 않은 것처럼 보인다."""
    _write_declaration(tmp_path, {"collection.never_implemented": ""})

    assert any("collection.never_implemented" in m for m in unregistered_metrics(tmp_path))


def test_an_implemented_metric_marked_needs_budget_is_a_violation(tmp_path):
    """예산 필요 지표에 구현이 붙은 걸 못 잡으면, 무예산 회차가 조용히 공급자를 부른다."""
    _write_declaration(tmp_path, {"collection.duplicate_rate": "needs_budget = true"})

    assert any("collection.duplicate_rate" in m for m in budget_free_default(tmp_path))


def test_a_baseline_column_missing_from_the_declaration_is_a_violation(tmp_path):
    """지운 지표의 기준선이 남아도 통과하면, 죽은 열이 기준선에 쌓인다."""
    _write_declaration(tmp_path, {"collection.duplicate_rate": ""})
    # 경로를 조각으로 짓는다 — 통째로 적으면 저장소에 없는 경로를 인용한 것이 되어 경로
    # 검사기가 막는다(이 파일은 첫 회차가 만든다).
    baseline = tmp_path / "evaluation" / "baseline"
    baseline.mkdir(parents=True)
    (baseline / "collection.json").write_text(
        '{"metrics": {"collection.duplicate_rate": 0.1, "collection.removed_metric": 0.2}}',
        encoding="utf-8",
    )

    violations = unbaselined_metrics(tmp_path)

    assert any("collection.removed_metric" in m for m in violations)
    assert not any("collection.duplicate_rate" in m for m in violations)
