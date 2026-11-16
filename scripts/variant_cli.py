"""배치 진입점들이 **선언에서** 쓸 변형을 읽는 한 곳.

역할/범위: 명령줄 진입점이 "이번에 쓸 임베딩 모델과 차원"을 얻는 통로다. 판정과 거절은
`src/shared/config/variants.py`가 소유하고, 여기서는 **그 거절을 명령줄에 맞는 종료로 바꾸는 일만**
한다.

## 왜 한 곳인가

이 함수는 배치 진입점 **셋에 바이트까지 같은 모습으로 복사돼 있었다.** 복사본은 조용히 갈라진다 —
한 곳의 거절 조건만 고치면 나머지 둘은 옛 조건으로 남고, 그러면 **어떤 진입점으로 돌렸는지에 따라
결과가 달라진다.** 색인은 그 차이가 곧바로 보이지 않는다(벡터가 생기긴 하므로), 그래서 더 위험하다.

## 왜 환경변수에서 읽지 않는가

배포 환경변수에서 읽으면 "환경이 말하는 모델"과 "요청 경로가 조회할 때 비교하는 모델"이 갈릴 수
있고, 그러면 **배치가 만든 벡터를 요청 경로가 거절한다.** 두 쪽이 같은 선언 파일을 읽는다.
"""

from __future__ import annotations

from src.core.ports.chunking import ChunkerPort
from src.core.services.chunking import build_chunker
from src.shared.config.variants import IndexSettings, VariantDeclarationError, active_variant

#: 선언 파일의 경로를 사람에게 알려줄 때 쓰는 이름.
DECLARATION = "pipelines/variants.toml"


def index_settings_or_exit(requested: str) -> IndexSettings:
    """이 배치가 쓸 임베딩 모델과 차원 — 선언에서 읽는다.

    벡터를 쓰지 않는 변형으로 색인을 돌리려 하면 **거절한다.** 조용히 넘기면 벡터 없는 조합에
    대고 색인을 돌려, 아무것도 만들지 않고 성공으로 끝난다.
    """
    variant = active_variant(requested)
    try:
        return variant.index_settings()
    except VariantDeclarationError as error:
        raise SystemExit(
            f"{error} — 색인을 돌릴 변형이 아니다. {DECLARATION}을 확인할 것"
        ) from error


def chunker_or_exit(requested: str) -> ChunkerPort:
    """이 배치가 쓸 청킹 전략 — 선언에서 읽는다.

    **모르는 이름은 여기서 거절한다.** 선언 파서는 이름이 비었는지만 보므로(구현 목록을 알면
    선언만 검사하려는 도구가 도메인 전체를 끌고 와야 한다), 아는 이름인지 보는 것은 조립의 몫이다.
    조용히 기본 전략으로 떨어지면 **선언이 말하는 것과 실제로 만든 벡터가 갈리고**, 그 세대는
    "무엇으로 만든 것인지 말할 수 없는 색인"이 된다.
    """
    try:
        return build_chunker(index_settings_or_exit(requested).chunker)
    except ValueError as error:
        raise SystemExit(f"{error} — {DECLARATION}을 확인할 것") from error
