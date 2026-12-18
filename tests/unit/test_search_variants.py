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
from pymongo.errors import ConnectionFailure, OperationFailure

from src.shared.config import get_settings
from src.shared.config.variants import (
    DEFAULT_VARIANTS_PATH,
    NONE_IMPLEMENTATION,
    STAGE_NAMES,
    VariantDeclarationError,
    active_variant,
    load_catalog,
    variant_fingerprint,
)

# 모든 단계를 채운 최소 선언 — 테스트가 고치고 싶은 부분만 바꿔 쓴다.
_ALL_STAGES = {
    "query_interpreter": "google",
    "keyword_retriever": "activity",
    "embedding": "google",
    "vector_retriever": "search_index",
    "relevance": "grounded",
    "reranker": "google",
    "generator": "google",
}


#: 벡터를 쓰는 변형이 반드시 가져야 하는 색인 설정.
_INDEX = {"model": "테스트임베딩", "dimension": 768, "chunker": "char-v1"}


def _uses_vector(stages):
    return any(stages.get(stage, "none") != "none" for stage in ("embedding", "vector_retriever"))


def _write(tmp_path, *, default="baseline", variants=None, index=None):
    """선언 파일을 만들어 경로를 돌려준다.

    `index`를 따로 넘기지 않으면 **벡터를 쓰는 변형에만** 색인 설정을 붙인다 — 그것이 선언의
    규칙이고, 보조 함수가 그 규칙을 어기면 규칙을 검사하는 테스트가 전부 깨진다.
    """
    bodies = variants if variants is not None else {"baseline": dict(_ALL_STAGES)}
    lines = [f'default = "{default}"']
    for name, stages in bodies.items():
        lines.append(f'\n[variants."{name}"]')
        lines.append('description = "테스트"')
        lines.append(f'\n[variants."{name}".stages]')
        lines += [f'{stage} = "{impl}"' for stage, impl in stages.items()]
        body = _INDEX if index is None and _uses_vector(stages) else index
        if body is not None:
            lines.append(f'\n[variants."{name}".index]')
            for key, value in body.items():
                rendered = value if isinstance(value, int) else f'"{value}"'
                lines.append(f"{key} = {rendered}")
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

    # 단계가 아닌 Port들. 새 Port를 더하면 이 테스트가 먼저 깨지므로, 더한 사람이 "단계인가
    # 아닌가"를 여기서 한 번 밝히게 된다 — 그 분류를 생략하면 선언이 구조를 말하지 않게 된다.
    #
    #   searchindexwriter  : 검색 경로가 아니라 색인 경로의 Port다.
    #   relevanceselection : 단계가 아니라 `relevance` 단계의 구현이 공급자에게 요구하는
    #                        계약이다(구절 ID 선택). 단계 자체는 `relevance` 하나다.
    not_stages = {"searchindexwriter", "relevanceselection"}
    assert declared == port_stages - not_stages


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
    from src.shared.config.variants import _load_cached

    path = _write(tmp_path, variants={"baseline": stages})
    _load_cached.cache_clear()
    monkeypatch.setattr(deps, "load_catalog", lambda: load_catalog(path))
    for key, value in (settings or {}).items():
        monkeypatch.setenv(key.upper(), value)
    monkeypatch.setenv("AI_SEARCH_ENABLED", "true")
    get_settings.cache_clear()
    return deps


@pytest.fixture(autouse=True)
def _clear_caches():
    """설정과 **선언 읽기**의 기억을 비운다.

    선언은 읽은 결과를 기억한다(요청마다 디스크를 읽지 않기 위함). 테스트가 같은 임시 경로의
    내용을 바꿔 쓰므로, 비우지 않으면 앞 테스트가 읽은 선언이 그대로 쓰인다.
    """
    from src.shared.config.variants import _load_cached

    _load_cached.cache_clear()
    yield
    _load_cached.cache_clear()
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
    """파서는 이름의 생김새만 보므로, 조립이 아는 이름인지는 조립이 봐야 한다.

    설정 오류로 바꿔 올린다 — 평범한 예외는 원인을 말하지 않는 500이 된다.
    """
    from src.shared.errors.ai_search import SearchVariantSetupError

    deps = _variant(monkeypatch, tmp_path, {**_ALL_STAGES, "relevance": "아직-없는-분류기"})

    with pytest.raises(SearchVariantSetupError, match="모르는 구현"):
        deps.get_ai_search_service(fake_db)


@pytest.mark.parametrize("stage", ["query_interpreter", "keyword_retriever", "generator"])
def test_a_required_stage_cannot_be_turned_off(monkeypatch, tmp_path, fake_db, stage):
    """끌 수 없는 단계를 끄면 요청을 받은 뒤에야 터지고, 그 실패는 설정 오류가 아니라 서버 결함처럼
    보인다 — 조립에서 먼저 거절한다."""
    from src.shared.errors.ai_search import SearchVariantSetupError

    deps = _variant(monkeypatch, tmp_path, {**_ALL_STAGES, stage: NONE_IMPLEMENTATION})

    with pytest.raises(SearchVariantSetupError, match="끌 수 없다"):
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
    # 분류 모델을 쓰는 조합은 스위치와 키가 없으면 **조립이 거절한다**(폴백하지 않는다).
    # 그 거절 자체는 `test_a_decision_variant_refuses_to_assemble_without_its_switch`가 본다.
    monkeypatch.setenv("DECISION_ENABLED", "true")
    monkeypatch.setenv("DECISION_API_KEY", "test-key")
    monkeypatch.setenv("DECISION_BASE_URL", "https://example.invalid/v1")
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
        load_catalog(_raw(tmp_path, "variants = { baseline = { stages = {} } }\n"))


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
    # 분류 모델을 쓰는 조합은 스위치와 키가 없으면 조립이 거절한다 — 여기서 보려는 것은
    # "모르는 구현 이름"이므로, 그 거절이 이 시험의 실패로 섞이지 않게 켜 둔다.
    monkeypatch.setenv("DECISION_ENABLED", "true")
    monkeypatch.setenv("DECISION_API_KEY", "test-key")
    monkeypatch.setenv("DECISION_BASE_URL", "https://example.invalid/v1")
    catalog = load_catalog()
    for name in catalog.variants:
        monkeypatch.setenv("SEARCH_VARIANT", name)
        get_settings.cache_clear()
        # 조립이 끝까지 가면 그 변형은 쓸 수 있다. 끝까지 가지 못하면 그 이유가 그대로 드러난다.
        service = deps.get_ai_search_service(fake_db)

        # 끝까지 갔다는 것만으로는 **선언이 쓰지 않는 단계가 빠졌는지** 말하지 못한다.
        # 반대 방향(쓴다고 적힌 단계가 붙었는가)은 여기서 보지 않는다 — 기능 스위치가 끌 수
        # 있고, 그것은 조립이 아니라 환경의 결정이다(스위치는 **끄는 것만** 한다).
        variant = catalog.variants[name]
        for stage in ("reranker", "relevance"):
            if not variant.uses(stage):
                assert getattr(service, stage) is None, (
                    f"{name}: 선언은 {stage}를 쓰지 않는다는데 조립이 붙였다"
                )
        # 운영 경로는 **평가 수집기**를 끼우지 않는다. 그 수집기는 회차 동안 메모리에 쌓여
        # 증거 파일로 나가는 것이라, 요청 경로가 끼우면 프로세스 수명 동안 자란다. 운영의
        # 요청별 기록은 별도 Port(`trace_store`)가 맡는다.
        assert service.stage_recorder is None
        # **어느 조합으로 돌았는지**가 기록에 실려야 기록을 비교에 쓸 수 있다. 조립이 조용히
        # 빠뜨리는 것을 막는다 — 기록은 있는데 무엇이 낸 기록인지 모르는 상태가 가장 나쁘다.
        assert service.trace_metadata["variant"] == name


# ---------------------------------------------------------------------------
# 선언이 **구현을 고르는가** — 이 묶음이 재작업의 핵심이다
#
# 처음에는 조립이 이름을 보지 않고 `none`인지만 봤다. 그래서 이름을 바꾸고 등록해도 같은 구현이
# 돌면서 모든 관문이 통과했다 — 선언이 말하는 것과 도는 것이 갈리고, 평가는 "두 변형 차이 없음"을
# 말한다. 정상으로 보이면서 틀린 결론을 내놓는 상태다.
# ---------------------------------------------------------------------------
def test_the_factory_table_covers_every_declared_stage():
    """표의 키가 선언이 아는 단계와 어긋나면 그 단계는 **아무 검사도 받지 않는다.**

    `STAGE_NAMES`는 Port와 묶여 있어 Port를 더하면 고치게 되지만, 조립 표는 잊어도 아무것도
    잡지 않았다 — 그러면 그 단계의 오타가 영구히 통과한다.
    """
    from src.api import deps

    assert set(deps._STAGE_FACTORIES) == STAGE_NAMES


def test_every_required_stage_is_in_the_factory_table():
    from src.api import deps

    assert deps._REQUIRED_STAGES <= set(deps._STAGE_FACTORIES)


def test_every_switch_covers_a_real_stage():
    """없는 단계를 가리키는 스위치는 아무것도 끄지 않는다."""
    from src.api import deps

    assert set(deps._STAGE_SWITCHES) <= set(deps._STAGE_FACTORIES)


def test_the_declared_name_decides_which_implementation_is_built(monkeypatch, tmp_path, fake_db):
    """**이름이 곧 분기다.** 등록된 두 번째 이름을 적으면 그것이 조립돼야 한다.

    이 테스트가 없으면 "등록은 했는데 조립에 끼우지 않음"이 통과한다 — 실제로 그 상태였다.
    """
    from src.api import deps

    class _Other:
        """두 번째 구현이 있을 때를 흉내낸다."""

    monkeypatch.setitem(deps._STAGE_FACTORIES["relevance"], "other", lambda parts: _Other())

    deps_module = _variant(
        monkeypatch, tmp_path, {**_ALL_STAGES, "relevance": "other"}, settings={}
    )
    service = deps_module.get_ai_search_service(fake_db)

    assert isinstance(service.relevance, _Other)


def test_two_variants_with_different_names_assemble_differently(monkeypatch, tmp_path, fake_db):
    """이름만 다르고 **같은 객체 그래프**로 조립되면 평가가 "차이 없음"을 말한다."""
    from src.api import deps

    class _Other:
        pass

    monkeypatch.setitem(deps._STAGE_FACTORIES["relevance"], "other", lambda parts: _Other())
    path = _write(
        tmp_path,
        variants={
            "a": dict(_ALL_STAGES),
            "b": {**_ALL_STAGES, "relevance": "other"},
        },
        default="a",
    )
    monkeypatch.setattr(deps, "load_catalog", lambda: load_catalog(path))
    monkeypatch.setenv("AI_SEARCH_ENABLED", "true")

    shapes = []
    for name in ("a", "b"):
        monkeypatch.setenv("SEARCH_VARIANT", name)
        get_settings.cache_clear()
        shapes.append(type(deps.get_ai_search_service(fake_db).relevance).__name__)

    assert shapes[0] != shapes[1]


def test_the_committed_variants_are_distinguishable_under_the_same_settings(monkeypatch, fake_db):
    """**커밋된 선언 자체**가 서로 구별되는지 본다.

    두 변형이 같은 설정에서 같은 그래프로 조립되면, 비교의 바닥선으로 만든 변형이 기준선과
    같아진다 — 실제로 스위치 기본값이 꺼짐이라 아무 설정도 하지 않은 상태가 그 상태였다.

    **조립된 그래프만으로는 부족하다.** 벡터를 무엇으로 만들었는가(모델·차원·자르는 방식)도
    그 변형의 정체다 — 자르는 방식만 다른 두 조합은 요청 경로에서 같은 구현을 쓰지만 전혀
    다른 벡터를 조회한다. 그 축을 빼고 보면 "구별되지 않는다"는 거짓 경보가 되고, 반대로 그
    축으로 구별되는 것을 막으면 자르는 방식을 비교할 수 없게 된다.
    """
    from src.api import deps

    monkeypatch.setenv("AI_SEARCH_ENABLED", "true")
    # 선언이 벡터·재정렬을 쓰겠다고 한 변형이 실제로 그것을 받으려면 스위치가 켜져야 한다.
    monkeypatch.setenv("AI_VECTOR_ENABLED", "true")
    monkeypatch.setenv("AI_RERANK_ENABLED", "true")
    # 분류 모델을 쓰는 조합은 스위치와 키가 없으면 **조립이 거절한다**(폴백하지 않는다).
    # 그 거절 자체는 `test_a_decision_variant_refuses_to_assemble_without_its_switch`가 본다.
    monkeypatch.setenv("DECISION_ENABLED", "true")
    monkeypatch.setenv("DECISION_API_KEY", "test-key")
    monkeypatch.setenv("DECISION_BASE_URL", "https://example.invalid/v1")
    monkeypatch.setenv("AI_POSTGRES_DSN", "postgresql://x/y")

    shapes = set()
    for name in load_catalog().variants:
        monkeypatch.setenv("SEARCH_VARIANT", name)
        get_settings.cache_clear()
        service = deps.get_ai_search_service(fake_db)
        variant = load_catalog().variants[name]
        # **단계 전체**가 지문이다. 일부만 보면(처음에는 넷만 봤다) 그 밖의 단계만 다른 두
        # 선언이 "구별되지 않는다"는 거짓 경보를 만들고, 반대로 그 거짓 경보를 피하려고 지문을
        # 느슨하게 하면 진짜 중복을 놓친다.
        #
        # 클래스 이름만으로는 부족한 자리가 하나 있다 — 같은 검색기에 낱말 일치 방식만 다른
        # 구현이다. 그래서 그 상태를 함께 싣는다(이름만 등록하고 기본 구현을 돌려주는 실수가
        # 그러면 걸린다). 그리고 **벡터를 무엇으로 만들었는가**(모델·차원·자르는 방식)도 그
        # 변형의 정체다 — 자르는 방식만 다른 조합은 요청 경로에서 같은 구현을 쓴다.
        shapes.add(
            tuple(
                (type(part).__name__, type(part.relevance).__name__)
                if hasattr(part, "conditions") and hasattr(part, "relevance")
                else type(part).__name__
                if part is not None
                else None
                for part in (
                    service.interpreter,
                    service.embedding,
                    service.vector,
                    service.reranker,
                    service.relevance,
                    service.generator,
                )
            )
            + (type(service.keyword).__name__, getattr(service.keyword, "keyword_match", None))
            + (
                None
                if variant.index is None
                else (variant.index.model, variant.index.dimension, variant.index.chunker),
            )
        )

    assert len(shapes) == len(load_catalog().variants), (
        "커밋된 변형들이 같은 설정에서 서로 다르게 조립되지 않는다 — 비교가 '차이 없음'을 말한다"
    )


def test_a_switch_cannot_turn_a_stage_on(monkeypatch, tmp_path, fake_db):
    """스위치는 **끄는 것만** 한다 — 선언이 끈 단계를 스위치가 켤 수는 없다."""
    deps_module = _variant(
        monkeypatch,
        tmp_path,
        {**_ALL_STAGES, "reranker": NONE_IMPLEMENTATION},
        settings={"ai_rerank_enabled": "true"},
    )

    assert deps_module.get_ai_search_service(fake_db).reranker is None


def test_embedding_and_vector_must_agree(monkeypatch, tmp_path, fake_db):
    """한쪽만 적힌 선언은 조용히 한쪽이 꺼진 채로 조립돼, 서로 다른 선언이 같은 조합이 된다."""
    deps_module = _variant(
        monkeypatch, tmp_path, {**_ALL_STAGES, "vector_retriever": NONE_IMPLEMENTATION}
    )

    with pytest.raises(Exception, match="짝이 맞지 않는다"):
        deps_module.get_ai_search_service(fake_db)


def test_a_declaration_problem_becomes_a_setup_error_not_a_server_fault(
    monkeypatch, tmp_path, fake_db
):
    """평범한 예외로 두면 모든 검색 요청이 **원인을 말하지 않는 500**이 된다 — 설정 오류가
    서버 결함처럼 보이고, 고치는 사람이 무엇을 고쳐야 하는지 알 수 없다."""
    from src.shared.errors.ai_search import SearchVariantSetupError

    deps_module = _variant(monkeypatch, tmp_path, {**_ALL_STAGES, "relevance": "없는구현"})

    with pytest.raises(SearchVariantSetupError) as caught:
        deps_module.get_ai_search_service(fake_db)

    assert caught.value.http_status == 503
    assert "없는구현" in str(caught.value)


def test_the_declaration_is_read_once_not_per_request(tmp_path, monkeypatch):
    """조립은 요청 의존성이다 — 캐시가 없으면 **요청마다** 디스크를 읽고 파싱한다.

    비용도 문제지만 더 나쁜 것은 실패 모드다: 운영 중 그 파일을 저장하는 순간(부분 쓰기, 파일
    교체 중) 그때의 모든 요청이 실패한다.
    """
    import tomllib

    from src.shared.config.variants import _load_cached

    path = _write(tmp_path)
    _load_cached.cache_clear()

    parses = 0
    original = tomllib.loads

    def counting(text):
        nonlocal parses
        parses += 1
        return original(text)

    monkeypatch.setattr(tomllib, "loads", counting)
    for _ in range(5):
        load_catalog(path)

    assert parses == 1


def test_the_committed_relevance_implementation_is_the_grounded_judge(
    monkeypatch, tmp_path, fake_db
):
    """선언이 적은 `grounded`는 **원문 구절을 고르는 판정기**로 조립돼야 한다.

    이 단계는 한때 공급자를 그대로 썼고, 인용을 공급자가 생성하면서 원문에 없는 문장이 근거로
    올라갔다. 지금은 공급자가 구절 ID만 고르고 인용은 서버가 복원한다 — 그 감싸는 층이 조립에서
    빠지면 **검색은 계속 동작하면서** 근거만 다시 합성물이 된다. 겉으로 드러나지 않는 종류라
    조립 결과를 직접 고정한다.
    """
    from src.core.services.search_relevance import GroundedRelevanceJudge

    deps_module = _variant(monkeypatch, tmp_path, dict(_ALL_STAGES), settings={})
    service = deps_module.get_ai_search_service(fake_db)

    assert isinstance(service.relevance, GroundedRelevanceJudge)
    # 감싼 대상이 질문 해석과 같은 공급자여야 한다 — 다른 공급자를 감싸면 선언이 말하는
    # 조합과 실제로 도는 조합이 갈린다.
    assert service.relevance.selector is service.interpreter


# ---------------------------------------------------------------------------
# 임베딩 모델은 선언이 소유한다
# ---------------------------------------------------------------------------
def test_the_committed_declaration_names_the_embedding_model():
    """모델 이름이 선언에 없으면, 맞춰야 하는 값이 다시 배포 환경으로 흩어진다."""
    for name, variant in load_catalog().variants.items():
        if variant.uses("vector_retriever"):
            assert variant.index is not None, f"변형 '{name}'이 벡터를 쓰는데 색인 설정이 없다"
            assert variant.index.model.strip()
            assert variant.index.dimension > 0


def test_a_variant_that_uses_vectors_without_an_index_section_is_refused(tmp_path):
    """무엇으로 임베딩하는지가 선언에 없으면, 저장된 벡터와 질의 벡터가 갈릴 수 있다."""
    path = _write(tmp_path, variants={"baseline": dict(_ALL_STAGES)}, index={})

    with pytest.raises(VariantDeclarationError, match="`index.model`이 비어 있다"):
        load_catalog(path)


def test_a_variant_without_vectors_may_not_declare_an_index(tmp_path):
    """아무 영향도 주지 않는 값이 "이 모델을 쓴다"고 읽히면, 두 변형의 차이를 잘못 읽는다."""
    stages = {**_ALL_STAGES, "embedding": "none", "vector_retriever": "none"}
    path = _write(tmp_path, variants={"baseline": stages}, index=_INDEX)

    with pytest.raises(VariantDeclarationError, match="아무 영향도 주지 않는다"):
        load_catalog(path)


def test_a_variant_using_vectors_must_declare_an_index(tmp_path):
    path = _write(tmp_path, variants={"baseline": dict(_ALL_STAGES)}, index=None)
    # `index=None`은 "규칙대로 붙인다"는 뜻이라 여기서는 직접 지운 파일을 만든다.
    text = path.read_text(encoding="utf-8")
    cut = text.index('[variants."baseline".index]')
    path.write_text(text[:cut], encoding="utf-8")

    with pytest.raises(VariantDeclarationError, match="`index`가 없다"):
        load_catalog(path)


@pytest.mark.parametrize("bad", [0, -1, 9999])
def test_a_dimension_outside_the_providers_range_is_refused(tmp_path, bad):
    path = _write(
        tmp_path, variants={"baseline": dict(_ALL_STAGES)}, index={**_INDEX, "dimension": bad}
    )

    with pytest.raises(VariantDeclarationError, match="범위를 벗어났다"):
        load_catalog(path)


def test_a_dimension_that_is_not_a_number_is_refused(tmp_path):
    path = _write(
        tmp_path, variants={"baseline": dict(_ALL_STAGES)}, index={**_INDEX, "dimension": "칠백"}
    )

    with pytest.raises(VariantDeclarationError, match="정수가 아니다"):
        load_catalog(path)


def test_asking_a_keyword_only_variant_for_its_index_is_refused(tmp_path):
    stages = {**_ALL_STAGES, "embedding": "none", "vector_retriever": "none"}
    variant = load_catalog(_write(tmp_path, variants={"baseline": stages})).get("baseline")

    with pytest.raises(VariantDeclarationError, match="벡터를 쓰지 않아"):
        variant.index_settings()


def test_the_active_variant_falls_back_to_the_declared_default(tmp_path):
    """배치와 요청 경로가 **같은 방식으로** 변형을 고르지 않으면, 배치가 만든 벡터를 요청
    경로가 거절한다."""
    path = _write(tmp_path, default="b", variants={"a": dict(_ALL_STAGES), "b": dict(_ALL_STAGES)})

    assert active_variant("  ", path).name == "b"
    assert active_variant("a", path).name == "a"


def test_settings_no_longer_owns_the_embedding_model():
    """두 곳이 소유하면 어느 쪽이 쓰였는지 모르게 된다 — 실제로 그 상태였다."""
    from src.shared.config import Settings

    assert "embedding_model" not in Settings.model_fields
    assert "embedding_dimension" not in Settings.model_fields


def test_the_assembly_embeds_and_queries_with_the_declared_model(monkeypatch, tmp_path, fake_db):
    """**선언의 모델이 실제로 조립에 쓰이는가.**

    저장소는 세대마다 `(모델, 차원)`을 적어 두고 어긋나면 검색을 거절한다. 조립이 선언을 보지
    않고 다른 값을 쓰면 그 검사는 **엉뚱한 이름을 비교한다** — 지금 모델을 조립에 박아도 다른
    모든 관문이 통과했고, 그래서 이 단언을 둔다.

    질의 벡터를 만드는 쪽과 저장된 벡터를 비교하는 쪽이 **같은 값**을 들어야 한다. 둘이 갈리면
    검색이 통째로 거절된다.
    """
    deps_module = _variant(
        monkeypatch,
        tmp_path,
        dict(_ALL_STAGES),
        settings={"ai_vector_enabled": "true"},
    )
    service = deps_module.get_ai_search_service(fake_db)

    assert service.embedding.embedding_model == _INDEX["model"]
    assert service.embedding.dimension == _INDEX["dimension"]
    assert service.vector.model == _INDEX["model"]
    assert service.vector.dimension == _INDEX["dimension"]


def test_a_keyword_only_assembly_carries_no_embedding_model(monkeypatch, tmp_path, fake_db):
    """그럴듯한 기본값을 넘기면, 임베딩 경로가 생겼을 때 **틀린 모델로 조용히 임베딩한다.**"""
    stages = {**_ALL_STAGES, "embedding": "none", "vector_retriever": "none"}
    deps_module = _variant(monkeypatch, tmp_path, stages, settings={})
    service = deps_module.get_ai_search_service(fake_db)

    assert service.embedding is None
    assert service.interpreter.embedding_model == ""
    assert service.interpreter.dimension == 0


def test_the_evaluation_and_the_request_path_assemble_through_the_same_place(
    monkeypatch, tmp_path, fake_db
):
    """평가가 따로 조립하면 **"평가에서 이긴 조합"과 "운영에서 도는 조합"이 다른 코드로
    만들어진다.** 그러면 비교 결과가 운영에 대해 아무것도 말하지 않는다.

    이름을 인자로 받는 이유: 평가는 한 회차에서 조합 둘을 조립해야 한다. 설정에서만 읽으면
    그 둘을 동시에 만들 수 없다.
    """
    from src.api import deps

    class _Other:
        pass

    monkeypatch.setitem(deps._STAGE_FACTORIES["relevance"], "other", lambda parts: _Other())
    path = _write(
        tmp_path,
        variants={"a": dict(_ALL_STAGES), "b": {**_ALL_STAGES, "relevance": "other"}},
        default="a",
    )
    monkeypatch.setattr(deps, "load_catalog", lambda: load_catalog(path))
    monkeypatch.setenv("AI_SEARCH_ENABLED", "true")
    get_settings.cache_clear()

    # 한 회차에서 **둘을 동시에** 조립한다 — 환경변수를 바꿔 가며 다시 읽는 방식으로는 못 한다.
    first = deps.build_ai_search_service(fake_db, "a")
    second = deps.build_ai_search_service(fake_db, "b")

    assert type(first.relevance) is not type(second.relevance)


def test_the_request_path_delegates_to_the_named_assembly(monkeypatch, tmp_path, fake_db):
    """두 자리가 각자 조립하면 한쪽만 고쳐진다."""
    from src.api import deps

    called = []
    monkeypatch.setattr(
        deps,
        "build_ai_search_service",
        lambda db, name, *, analytics, decision_cache: (
            called.append((name, decision_cache)) or "조립됨"
        ),
    )
    monkeypatch.setenv("SEARCH_VARIANT", "keyword-only")
    get_settings.cache_clear()

    deps.get_ai_search_service(fake_db, None)

    assert called == [("keyword-only", deps._search_decisions)]


@pytest.mark.parametrize(
    "error", [OperationFailure("createIndex denied", 8000), ConnectionFailure("offline")]
)
def test_query_log_initialization_failure_does_not_block_search_assembly(
    monkeypatch, tmp_path, fake_db, caplog, error
):
    """운영 읽기 전용 계정의 인덱스 오류를 재현하고 권한 복구 뒤 기록도 재개한다."""
    stages = {**_ALL_STAGES, "embedding": "none", "vector_retriever": "none"}
    deps_module = _variant(monkeypatch, tmp_path, stages, settings={})
    collection = fake_db["search_queries"]

    def denied(*args, **kwargs):
        raise error

    with monkeypatch.context() as patch:
        patch.setattr(collection, "create_index", denied)
        service = deps_module.get_ai_search_service(fake_db)

    assert service.query_log is None
    assert service.interpreter is not None
    assert "검색 질문 기록 초기화 실패" in caplog.text
    assert str(error) not in caplog.text

    recovered = deps_module.get_ai_search_service(fake_db)
    recovered.query_log.record(message="개발 공모전", result_count=1, status="ok")
    assert collection.count_documents({"message": "개발 공모전"}) == 1


def test_an_unknown_chunking_strategy_is_refused_at_assembly(tmp_path, fake_db, monkeypatch):
    """**요청 경로는 청킹을 만들지 않고 이름만 흘려보낸다.**

    그래서 오타가 조립을 통과해, 세대 대조 불일치(= 벡터 검색이 조용히 꺼진 채 키워드로만 도는
    상태)로만 드러났다. 배치는 등록표를 지나므로 늦게 거절하지만, 그때는 이미 운영이 그 조합으로
    돌고 있다. 이름이 곧 분기여야 한다 — 조립이 거절한다.
    """
    from src.api import deps

    path = _write(
        tmp_path,
        variants={"baseline": dict(_ALL_STAGES)},
        index={**_INDEX, "chunker": "char-v9-오타"},
    )
    monkeypatch.setattr(deps, "load_catalog", lambda *args: load_catalog(path))
    monkeypatch.setenv("AI_SEARCH_ENABLED", "true")
    get_settings.cache_clear()

    from src.shared.errors.ai_search import SearchVariantSetupError

    with pytest.raises(SearchVariantSetupError, match="청킹 전략"):
        deps.get_ai_search_service(fake_db)

    get_settings.cache_clear()


# ---------------------------------------------------------------------------
# 지문은 **선언이 아니라 지금 도는 것**을 가리킨다
#
# 처음 지을 때는 선언만 해시했다. 그런데 기능 스위치가 선언이 적어 둔 단계를 끌 수 있어서,
# 운영에서 `AI_RERANK_ENABLED=false`로 재정렬이 빠진 채 도는 기계도 "baseline이 온전히 돈다"는
# 지문을 내놨다 — 평가가 그 차이를 모른 채 두 기계의 결과를 비교하게 된다.
# ---------------------------------------------------------------------------
def test_a_switched_off_stage_changes_the_fingerprint():
    variant = load_catalog().get("baseline")

    assert variant_fingerprint(variant) != variant_fingerprint(variant, ["reranker"])


def test_switching_off_a_stage_the_variant_never_had_changes_nothing():
    """선언에 없는 단계를 끄는 것은 **아무 차이도 만들지 않는다** — 끌 것이 없다."""
    variant = load_catalog().get("keyword-only")

    assert variant_fingerprint(variant) == variant_fingerprint(variant, ["reranker"])


def test_the_hash_is_long_enough_to_tell_variants_apart():
    """짧게 줄이면 서로 다른 조합이 같은 지문을 갖는다 — 관문이 조용히 눈먼다."""
    catalog = load_catalog()
    hashes = {variant_fingerprint(variant).split(":")[1] for variant in catalog.variants.values()}

    assert all(len(value) >= 12 for value in hashes)
