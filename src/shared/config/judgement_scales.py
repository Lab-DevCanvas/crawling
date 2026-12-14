"""
판정 척도 선언을 읽는다 — `pipelines/judgement_scales.toml`의 유일한 해석 지점.

역할/범위: **파일을 읽어 값으로 바꾸는 것만** 한다. 판정을 어디에 담는지, 충돌을 어떻게 다루는지는
`src/core/services/evaluation/judgements.py`가 소유한다. 설계는 docs/evaluation-platform.md 3절.

왜 척도를 선언으로 두는가: 지금은 이분(O/X)이지만 나중에 다섯 단계로 바꿀 수 있어야 한다. 값과
"어디서부터 적합인가"의 경계를 코드가 들고 있으면 척도를 바꾸는 일이 평가 전체를 건드리는 일이
되고, 선언으로 두면 **블록 하나를 켜는 일**이 된다.

왜 TOML인가: 표준 라이브러리로 읽는다(`tomllib`). 의존성을 더하면 로컬에서는 되고 운영 이미지에서
import가 실패하는 상태가 만들어진다. 그리고 각 값이 무슨 뜻인지를 파일 안에 적을 수 있다.

모르는 값을 조용히 넘기지 않는다. 척도 밖의 값이 통과하면 그 항목은 **판정된 것으로도 안 된
것으로도 세어지지 않고**, 지표의 분모에서 조용히 사라진다.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from src.shared.config.settings import CRAWLING_ROOT
from src.shared.errors.base import ConfigurationError

#: 선언 파일의 기본 위치. 테스트는 다른 경로를 넘긴다.
DEFAULT_SCALES_PATH: Final = CRAWLING_ROOT / "pipelines" / "judgement_scales.toml"

#: 지금 실제로 쓰는 척도. 이 이름을 코드가 아는 유일한 자리다 — 다른 곳에서 문자열로 적으면
#: 척도를 바꿀 때 한쪽만 바뀐다.
ACTIVE_SCALE: Final = "binary"


class JudgementScaleError(ConfigurationError):
    """선언을 읽을 수 없거나 모양이 맞지 않다. 무엇을 고쳐야 하는지만 말한다."""

    code = "JUDGEMENT_SCALE_DECLARATION"


@dataclass(frozen=True)
class Scale:
    """척도 하나."""

    name: str
    #: 매길 수 있는 값. 순서는 선언 순서이고, 화면이 그 순서로 보인다.
    values: tuple[str, ...]
    #: 적합으로 세는 값. 지표가 묻는 것은 "이 항목이 적합한가"이고, 다섯 단계가 되면
    #: 어디서부터 적합인지가 따로 정해져야 한다.
    positive: frozenset[str]
    description: str
    #: 꺼진 척도는 읽히지만 쓰이지 않는다. 자리를 미리 적어 두되 정의 없이 켜지는 것을 막는다.
    enabled: bool

    def is_positive(self, value: str) -> bool:
        """이 값이 적합인가. 척도 밖의 값은 거절한다 — 조용히 거짓이 되면 분모에서 사라진다."""
        if value not in self.values:
            raise JudgementScaleError(
                f"척도 '{self.name}'에 없는 값이다: {value!r} — 쓸 수 있는 값: {', '.join(self.values)}"
            )
        return value in self.positive


def _parse(name: str, body: object, source: Path) -> Scale:
    if not isinstance(body, dict):
        raise JudgementScaleError(f"{source}의 척도 '{name}'이 표 형태가 아니다")
    values = body.get("values")
    if (
        not isinstance(values, list)
        or not values
        or not all(isinstance(item, str) and item.strip() for item in values)
    ):
        raise JudgementScaleError(
            f"{source}의 척도 '{name}'의 `values`가 비어 있거나 문자열 목록이 아니다"
        )
    if len(set(values)) != len(values):
        raise JudgementScaleError(f"{source}의 척도 '{name}'의 `values`에 같은 값이 둘 있다")
    positive = body.get("positive")
    if not isinstance(positive, list) or not positive:
        raise JudgementScaleError(
            f"{source}의 척도 '{name}'에 `positive`가 없다 — 무엇을 적합으로 셀지 정해야 한다"
        )
    unknown = sorted(set(positive) - set(values))
    if unknown:
        raise JudgementScaleError(
            f"{source}의 척도 '{name}'의 `positive`에 `values` 밖의 값이 있다: {', '.join(unknown)}"
        )
    if len(positive) == len(values):
        # 전부가 적합이면 그 척도는 아무것도 가르지 않는다. 정상으로 보이면서 지표가 늘 만점이 된다.
        raise JudgementScaleError(
            f"{source}의 척도 '{name}'은 모든 값이 적합이라 아무것도 가르지 않는다"
        )
    description = body.get("description")
    if not isinstance(description, str) or not description.strip():
        raise JudgementScaleError(
            f"{source}의 척도 '{name}'에 `description`이 없다 — 사람이 매기는 값의 뜻이 파일에 있어야 한다"
        )
    enabled = body.get("enabled", True)
    if not isinstance(enabled, bool):
        raise JudgementScaleError(f"{source}의 척도 '{name}'의 `enabled`가 true/false가 아니다")
    return Scale(
        name=name,
        values=tuple(values),
        positive=frozenset(positive),
        description=description.strip(),
        enabled=enabled,
    )


def load_scales(path: Path | None = None) -> dict[str, Scale]:
    """척도 이름 -> 선언. 읽는 시점에 전부 검사한다."""
    source = path or DEFAULT_SCALES_PATH
    try:
        raw = tomllib.loads(source.read_text(encoding="utf-8"))
    except OSError as exc:
        raise JudgementScaleError(f"척도 선언을 읽을 수 없다: {source}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise JudgementScaleError(f"척도 선언의 TOML이 깨졌다({source}): {exc}") from exc

    declared = raw.get("scales")
    if not isinstance(declared, dict) or not declared:
        raise JudgementScaleError(f"{source}에 척도가 하나도 없다")
    scales = {name: _parse(name, body, source) for name, body in declared.items()}
    if ACTIVE_SCALE not in scales:
        raise JudgementScaleError(
            f"{source}에 지금 쓰는 척도 '{ACTIVE_SCALE}'가 없다 — 판정을 받을 수 없다"
        )
    if not scales[ACTIVE_SCALE].enabled:
        raise JudgementScaleError(f"지금 쓰는 척도 '{ACTIVE_SCALE}'가 꺼져 있다")
    return scales


def active_scale(path: Path | None = None) -> Scale:
    """지금 쓰는 척도. 화면과 저장이 이것을 묻는다."""
    return load_scales(path)[ACTIVE_SCALE]
