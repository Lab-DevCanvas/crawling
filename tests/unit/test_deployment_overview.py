"""배포 구조 문서와 그 선언.

## 왜 기계가 봐야 하는가

구조 설명은 **코드가 바뀔 때 조용히 늙는다.** 컨테이너를 하나 더 띄우면 코드와 배포는 그것을
알지만 문서는 모르고, 그 문서를 읽은 사람이 없는 컨테이너를 찾는다. 처음 오는 사람이 먼저 읽는
문서라 그 비용이 특히 크다.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from scripts.gen_deployment_overview import DECLARATION, OUTPUT, main, render
from src.shared.config.containers import CONTAINERS


@pytest.fixture(scope="module")
def declaration() -> dict:
    return tomllib.loads(DECLARATION.read_text(encoding="utf-8"))


def test_the_committed_document_matches_the_declaration():
    """손으로 고친 문서를 통과시키지 않는다 — 다음 생성에서 그 손질이 사라진다."""
    assert OUTPUT.read_text(encoding="utf-8") == render()


def test_the_check_mode_agrees():
    assert main(["--check"]) == 0


def test_every_machine_in_the_declaration_has_containers_in_code(declaration):
    """선언에만 있는 기계는 **빈 칸**으로 그려진다 — 그 상태를 통과시키지 않는다."""
    from src.shared.config.containers import on_machine

    for machine_id in declaration["machines"]:
        assert on_machine(machine_id), f"{machine_id}에서 도는 컨테이너가 코드 목록에 없다"


def test_every_machine_in_code_is_declared(declaration):
    """반대쪽도 본다 — 코드에만 있는 기계는 문서에서 통째로 빠진다."""
    declared = set(declaration["machines"])
    running = {container.machine for container in CONTAINERS}

    assert running == declared, f"코드와 선언의 기계가 다르다: {running ^ declared}"


def test_every_machine_says_what_it_is_responsible_for(declaration):
    for machine_id, body in declaration["machines"].items():
        for field in ("role", "responsibility", "inbound", "owns_data"):
            assert str(body.get(field, "")).strip(), f"{machine_id}에 {field}가 없다"


def test_the_flows_say_what_wakes_them(declaration):
    """ "왜 그 시각에 도는가"가 이 문서의 핵심이다 — 비어 있으면 적을 이유가 없다."""
    flows = declaration["flows"]

    assert flows
    for flow in flows:
        for field in ("name", "trigger", "path"):
            assert str(flow.get(field, "")).strip(), f"{flow}에 {field}가 없다"


def test_the_declaration_points_at_the_generated_document(declaration):
    """선언이 가리키는 경로와 생성기가 쓰는 경로가 갈리면, 둘 다 조용히 맞는 상태가 된다."""
    declared = declaration["meta"]["generated_doc"]

    assert OUTPUT == Path(DECLARATION).parents[1] / declared


def test_the_document_carries_no_addresses_or_commands():
    """IP·호스트 이름·접속 명령은 여기 적지 않는다 — 공개 저장소에 운영 상세를 쌓지 않는다."""
    text = OUTPUT.read_text(encoding="utf-8")

    for forbidden in ("gcloud ", "ssh ", "sudo ", "@", "http://"):
        assert forbidden not in text, f"문서에 {forbidden!r}이 들어 있다"
    # 숫자 네 덩어리로 된 주소가 없는지 — 기계 이름 대신 역할로 부르기로 했다.
    import re

    assert not re.search(r"\b\d{1,3}(\.\d{1,3}){3}\b", text)


def test_the_document_describes_what_each_container_does():
    """이름만 적으면 처음 보는 사람에게 뜻이 없다."""
    text = OUTPUT.read_text(encoding="utf-8")

    assert "공개 API" in text
    assert "평가 작업대" in text
    assert "오케스트레이터" in text


# ---------------------------------------------------------------------------
# 생성기 자신이 **틀린 선언에서 터지지 않는가**
#
# 선언이 깨졌을 때 생성기가 예외로 죽으면, 고치는 사람은 생성기를 들여다보며 시간을 쓴다.
# 사유를 말하고 끝내는 쪽이 고칠 자리를 가리킨다.
# ---------------------------------------------------------------------------
def test_the_generator_rewrites_the_document(tmp_path, monkeypatch):
    import scripts.gen_deployment_overview as module

    target = tmp_path / "overview.md"
    monkeypatch.setattr(module, "OUTPUT", target)

    assert module.main([]) == 0
    assert target.read_text(encoding="utf-8").startswith("# 배포 구조")


def test_a_drifted_document_is_reported(tmp_path, monkeypatch, capsys):
    import scripts.gen_deployment_overview as module

    target = tmp_path / "overview.md"
    target.write_text("손으로 고친 글", encoding="utf-8")
    monkeypatch.setattr(module, "OUTPUT", target)

    assert module.main(["--check"]) == 1
    assert "어긋났다" in capsys.readouterr().err


def test_a_missing_declaration_says_so(tmp_path, monkeypatch):
    import scripts.gen_deployment_overview as module

    monkeypatch.setattr(module, "DECLARATION", tmp_path / "없는파일.toml")

    with pytest.raises(SystemExit, match="구조 선언이 없다"):
        module.render()


def test_a_machine_without_containers_is_drawn_as_empty(monkeypatch):
    """선언과 코드가 어긋난 상태를 **문서에 보이게** 둔다 — 조용히 그리지 않는다."""
    import scripts.gen_deployment_overview as module

    lines = module._machine_section("없는-기계", {"role": "유령", "responsibility": "x"})

    assert any("어긋났다" in line for line in lines)


def test_the_date_comes_from_the_declaration_not_the_filesystem():
    """파일 수정 시각에서 뽑으면 **새로 체크아웃한 기계에서 날짜가 달라진다** — 같은 내용인데
    드리프트로 보이고, CI에서 실제로 그렇게 걸렸다.

    두 생성기 모두 같은 함정을 밟았으므로 둘 다 본다.
    """
    import scripts.gen_deployment_overview as overview
    import scripts.gen_variants_reference as reference

    for module in (overview, reference):
        source = Path(module.__file__).read_text(encoding="utf-8")
        assert "st_mtime" not in source, f"{Path(module.__file__).name}이 파일 시간을 쓴다"


def test_a_declaration_without_a_date_is_refused(tmp_path, monkeypatch):
    """갱신일이 없으면 **사유를 말하고 멈춘다** — 오늘 날짜로 지어내면 날마다 드리프트가 생긴다."""
    import scripts.gen_deployment_overview as module

    broken = tmp_path / "topology.toml"
    broken.write_text('[meta]\ngenerated_doc = "x.md"\n', encoding="utf-8")
    monkeypatch.setattr(module, "DECLARATION", broken)

    with pytest.raises(SystemExit, match="updated"):
        module.render()
