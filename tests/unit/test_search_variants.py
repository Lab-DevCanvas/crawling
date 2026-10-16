"""
검색 변형 선언이 **실제로 조립을 가르는지** 고정한다.

**왜 이 파일이 필요한가**: 선언 파일은 틀려도 아무 소리를 내지 않을 수 있는 종류의 설정이다.
단계 이름을 오타내거나 모르는 구현을 적었을 때 조용히 기본 조합으로 떨어지면, 평가는 **같은
조합을 두 번 돌리고 "차이 없음"을 말한다** — 정상으로 보이면서 틀린 결론을 내놓는 상태라서,
파싱과 조립 양쪽에서 거절하는 것을 여기서 고정한다.

조립까지 보는 이유: 파서만 테스트하면 "선언은 읽혔지만 조립이 그 값을 쓰지 않는" 상태를 못 잡는다.
그 상태에서는 선언을 아무리 고쳐도 도는 것이 바뀌지 않는다.
"""

from __future__ import annotations

import pytest

from src.shared.config import get_settings
from src.shared.config.variants import (
    DEFAULT_VARIANTS_PATH,
    NONE_IMPLEMENTATION,
    STAGE_NAMES,
    VariantDeclarationError,
    load_catalog,
)

# 모든 단계를 채운 최소 선언 — 테스트가 고치고 싶은 부분만 바꿔 쓴다.
_ALL_STAGES = {
    "query_interpreter": "google",
    "keyword_retriever": "activity",
    "embedding": "google",
    "vector_retriever": "search_index",
    "relevance": "google",
    "reranker": "google",
    "generator": "google",
}


def _write(tmp_path, *, default="baseline", variants=None):
    """선언 파일을 만들어 경로를 돌려준다."""
    bodies = variants if variants is not None else {"baseline": dict(_ALL_STAGES)}
    lines = [f'default = "{default}"']
    for name, stages in bodies.items():
        lines.append(f'\n[variants."{name}"]')
        lines.append('description = "테스트"')
        lines.append(f'\n[variants."{name}".stages]')
        lines += [f'{stage} = "{impl}"' for stage, impl in stages.items()]
    path = tmp_path / "variants.toml"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# 저장소에 커밋된 선언 그 자체
# ---------------------------------------------------------------------------
def test_the_committed_declaration_loads():
    """실제로 쓰는 파일이 읽히지 않으면 서버가 뜨지 않는다 — 그 사실을 배포 뒤에 알면 늦다."""
    catalog = load_catalog()

    assert catalog.default in catalog.variants
    assert DEFAULT_VARIANTS_PATH.exists()


def test_the_committed_declaration_fills_every_stage():
    """단계 하나가 빠진 변형이 들어오면, 그 단계는 조립에서 조용히 사라진다."""
    for name, variant in load_catalog().variants.items():
        assert set(variant.stages) == STAGE_NAMES, f"변형 '{name}'의 단계가 빠졌다"


def test_the_stage_names_match_the_ports():
    """선언에 쓰는 단계 이름이 Port와 어긋나면, 선언이 실제 구조를 말하지 않게 된다.

    목록을 손으로 적어 두는 대가를 여기서 갚는다 — Port를 하나 더하고 목록을 잊으면 이 테스트가
    잡는다(파서가 Port 모듈을 import하면 레이어 규칙을 깨므로 자동 생성하지 않는다).
    """
    import src.core.ports.ai_search as ports

    port_stages = {
        name.removesuffix("Port").lower()
        for name in dir(ports)
        if name.endswith("Port") and not name.startswith("_")
    }
    declared = {stage.replace("_", "") for stage in STAGE_NAMES}

    # 색인 쓰기는 검색 경로가 아니라 색인 경로의 Port라 변형 선언의 대상이 아니다.
    assert declared == port_stages - {"searchindexwriter"}


# ---------------------------------------------------------------------------
# 말이 되지 않는 선언은 읽는 시점에 거절한다
# ---------------------------------------------------------------------------
def test_an_unknown_stage_name_is_refused(tmp_path):
    """오타난 단계 이름이 통과하면 그 단계는 선언에 없는 것과 같아진다."""
    path = _write(tmp_path, variants={"baseline": {**_ALL_STAGES, "rerankr": "google"}})

    with pytest.raises(VariantDeclarationError, match="모르는 단계"):
        load_catalog(path)


def test_a_missing_stage_is_refused(tmp_path):
    """빠뜨린 단계를 기본값으로 채우면 선언이 조합 전체를 말하지 않게 된다."""
    stages = {k: v for k, v in _ALL_STAGES.items() if k != "reranker"}
    path = _write(tmp_path, variants={"baseline": stages})

    with pytest.raises(VariantDeclarationError, match="적히지 않은 단계"):
        load_catalog(path)


def test_a_default_that_is_not_declared_is_refused(tmp_path):
    """기본 변형이 없는데 읽히면, 무엇이 도는지 아무도 모르는 상태로 뜬다."""
    path = _write(tmp_path, default="없는-변형")

    with pytest.raises(VariantDeclarationError, match="기본 변형"):
        load_catalog(path)


def test_an_empty_implementation_name_is_refused(tmp_path):
    path = _write(tmp_path, variants={"baseline": {**_ALL_STAGES, "relevance": "  "}})

    with pytest.raises(VariantDeclarationError, match="비어 있다"):
        load_catalog(path)


def test_a_missing_file_says_so(tmp_path):
    with pytest.raises(VariantDeclarationError, match="선언 파일이 없다"):
        load_catalog(tmp_path / "없는파일.toml")


def test_asking_for_an_undeclared_variant_does_not_fall_back(tmp_path):
    """없는 이름을 물었을 때 기본값으로 떨어지면, "다른 조합을 띄웠다고 생각했는데 운영과 같은
    것이 돌고 있었다"가 되고 그 상태는 어떤 오류도 내지 않는다."""
    catalog = load_catalog(_write(tmp_path))

    with pytest.raises(VariantDeclarationError, match="선언에 없다"):
        catalog.get("쓰지-않는-이름")


# ---------------------------------------------------------------------------
# `none`은 "쓰지 않는다"를 뜻한다
# ---------------------------------------------------------------------------
def test_none_means_the_stage_is_not_used(tmp_path):
    stages = {**_ALL_STAGES, "reranker": NONE_IMPLEMENTATION}
    catalog = load_catalog(_write(tmp_path, variants={"baseline": stages}))
    variant = catalog.get("baseline")

    assert variant.uses("relevance") is True
    assert variant.uses("reranker") is False


def test_asking_about_a_stage_the_variant_does_not_declare_is_refused(tmp_path):
    variant = load_catalog(_write(tmp_path)).get("baseline")

    with pytest.raises(VariantDeclarationError, match="적혀 있지 않다"):
        variant.uses("없는_단계")


# ---------------------------------------------------------------------------
# 조립이 선언을 실제로 쓰는가 — 이 묶음이 이 작업의 완료 기준이다
# ---------------------------------------------------------------------------
def _variant(monkeypatch, tmp_path, stages, *, settings=None):
    """선언과 설정을 바꿔 조립한 검색 서비스를 돌려준다."""
    from src.api import deps

    path = _write(tmp_path, variants={"baseline": stages})
    monkeypatch.setattr(deps, "load_catalog", lambda: load_catalog(path))
    for key, value in (settings or {}).items():
        monkeypatch.setenv(key.upper(), value)
    monkeypatch.setenv("AI_SEARCH_ENABLED", "true")
    get_settings.cache_clear()
    return deps


@pytest.fixture(autouse=True)
def _clear_settings_cache():
    yield
    get_settings.cache_clear()


def test_the_declaration_decides_whether_a_stage_is_assembled(monkeypatch, tmp_path, fake_db):
    """선언에서 `none`으로 바꾸면 그 단계가 실제로 빠진다.

    이것이 이 작업의 핵심이다 — 선언을 고쳐도 도는 것이 바뀌지 않으면 변형이라는 개념 자체가
    성립하지 않는다.
    """
    switches = {"ai_vector_enabled": "true", "ai_rerank_enabled": "true", "ai_postgres_dsn": "x"}

    deps = _variant(monkeypatch, tmp_path, dict(_ALL_STAGES), settings=switches)
    with_reranker = deps.get_ai_search_service(fake_db)

    deps = _variant(
        monkeypatch,
        tmp_path,
        {**_ALL_STAGES, "reranker": NONE_IMPLEMENTATION},
        settings=switches,
    )
    without_reranker = deps.get_ai_search_service(fake_db)

    assert with_reranker.reranker is not None
    assert without_reranker.reranker is None


def test_a_switch_can_turn_a_stage_off_but_not_on(monkeypatch, tmp_path, fake_db):
    """**방향이 한쪽이다.** 선언이 구현을 적어 두었더라도 스위치가 꺼져 있으면 꺼진 채로 돈다.

    이 성질이 없으면 "어느 쪽이 이겼는가"를 사람이 추측해야 하고, 그러면 꺼진 줄 알았던 기능이
    돌고 있는 상태가 만들어진다.
    """
    deps = _variant(
        monkeypatch,
        tmp_path,
        dict(_ALL_STAGES),
        settings={"ai_rerank_enabled": "false", "ai_vector_enabled": "false"},
    )
    service = deps.get_ai_search_service(fake_db)

    assert service.reranker is None
    assert service.vector is None


def test_an_unknown_implementation_is_refused_at_assembly(monkeypatch, tmp_path, fake_db):
    """파서는 이름의 생김새만 보므로, 조립이 아는 이름인지는 조립이 봐야 한다."""
    deps = _variant(monkeypatch, tmp_path, {**_ALL_STAGES, "relevance": "아직-없는-분류기"})

    with pytest.raises(VariantDeclarationError, match="모르는 구현"):
        deps.get_ai_search_service(fake_db)


@pytest.mark.parametrize("stage", ["query_interpreter", "keyword_retriever", "generator"])
def test_a_required_stage_cannot_be_turned_off(monkeypatch, tmp_path, fake_db, stage):
    """끌 수 없는 단계를 끄면 요청을 받은 뒤에야 터지고, 그 실패는 설정 오류가 아니라 서버 결함처럼
    보인다 — 조립에서 먼저 거절한다."""
    deps = _variant(monkeypatch, tmp_path, {**_ALL_STAGES, stage: NONE_IMPLEMENTATION})

    with pytest.raises(VariantDeclarationError, match="끌 수 없다"):
        deps.get_ai_search_service(fake_db)


def test_the_setting_selects_which_variant_runs(monkeypatch, tmp_path, fake_db):
    """환경에서 변형을 고를 수 있어야 개발 환경만 다른 조합으로 띄울 수 있다."""
    from src.api import deps as deps_module

    path = _write(
        tmp_path,
        variants={
            "baseline": dict(_ALL_STAGES),
            "no-rerank": {**_ALL_STAGES, "reranker": NONE_IMPLEMENTATION},
        },
    )
    monkeypatch.setattr(deps_module, "load_catalog", lambda: load_catalog(path))
    monkeypatch.setenv("AI_SEARCH_ENABLED", "true")
    monkeypatch.setenv("AI_RERANK_ENABLED", "true")
    monkeypatch.setenv("SEARCH_VARIANT", "no-rerank")
    get_settings.cache_clear()

    assert deps_module.get_ai_search_service(fake_db).reranker is None


# ---------------------------------------------------------------------------
# 망가진 파일을 거절하는 가드들
#
# 거절하는 것이 존재 이유인 코드라, 한 번도 실행되지 않은 상태로 두면 "막고 있다고 믿지만 막지
# 않는" 가드가 된다. 각 가드가 실제로 그 메시지를 내는 것을 여기서 고정한다.
# ---------------------------------------------------------------------------
def _raw(tmp_path, text):
    path = tmp_path / "variants.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_a_file_that_is_not_toml_says_so(tmp_path):
    with pytest.raises(VariantDeclarationError, match="읽을 수 없다"):
        load_catalog(_raw(tmp_path, "이것은 = TOML이 아니다 ["))


def test_a_declaration_without_a_default_name_is_refused(tmp_path):
    with pytest.raises(VariantDeclarationError, match="기본 변형 이름"):
        load_catalog(_raw(tmp_path, 'variants = { baseline = { stages = {} } }\n'))


def test_a_blank_default_name_is_refused(tmp_path):
    """빈 문자열을 받아들이면 설정에서 고르지 않은 것과 구별되지 않는다."""
    with pytest.raises(VariantDeclarationError, match="기본 변형 이름"):
        load_catalog(_raw(tmp_path, 'default = "   "\n'))


def test_a_declaration_with_no_variants_is_refused(tmp_path):
    with pytest.raises(VariantDeclarationError, match="변형이 하나도 없다"):
        load_catalog(_raw(tmp_path, 'default = "baseline"\n[variants]\n'))


def test_a_variant_that_is_not_a_table_is_refused(tmp_path):
    with pytest.raises(VariantDeclarationError, match="표 형태가 아니다"):
        load_catalog(_raw(tmp_path, 'default = "baseline"\n[variants]\nbaseline = "google"\n'))


def test_a_variant_without_stages_is_refused(tmp_path):
    text = 'default = "baseline"\n\n[variants.baseline]\ndescription = "단계가 없다"\n'

    with pytest.raises(VariantDeclarationError, match="`stages`가 없다"):
        load_catalog(_raw(tmp_path, text))


def test_every_committed_variant_can_actually_be_assembled(fake_db, monkeypatch):
    """**쓰지 않는 변형의 오타도 지금 잡는다.**

    조립은 고른 변형 하나만 검사한다. 그래서 비교용으로만 적어 둔 변형에 모르는 구현 이름이
    섞여 있으면, 나중에 그 변형을 고른 사람에게서 처음 드러난다 — 평가를 돌리려는 순간에
    실패하는 것이 가장 나쁜 시점이다. 커밋된 선언 전체를 여기서 한 번에 본다.
    """
    from src.api import deps

    monkeypatch.setenv("AI_SEARCH_ENABLED", "true")
    for name in load_catalog().variants:
        monkeypatch.setenv("SEARCH_VARIANT", name)
        get_settings.cache_clear()
        # 조립이 끝까지 가면 그 변형은 쓸 수 있다. 끝까지 가지 못하면 그 이유가 그대로 드러난다.
        deps.get_ai_search_service(fake_db)
