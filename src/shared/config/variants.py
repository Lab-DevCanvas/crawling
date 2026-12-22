"""
검색 변형 선언을 읽는다 — `pipelines/variants.toml`의 유일한 해석 지점.

역할/범위: **파일을 읽어 값으로 바꾸는 것만** 한다. 어떤 구현을 실제로 만들지는 조립
(`src/api/deps.py`)이 정하고, 그 구현을 쓸지 말지는 설정의 기능 스위치가 거부할 수 있다.
여기서 구현을 import하지 않는 이유는 그것이 레이어 규칙이기도 하지만, 그래야 이 파서를
공급자 없이 테스트할 수 있기 때문이다.

## 왜 TOML인가

표준 라이브러리로 읽을 수 있다(`tomllib`, 3.11+). 운영 이미지는 `requirements.txt`만 설치하므로
선언을 읽기 위해 의존성을 더하면 **로컬에서는 되고 운영에서 import가 실패하는** 상태가 만들어진다.
이 저장소는 그 부류의 실패를 이미 겪었다. 주석을 쓸 수 있는 것도 이유다 — 사람이 손으로 고치는
파일이라 "이 변형이 무엇인지"가 파일 안에 있어야 한다.

## 모르는 이름을 조용히 넘기지 않는다

단계 이름이나 구현 이름이 틀렸을 때 기본값으로 떨어지면, 평가가 **같은 조합을 두 번 돌리고
"차이 없음"을 말한다.** 정상으로 보이면서 틀린 결론을 내놓는 상태라서, 읽는 시점에 거절한다.
"""

from __future__ import annotations

import hashlib
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Final

from src.shared.config.settings import CRAWLING_ROOT
from src.shared.errors.base import ConfigurationError

#: 선언 파일의 기본 위치. 테스트는 다른 경로를 넘긴다.
DEFAULT_VARIANTS_PATH: Final = CRAWLING_ROOT / "pipelines" / "variants.toml"

#: 선언에 적을 수 있는 단계 이름 — `src/core/ports/ai_search.py`의 Port와 하나씩 대응한다.
#:
#: 이 목록을 손으로 적어 두는 이유: Port 모듈을 import해서 자동으로 만들면 이 파서가 도메인
#: 계층을 알게 되고(레이어 규칙 위반), 선언 파일만 검사하려는 도구도 그 import를 끌고 가야 한다.
#: 대신 목록이 Port와 어긋나는 것은 테스트가 막는다.
STAGE_NAMES: Final = frozenset(
    {
        "query_interpreter",
        "keyword_retriever",
        "embedding",
        "vector_retriever",
        "relevance",
        "reranker",
        "generator",
    }
)

#: 관측하는 단계의 **순서**. 증거에 실리는 단계 이름은 이 목록 안에 있어야 한다.
#:
#: `STAGE_NAMES`와 다른 목록인 이유: 그쪽은 **공급자를 끼우는 자리**이고(Port 하나당 하나),
#: 이쪽은 **후보를 떨구는 자리**다. 둘은 겹치지만 같지 않다 — 후보를 가장 많이 떨구는 곳은
#: 조건 검사와 자르기이고 거기에는 공급자가 없다. 반대로 질의 해석과 생성은 공급자가 있지만
#: 후보를 떨구지 않는다. 떨구지 않는 단계를 관측에 넣으면 "들어온 것 = 나간 것"인 줄이 늘어나
#: 범인을 지목하는 일이 흐려진다.
#:
#: 조합에 따라 빠지는 단계가 있다(관련성·재정렬은 공급자가 없으면 돌지 않는다). 그래서 검증은
#: "전부 있는가"가 아니라 **"이 순서의 부분열인가"**다 — 그러면 이름이 틀린 것과 순서가 뒤집힌
#: 것은 잡히고, 꺼 둔 단계는 통과한다.
OBSERVED_STAGE_ORDER: Final = (
    # 키워드·의미 검색의 합집합. 들어온 것이 없는 **출발점**이라 들어온 것과 나간 것이 같다
    # (여기서 애초에 찾지 못한 정답은 재현율이 말한다. 단계 지표는 "찾았는데 잃은 것"을 맡는다).
    # 이전 결과를 다시 쓰는 질문에서는 요청한 식별자가 들어오고, 원장에 남아 있는 것이 나간다.
    "retrieval",
    "freshness",  # 원장을 다시 읽어, 세대가 바뀐 후보를 뺀다
    "filter",  # 조건·자격 검사
    "duplicates",  # 같은 공고를 묶어 대표만 남긴다
    "relevance",  # 질문과의 관련성 판단
    "reranker",  # 재정렬 — 상한으로 자른다
    "limit",  # 요청한 개수로 자른다
    "recheck",  # 내보내기 직전 원장 재확인
)

#: 관측 단계 중 **공급자가 있는** 것. `STAGE_NAMES`와 같은 이름을 써야 하고, 그것은 시험이
#: 막는다 — 한쪽에서 이름을 바꾸면 증거의 단계 이름과 선언의 단계 이름이 조용히 갈린다.
PROVIDER_OBSERVED_STAGES: Final = frozenset({"relevance", "reranker"})

#: "이 단계를 쓰지 않는다"를 뜻하는 구현 이름. 빠뜨린 것과 일부러 끈 것을 가르기 위해 쓴다.
NONE_IMPLEMENTATION: Final = "none"

#: 임베딩 차원의 상한 — 공급자가 받는 최대값.
MAX_DIMENSION: Final = 3072

#: 지금 도는 청킹 전략의 이름 — **한 글자가 세 곳을 함께 정한다.**
#:
#:   1. 청크 ID의 접두사(`{공고}:char-v1:{해시}`). 임베딩 캐시의 키다.
#:   2. 세대 행에 적히는 전략(`rag_generations.chunk_strategy`).
#:   3. 선언이 전략을 고를 때 쓰는 이름.
#:
#: 세 곳이 갈리면 조용히 망가진다 — 캐시가 전부 미스가 되어 전량을 다시 임베딩하거나(돈),
#: 전략이 다른 벡터가 한 세대에 섞인다(비교가 오염된다). 그래서 이름을 여기 한 번만 적는다.
#: 값을 바꾸는 것은 **새 세대로 다시 색인한다**는 뜻이고, 그 사실은
#: `tests/unit/test_chunking_contract.py`의 골든이 마주하게 만든다.
CHUNK_STRATEGY_CHAR: Final = "char-v1"

#: 필드·단락 경계로 자르는 전략의 이름. 위와 같은 규율이 적용된다 — 이름을 바꾸면
#: 그 전략으로 만든 벡터를 아무도 찾지 못한다.
CHUNK_STRATEGY_FIELDS: Final = "fields-v1"

#: 조각마다 **그 공고가 무엇인지**를 앞에 붙이는 전략의 이름.
CHUNK_STRATEGY_CONTEXT: Final = "context-v1"

#: 구조화 조건과 본문을 독립적으로 자르는 전략.
CHUNK_STRATEGY_SPLIT: Final = "split-v1"


class VariantDeclarationError(ConfigurationError):
    """선언을 읽을 수 없거나 말이 되지 않는다.

    `AppError`를 쓰지 않는 이유: 이것은 요청 처리 중의 실패가 아니라 **기동·조립 시점의
    설정 오류**다. HTTP 상태로 번역할 대상이 아니고, 무엇을 고쳐야 하는지만 말하면 된다.
    """

    code = "VARIANT_DECLARATION"


@dataclass(frozen=True)
class IndexSettings:
    """벡터를 만들 때 쓰는 모델과 차원.

    ## 왜 선언이 이것을 소유하는가

    저장된 벡터와 **질의 벡터를 만든 모델이 같아야** 검색이 성립한다. 저장소는 세대마다
    `(모델, 차원)`을 적어 두고 어긋나면 검색을 거절하는데, 그 검사가 비교하던 값은 **배포
    환경변수**였다 — 즉 "환경이 말하는 모델"과 "실제로 질의 벡터를 만든 구현의 모델"이 다를 수
    있었고, 검사는 그 차이를 보지 못했다.

    임베딩 구현이 하나뿐일 때는 둘이 같았다. 구현을 둘로 늘리는 것이 이 작업의 목적이므로,
    **무엇으로 임베딩하는가를 조합과 함께 적는다.** 그러면 구현을 바꾸면서 모델을 그대로 두는
    모순이 선언을 읽는 시점에 드러난다.

    세대 이름은 여기 두지 않는다 — 그것은 배포마다 다른 **라벨**이다(표본 원장과 운영 원장이
    서로 다른 세대를 쓴다). 맞아야 하는 것은 모델이고, 세대는 그 모델로 만든 벡터가 어디
    모여 있는지를 가리킨다.
    """

    model: str
    dimension: int
    #: 근거를 **무엇으로 잘라** 임베딩했는가. 모델·차원과 같은 급으로 두는 이유: 셋 중 하나만
    #: 달라도 저장된 벡터와 질의 벡터가 같은 공간에 있지 않다. 그래서 세대 행도 셋을 함께 적고,
    #: 어긋나면 검색을 거절한다. 어떤 이름을 쓸 수 있는지는 **조립**이 안다 — 이 파서가 구현
    #: 목록을 알면 선언만 검사하려는 도구가 도메인 전체를 끌고 와야 한다(단계 이름과 같은 이유).
    chunker: str


@dataclass(frozen=True)
class SearchVariant:
    """변형 하나 — 단계마다 어떤 구현 이름이 적혀 있는가."""

    name: str
    description: str
    stages: dict[str, str]
    #: 벡터를 쓰는 변형만 갖는다. 쓰지 않는 변형에 적혀 있으면 거절한다 — 적힌 값이 아무
    #: 영향도 주지 않으면서 "이 모델을 쓴다"고 읽히기 때문이다.
    index: IndexSettings | None = None

    def index_settings(self) -> IndexSettings:
        """벡터 설정. 쓰지 않는 변형에서 물으면 거절한다."""
        if self.index is None:
            raise VariantDeclarationError(f"변형 '{self.name}'은 벡터를 쓰지 않아 색인 설정이 없다")
        return self.index

    def implementation(self, stage: str) -> str:
        """그 단계에 적힌 구현 이름. 선언에 없는 단계를 물으면 거절한다."""
        if stage not in self.stages:
            raise VariantDeclarationError(
                f"변형 '{self.name}'에 단계 '{stage}'가 적혀 있지 않다 — "
                f"pipelines/variants.toml에 모든 단계를 적을 것"
            )
        return self.stages[stage]

    def uses(self, stage: str) -> bool:
        """그 단계를 쓰는가. `none`이 적혀 있으면 쓰지 않는다."""
        return self.implementation(stage) != NONE_IMPLEMENTATION


@dataclass(frozen=True)
class VariantCatalog:
    """선언 파일 하나의 내용 전부."""

    default: str
    variants: dict[str, SearchVariant]

    def get(self, name: str) -> SearchVariant:
        """이름으로 변형을 찾는다. 없으면 **거절한다** — 기본값으로 떨어지지 않는다.

        떨어지게 두면 "개발 환경에서 다른 조합을 띄웠다고 생각했는데 운영과 같은 것이
        돌고 있었다"가 되고, 그 상태는 어떤 오류도 내지 않는다.
        """
        if name not in self.variants:
            known = ", ".join(sorted(self.variants)) or "(없음)"
            raise VariantDeclarationError(f"변형 '{name}'이 선언에 없다 — 적혀 있는 것: {known}")
        return self.variants[name]


@lru_cache(maxsize=8)
def _load_cached(source: Path) -> VariantCatalog:
    """읽은 결과를 기억한다.

    캐시가 없으면 **요청마다** 디스크를 읽고 파싱한다. 조립이 요청 의존성이기 때문이다. 비용도
    문제지만 더 나쁜 것은 실패 모드다 — 운영 중 그 파일을 저장하는 순간(부분 쓰기, 파일 교체
    중) 그때의 모든 요청이 실패한다.

    대가: 파일을 고쳐도 다시 띄우기 전까지 반영되지 않는다. 그쪽이 낫다 — 평가 도중에 파일이
    바뀌면 비교 중에 조합이 갈린다.
    """
    return _parse_source(source)


def load_catalog(path: Path | None = None) -> VariantCatalog:
    """선언 파일을 읽는다(결과는 기억된다).

    읽는 시점에 전부 검사한다 — 변형을 꺼내 쓰는 시점에 검사하면, 쓰지 않는 변형의 오타가
    남아 있다가 나중에 그 변형을 고른 사람에게서 처음 드러난다.
    """
    return _load_cached(path or DEFAULT_VARIANTS_PATH)


def _parse_source(source: Path) -> VariantCatalog:
    """파일 하나를 읽어 값으로 바꾼다."""
    try:
        raw = tomllib.loads(source.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise VariantDeclarationError(f"선언 파일이 없다: {source}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise VariantDeclarationError(f"선언 파일을 읽을 수 없다({source}): {exc}") from exc

    return _parse(raw, source)


def _parse(raw: dict[str, object], source: Path) -> VariantCatalog:
    default = raw.get("default")
    if not isinstance(default, str) or not default.strip():
        raise VariantDeclarationError(f"{source}에 기본 변형 이름(`default`)이 없다")

    declared = raw.get("variants")
    if not isinstance(declared, dict) or not declared:
        raise VariantDeclarationError(f"{source}에 변형이 하나도 없다")

    variants = {name: _parse_variant(name, body, source) for name, body in declared.items()}

    if default not in variants:
        known = ", ".join(sorted(variants))
        raise VariantDeclarationError(
            f"{source}의 기본 변형 '{default}'이 선언에 없다 — 적혀 있는 것: {known}"
        )
    return VariantCatalog(default=default, variants=variants)


def _parse_variant(name: str, body: object, source: Path) -> SearchVariant:
    if not isinstance(body, dict):
        raise VariantDeclarationError(f"{source}의 변형 '{name}'이 표 형태가 아니다")

    stages = body.get("stages")
    if not isinstance(stages, dict):
        raise VariantDeclarationError(f"{source}의 변형 '{name}'에 `stages`가 없다")

    unknown = sorted(set(stages) - STAGE_NAMES)
    if unknown:
        raise VariantDeclarationError(
            f"{source}의 변형 '{name}'에 모르는 단계가 있다: {', '.join(unknown)} — "
            f"쓸 수 있는 단계: {', '.join(sorted(STAGE_NAMES))}"
        )

    missing = sorted(STAGE_NAMES - set(stages))
    if missing:
        # 빠뜨린 단계를 기본값으로 채우지 않는다 — 그러면 선언이 조합 전체를 말하지 않게 되고,
        # 읽는 사람이 파일만 보고 무엇이 도는지 알 수 없다.
        raise VariantDeclarationError(
            f"{source}의 변형 '{name}'에 적히지 않은 단계가 있다: {', '.join(missing)} — "
            f"쓰지 않는 단계는 '{NONE_IMPLEMENTATION}'으로 적을 것"
        )

    for stage, implementation in stages.items():
        if not isinstance(implementation, str) or not implementation.strip():
            raise VariantDeclarationError(
                f"{source}의 변형 '{name}' 단계 '{stage}'에 구현 이름이 비어 있다"
            )

    description = body.get("description")
    return SearchVariant(
        name=name,
        description=description.strip() if isinstance(description, str) else "",
        stages=dict(stages),
        index=_parse_index(name, body.get("index"), stages, source),
    )


def _uses_vector(stages: dict[str, object]) -> bool:
    return any(
        stages.get(stage) != NONE_IMPLEMENTATION for stage in ("embedding", "vector_retriever")
    )


def _parse_index(
    name: str, body: object, stages: dict[str, object], source: Path
) -> IndexSettings | None:
    """`[variants.<이름>.index]`를 읽는다.

    벡터를 쓰면 **반드시** 있어야 한다 — 없으면 무엇으로 임베딩하는지가 선언에 없고, 그러면
    맞춰야 하는 값이 다시 배포 환경으로 흩어진다.

    벡터를 쓰지 않으면 **없어야** 한다. 적혀 있으면 아무 영향도 주지 않으면서 "이 모델을 쓴다"고
    읽히고, 비교하는 사람이 두 변형의 차이를 잘못 읽는다.
    """
    uses_vector = _uses_vector(stages)
    if body is None:
        if uses_vector:
            raise VariantDeclarationError(
                f"{source}의 변형 '{name}'이 벡터를 쓰는데 `index`가 없다 — "
                f"`model`과 `dimension`을 적을 것"
            )
        return None
    if not uses_vector:
        raise VariantDeclarationError(
            f"{source}의 변형 '{name}'은 벡터를 쓰지 않는데 `index`가 적혀 있다 — "
            f"적힌 값이 아무 영향도 주지 않는다"
        )
    if not isinstance(body, dict):
        raise VariantDeclarationError(f"{source}의 변형 '{name}'의 `index`가 표 형태가 아니다")

    model = body.get("model")
    if not isinstance(model, str) or not model.strip():
        raise VariantDeclarationError(f"{source}의 변형 '{name}'의 `index.model`이 비어 있다")

    dimension = body.get("dimension")
    if not isinstance(dimension, int) or isinstance(dimension, bool):
        raise VariantDeclarationError(
            f"{source}의 변형 '{name}'의 `index.dimension`이 정수가 아니다"
        )
    if not 1 <= dimension <= MAX_DIMENSION:
        raise VariantDeclarationError(
            f"{source}의 변형 '{name}'의 `index.dimension`이 범위를 벗어났다"
            f"(1~{MAX_DIMENSION}): {dimension}"
        )
    chunker = body.get("chunker")
    if not isinstance(chunker, str) or not chunker.strip():
        raise VariantDeclarationError(
            f"{source}의 변형 '{name}'의 `index.chunker`가 비어 있다 — "
            f"무엇으로 자른 벡터인지가 선언에 없으면, 전략이 다른 벡터가 한 세대에 섞인다"
        )

    return IndexSettings(model=model.strip(), dimension=dimension, chunker=chunker.strip())


def variant_fingerprint(variant: SearchVariant, vetoed: Iterable[str] = ()) -> str:
    """조합의 **지문** — 이름과 내용을 한 줄로 요약한 값.

    왜 필요한가: "배포가 끝났다"와 "배포된 것이 선언과 같다"는 다른 말이다. 리비전이 같아도
    선언 파일이 서버에서 달라지면 다른 조합이 돌고, 그 차이는 검색을 해 보기 전까지 보이지
    않는다. 지문을 기동 로그와 배포 검증이 **대조**하면 그 차이가 그 자리에서 드러난다.

    왜 이름만으로는 안 되는가: 같은 이름의 조합이 단계 하나만 달라진 채 배포될 수 있다 —
    그러면 이름은 같고 도는 것은 다르다. 그래서 단계와 색인 설정을 함께 해시한다.

    왜 해시인가: 값 자체를 내보내면 어떤 공급자를 쓰는지가 노출된다. 지문은 **같은지 다른지**를
    말할 뿐이고, 무엇이 다른지는 선언 파일을 가진 사람만 알 수 있다.

    `vetoed`가 있는 이유: **선언이 아니라 지금 도는 것**을 가리켜야 한다. 기능 스위치는 선언이
    적어 둔 단계를 끌 수 있어서(`AI_RERANK_ENABLED=false`), 선언만 해시하면 재정렬이 빠진 채
    도는 기계도 "baseline이 온전히 돈다"고 말한다 — 평가가 그 차이를 모른 채 두 기계의 결과를
    비교하게 된다. 꺼진 단계를 지문에 넣으면 그 둘이 다른 값이 된다.
    """
    index = variant.index
    # `none`으로 적은 단계는 애초에 돌지 않으므로 끈다고 달라질 것이 없다 — 그것까지 넣으면
    # 같은 것이 도는 두 기계가 다른 지문을 갖는다.
    dropped = sorted(stage for stage in set(vetoed) if variant.uses(stage))
    body = "|".join(
        [
            variant.name,
            *(f"{stage}={variant.stages[stage]}" for stage in sorted(variant.stages)),
            "" if index is None else f"index={index.model}:{index.dimension}:{index.chunker}",
            *(f"off={stage}" for stage in dropped),
        ]
    )
    return f"{variant.name}:{hashlib.sha256(body.encode()).hexdigest()[:12]}"


def active_variant(requested: str, path: Path | None = None) -> SearchVariant:
    """지금 쓸 변형 — 설정에 이름이 있으면 그것, 없으면 선언의 기본값.

    조립 지점이 넷이라(요청 경로와 배치 진입점들) 이 선택을 한 곳에 둔다. 각자 고르게 두면
    **배치가 만든 벡터와 요청 경로가 조회하는 벡터가 다른 모델에서 나올 수 있다.**
    """
    catalog = load_catalog(path)
    return catalog.get(requested.strip() or catalog.default)
