"""질문 묶음 선언을 읽는다 — `pipelines/evaluation_datasets.toml`의 유일한 해석 지점.

역할/범위: **파일을 읽어 값으로 바꾸는 것만** 한다. 실제로 읽는 방식은 `datasets.py`의 등록표가
갖고, 저장소에서 읽는 방식은 조립 지점(배치 스크립트)이 끼운다.

## 왜 `src/shared/config/`가 아닌가

조합 선언(`src/shared/config/variants.py`)은 요청 경로의 조립이 읽어야 해서 바닥에 있다. 이
선언은 **평가 배치만** 읽고, 읽는 방식의 등록표와 타입이 도메인에 있다 — 바닥에 두면 바닥이
도메인을 알게 되고, 그것은 이 저장소가 검사로 막는 방향이다.

## 왜 선언 파일인가

조합 선언과 같은 이유다. 질문 묶음이 늘어나는 것은 **코드를 고치는 일이 아니라 적는 일**이어야
한다 — 외부에서 받은 데이터셋을 쓰려고 평가 코드를 고치게 두면, 그 파일이 어디서 왔고 무엇을
기대하는지가 코드 주석에만 남는다. 선언에 두면 사람과 에이전트가 같은 곳을 읽는다.

## 모르는 이름을 조용히 넘기지 않는다

이름이 틀렸을 때 기본 묶음으로 떨어지면 "다른 데이터셋으로 쟀다고 생각했는데 같은 것을 두 번
쟀다"가 된다. 그 결과는 정상으로 보이면서 틀렸다. 그래서 읽는 시점에 거절한다.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Final

from src.core.services.evaluation.datasets import known_kinds
from src.core.types.evaluation_dataset import DatasetDeclaration
from src.shared.config.settings import CRAWLING_ROOT
from src.shared.errors.base import AppError

DEFAULT_DATASETS_PATH: Final = CRAWLING_ROOT / "pipelines" / "evaluation_datasets.toml"


class DatasetDeclarationError(AppError):
    """선언을 읽을 수 없다. 설정 오류이므로 회차를 거절한다."""

    http_status = 500
    code = "EVALUATION_DATASET_DECLARATION"


@dataclass(frozen=True)
class DatasetCatalog:
    """선언에 적힌 묶음 전부와 기본값."""

    default: str
    datasets: dict[str, DatasetDeclaration]

    def get(self, name: str) -> DatasetDeclaration:
        """이름으로 찾는다. 없으면 **거절한다** — 기본값으로 떨어지지 않는다."""
        wanted = name.strip() or self.default
        if wanted not in self.datasets:
            known = ", ".join(sorted(self.datasets))
            raise DatasetDeclarationError(
                f"질문 묶음 '{wanted}'이 선언에 없다 — 적혀 있는 것: {known}"
            )
        return self.datasets[wanted]


def parse_catalog(text: str, source: str) -> DatasetCatalog:
    """선언 글을 값으로 바꾼다. 파일을 읽지 않으므로 시험이 글만 넘겨 볼 수 있다."""
    try:
        raw = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise DatasetDeclarationError(f"{source}을 읽을 수 없다: {error}") from error

    default = raw.get("default")
    if not isinstance(default, str) or not default.strip():
        raise DatasetDeclarationError(f"{source}에 기본 묶음 이름(`default`)이 없다")

    section = raw.get("datasets")
    if not isinstance(section, dict) or not section:
        raise DatasetDeclarationError(f"{source}에 `[datasets.<이름>]`이 하나도 없다")

    allowed = known_kinds()
    datasets: dict[str, DatasetDeclaration] = {}
    for name, body in section.items():
        if not isinstance(body, dict):
            raise DatasetDeclarationError(f"{source}의 '{name}'이 표가 아니다")
        kind = str(body.get("kind", "")).strip()
        if kind not in allowed:
            raise DatasetDeclarationError(
                f"{source}의 '{name}'이 모르는 읽는 방식을 적었다: '{kind}' — "
                f"쓸 수 있는 것: {', '.join(allowed)}"
            )
        description = str(body.get("description", "")).strip()
        if not description:
            # 설명을 요구하는 이유: 묶음이 늘어나면 "이게 어디서 온 무엇인지"를 아무도 모르게
            # 된다. 그때 그 묶음으로 잰 결과는 해석할 수 없다.
            raise DatasetDeclarationError(f"{source}의 '{name}'에 설명이 없다")
        path = str(body.get("path", "")).strip()
        if kind in ("jsonl",) and not path:
            raise DatasetDeclarationError(f"{source}의 '{name}'은 파일에서 읽는데 `path`가 없다")
        datasets[name] = DatasetDeclaration(
            name=name, kind=kind, description=description, path=path
        )

    if default not in datasets:
        known = ", ".join(sorted(datasets))
        raise DatasetDeclarationError(
            f"{source}의 기본 묶음 '{default}'이 선언에 없다 — 적혀 있는 것: {known}"
        )
    return DatasetCatalog(default=default, datasets=datasets)


@lru_cache(maxsize=4)
def _load_cached(path: Path) -> DatasetCatalog:
    if not path.is_file():
        raise DatasetDeclarationError(f"질문 묶음 선언이 없다: {path}")
    return parse_catalog(path.read_text(encoding="utf-8"), str(path))


def load_catalog(path: Path | None = None) -> DatasetCatalog:
    """선언을 읽는다. 같은 파일은 한 번만 읽는다(프로세스당)."""
    return _load_cached(path or DEFAULT_DATASETS_PATH)
