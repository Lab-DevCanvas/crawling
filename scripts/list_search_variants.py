"""선언에 적힌 검색 조합을 사람이 읽을 수 있게 보여 준다.

실행:
    python scripts/list_search_variants.py            # 이름·설명·기본값
    python scripts/list_search_variants.py --stages    # 단계별 구현까지
    python scripts/list_search_variants.py --name baseline

실제 로직 위치: 선언을 읽는 일은 `src/shared/config/variants.py`가, 지문은 같은 모듈의
`variant_fingerprint()`가 한다. 이 파일은 그것을 **출력하는 일만** 한다.

## 왜 진입점이 필요한가

`python -c`로 같은 일을 할 수 있지만, 그 한 줄은 두 가지로 깨진다 — 조합 설명이 한국어라
윈도우 콘솔에서 출력이 죽고(이 저장소가 `force_utf8_output()`을 요구하는 이유), 셸마다 따옴표
규칙이 달라 문서에 적어 둔 한 줄이 그대로 돌지 않는다. 처음 조합을 보는 사람이 **첫 명령에서**
막히면 그 뒤를 읽지 않는다.

## 왜 지문을 함께 보여 주는가

이름만으로는 "지금 저 기계에서 도는 것"과 같은지 말할 수 없다. 배포 로그의 `DEPLOY_VARIANT`와
여기서 나온 지문을 견주면 그 기계가 선언과 같은 것을 돌리는지 알 수 있다.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.console import force_utf8_output  # noqa: E402
from src.shared.config.variants import (  # noqa: E402
    STAGE_NAMES,
    VariantDeclarationError,
    load_catalog,
    variant_fingerprint,
)

force_utf8_output()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="선언된 검색 조합을 보여 준다")
    parser.add_argument("--stages", action="store_true", help="단계별 구현까지 보여 준다")
    parser.add_argument("--name", default="", help="그 조합 하나만 보여 준다")
    args = parser.parse_args(argv)

    try:
        catalog = load_catalog()
    except VariantDeclarationError as error:
        # 선언이 깨졌으면 그것부터 말한다 — 목록을 비워 돌려주면 "조합이 없다"로 읽힌다.
        print(f"선언을 읽을 수 없습니다: {error}", file=sys.stderr)
        return 1

    names = [args.name] if args.name else sorted(catalog.variants)
    if args.name and args.name not in catalog.variants:
        print(f"'{args.name}'은 선언에 없습니다. 있는 것: {', '.join(sorted(catalog.variants))}")
        return 1

    print(f"운영 기본값: {catalog.default}")
    for name in names:
        variant = catalog.variants[name]
        mark = " (기본값)" if name == catalog.default else ""
        print(f"\n{name}{mark}  [{variant_fingerprint(variant)}]")
        # 목록에서는 **첫 줄만** 보여 준다. 설명이 조합마다 여러 줄이라 전부 펼치면 목록이
        # 화면을 넘겨 "무엇이 있나"를 한눈에 볼 수 없다 — 전체는 `--name`으로 본다.
        summary = variant.description.strip().splitlines()
        print(f"  {summary[0] if summary else '(설명 없음)'}")
        if args.name:
            for line in summary[1:]:
                print(f"  {line}")
        if variant.index is not None:
            index = variant.index
            print(f"  색인: {index.model} {index.dimension}차원, 자르는 방식 {index.chunker}")
        if args.stages:
            for stage in sorted(STAGE_NAMES):
                print(f"    {stage:20s} {variant.implementation(stage)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
