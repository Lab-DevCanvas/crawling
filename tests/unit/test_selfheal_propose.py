"""수정안을 만드는 단계 — **키가 없으면 꺼지고, 보내는 양에 상한이 있다.**

네트워크로 나가지 않는다. 모델을 부르는 자리를 대역으로 바꿔, 이 모듈이 **스스로 판단하는 것**
(키 없음·거절 글자·상한·빈 답)만 본다.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.propose_incident_fix import main as propose_main
from scripts.selfheal import propose
from src.shared.config import Settings
from src.shared.errors.ai_search import AIProviderError

CRAWLING_ROOT = Path(__file__).resolve().parents[2]
TRACEBACK = 'Traceback (most recent call last):\n  File "/app/src/api/main.py", line 3, in boot\n'
SOME_DIFF = "--- a/src/api/main.py\n+++ b/src/api/main.py\n@@\n-a\n+b\n"


def _settings(**extra: object) -> Settings:
    return Settings(_env_file=None, **extra)  # type: ignore[arg-type]


def test_without_a_key_it_does_not_call_the_model():
    """꺼진 것과 못 고친 것을 가를 수 있어야 한다 — 켜는 방법이 서로 다르다."""
    called: list[str] = []

    outcome = propose.propose(
        traceback_text=TRACEBACK,
        suspects=["src/api/main.py"],
        repo_root=CRAWLING_ROOT,
        settings=_settings(),
        ask=lambda prompt: called.append(prompt) or SOME_DIFF,
    )

    assert not outcome.usable
    assert "키가 없어" in outcome.note
    assert called == [], "키가 없는데 모델을 불렀다 — 돈이 나간다"


def test_with_no_suspects_it_does_not_call_the_model():
    outcome = propose.propose(
        traceback_text=TRACEBACK,
        suspects=[],
        repo_root=CRAWLING_ROOT,
        settings=_settings(selfheal_model_api_key="k"),
        ask=lambda _prompt: SOME_DIFF,
    )

    assert not outcome.usable
    assert "손댈 파일이 없다" in outcome.note


def test_a_refusal_is_not_a_patch():
    """모델이 "스키마를 바꿔야 한다"고 하면 그것을 diff로 읽어선 안 된다."""
    outcome = propose.propose(
        traceback_text=TRACEBACK,
        suspects=["src/api/main.py"],
        repo_root=CRAWLING_ROOT,
        settings=_settings(selfheal_model_api_key="k"),
        ask=lambda _prompt: "SCHEMA_CHANGE_NEEDED: 컬렉션에 필드가 필요하다",
    )

    assert not outcome.usable
    assert "SCHEMA_CHANGE_NEEDED" in outcome.note


def test_a_provider_failure_is_an_answer_not_a_crash():
    """장애 상황에 부르는 자리다 — 여기서 터지면 고장이 둘이 된다."""

    def boom(_prompt: str) -> str:
        raise AIProviderError("공급자가 거절했다")

    outcome = propose.propose(
        traceback_text=TRACEBACK,
        suspects=["src/api/main.py"],
        repo_root=CRAWLING_ROOT,
        settings=_settings(selfheal_model_api_key="k"),
        ask=boom,
    )

    assert not outcome.usable
    assert "모델 호출 실패" in outcome.note


def test_a_patch_comes_back_as_a_patch():
    outcome = propose.propose(
        traceback_text=TRACEBACK,
        suspects=["src/api/main.py"],
        repo_root=CRAWLING_ROOT,
        settings=_settings(selfheal_model_api_key="k"),
        ask=lambda _prompt: SOME_DIFF,
    )

    assert outcome.usable
    assert outcome.diff == SOME_DIFF


def test_the_prompt_carries_the_rules_and_the_traceback():
    prompt = propose.build_prompt(
        traceback_text=TRACEBACK, suspects=["src/api/main.py"], repo_root=CRAWLING_ROOT
    )

    assert "통합 diff" in prompt
    assert "tests/" in prompt, "건드리면 안 되는 자리를 적어 두지 않으면 거절될 안을 더 만든다"
    assert TRACEBACK.strip() in prompt


def test_the_prompt_is_bounded_and_says_so(tmp_path: Path):
    """상한이 없으면 한 건의 어려운 장애가 한 달 예산을 쓴다."""
    long_file = tmp_path / "src"
    long_file.mkdir()
    (long_file / "big.py").write_text("x = 1\n" * 20_000, encoding="utf-8")
    names = [f"src/one_{index}.py" for index in range(5)]
    (tmp_path / "src" / "one_0.py").write_text("y = 1\n", encoding="utf-8")

    prompt = propose.build_prompt(traceback_text=TRACEBACK, suspects=[*names], repo_root=tmp_path)

    assert prompt.count("## 파일:") == propose.MAX_FILES
    assert "보내지 않은 파일" in prompt


def test_a_long_file_is_cut_and_the_cut_is_announced(tmp_path: Path):
    """잘렸다고 말하지 않으면 모델이 '전체를 봤다'고 가정하고 엉뚱한 자리를 고친다."""
    big = "/".join(("src", "big.py"))
    (tmp_path / "src").mkdir()
    (tmp_path / big).write_text("x = 1\n" * 20_000, encoding="utf-8")

    prompt = propose.build_prompt(traceback_text=TRACEBACK, suspects=[big], repo_root=tmp_path)

    assert "길어서 잘랐다" in prompt
    assert len(prompt) < propose.MAX_CHARS_PER_FILE * 2


# --- 그림자 모드 입구 -------------------------------------------------------------


def test_the_shadow_mode_cli_reports_that_it_is_off(tmp_path: Path, capsys, monkeypatch):
    """키가 없는 환경에서 **조용히 성공하지 않는다** — 그러면 꺼진 것을 아무도 모른다."""
    path = tmp_path / "incident.txt"
    path.write_text(TRACEBACK, encoding="utf-8")
    monkeypatch.setattr("scripts.propose_incident_fix.get_settings", _settings)
    monkeypatch.setattr("scripts.propose_incident_fix.load_env_file", lambda: None)

    code = propose_main(["--traceback", str(path), "--out", str(tmp_path / "out.patch")])

    assert code == 3
    assert "키가 없어" in capsys.readouterr().out


def test_the_shadow_mode_cli_refuses_a_patch_that_crosses_the_line(
    tmp_path: Path, capsys, monkeypatch
):
    """경계를 넘은 안은 **적어 두고 거절한다** — 사람이 무엇이 나왔는지 봐야 한다."""
    path = tmp_path / "incident.txt"
    path.write_text(TRACEBACK, encoding="utf-8")
    out = tmp_path / "out.patch"
    forbidden = "--- a/scripts/checks/scope.py\n+++ b/scripts/checks/scope.py\n@@\n-a\n+b\n"
    monkeypatch.setattr(
        "scripts.propose_incident_fix.get_settings", lambda: _settings(selfheal_model_api_key="k")
    )
    monkeypatch.setattr("scripts.propose_incident_fix.load_env_file", lambda: None)
    monkeypatch.setattr(
        propose,
        "propose",
        lambda **_kwargs: propose.Proposal(diff=forbidden, model="m", note="받았다"),
    )

    code = propose_main(["--traceback", str(path), "--out", str(out)])
    printed = capsys.readouterr()

    assert code == 4
    assert out.read_text(encoding="utf-8") == forbidden
    assert "경계를 넘었다" in printed.err


def test_the_shadow_mode_cli_never_applies_what_it_made(tmp_path: Path, capsys, monkeypatch):
    """그림자 모드가 뜻하는 것은 하나다 — **적용하지 않는다.**"""
    path = tmp_path / "incident.txt"
    path.write_text(TRACEBACK, encoding="utf-8")
    out = tmp_path / "out.patch"
    monkeypatch.setattr(
        "scripts.propose_incident_fix.get_settings", lambda: _settings(selfheal_model_api_key="k")
    )
    monkeypatch.setattr("scripts.propose_incident_fix.load_env_file", lambda: None)
    monkeypatch.setattr(
        propose,
        "propose",
        lambda **_kwargs: propose.Proposal(diff=SOME_DIFF, model="m", note="받았다"),
    )
    before = (CRAWLING_ROOT / "src" / "api" / "main.py").read_text(encoding="utf-8")

    code = propose_main(["--traceback", str(path), "--out", str(out)])

    assert code == 0
    assert "적용하지 않았다" in capsys.readouterr().out
    assert (CRAWLING_ROOT / "src" / "api" / "main.py").read_text(encoding="utf-8") == before


@pytest.mark.parametrize("word", propose.REFUSALS)
def test_every_refusal_word_is_explained_in_the_rules(word: str):
    """규칙에 적지 않은 거절 글자는 모델이 쓸 이유가 없다."""
    assert word in propose.RULES


# --- 알림 ------------------------------------------------------------------------


def test_nothing_is_announced_when_the_loop_is_off(tmp_path: Path, monkeypatch) -> None:
    """키가 없어 꺼진 회차까지 보내면 그 알림은 매번 같은 말을 한다 — 그러면 진짜 수정안이
    나온 날도 묻힌다."""
    sent: list[str] = []
    path = tmp_path / "incident.txt"
    path.write_text(TRACEBACK, encoding="utf-8")
    monkeypatch.setattr("scripts.propose_incident_fix.get_settings", _settings)
    monkeypatch.setattr("scripts.propose_incident_fix.load_env_file", lambda: None)
    monkeypatch.setattr(
        "scripts.orchestration.notifications.automation_report",
        lambda *_a, **kwargs: sent.append(str(kwargs.get("title"))) or True,
    )

    code = propose_main(["--traceback", str(path), "--out", str(tmp_path / "o.patch")])

    assert code == 3
    assert sent == [], "꺼져 있다는 말을 알림으로 보냈다"


def test_a_real_proposal_is_announced_once(tmp_path: Path, monkeypatch) -> None:
    """사건당 한 번이다. 단계마다 보내면 한 고장이 네 줄이 되고, 그 넷 가운데 사람이 행동할
    수 있는 것은 마지막 하나다."""
    captured: list[dict] = []
    path = tmp_path / "incident.txt"
    path.write_text(TRACEBACK, encoding="utf-8")
    monkeypatch.setattr(
        "scripts.propose_incident_fix.get_settings",
        lambda: _settings(selfheal_model_api_key="k"),
    )
    monkeypatch.setattr("scripts.propose_incident_fix.load_env_file", lambda: None)
    monkeypatch.setattr(
        propose,
        "propose",
        lambda **_kwargs: propose.Proposal(diff=SOME_DIFF, model="m", note="받았다"),
    )
    monkeypatch.setattr(
        "scripts.orchestration.notifications.automation_report",
        lambda *_a, **kwargs: captured.append(dict(kwargs)) or True,
    )

    code = propose_main(["--traceback", str(path), "--out", str(tmp_path / "o.patch")])

    assert code == 0
    assert len(captured) == 1, "한 사건에 여러 번 보냈다"
    body = chr(10).join(str(line) for line in captured[0]["lines"])
    assert "고장:" in body, "원인을 적지 않았다"
    assert "판정:" in body, "경계 판정을 적지 않았다"
    assert captured[0]["attachments"][0].text == SOME_DIFF, "diff를 첨부하지 않았다"
