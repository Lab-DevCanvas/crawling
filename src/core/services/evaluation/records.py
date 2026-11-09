"""
회차 결과와 기준선의 **모양**. 파일로 쓰는 일은 하지 않는다.

역할/범위: 잰 값과 판정을 커밋될 문서로 바꾸고, 그 문서에서 다음 회차의 기준선을 뽑는다.
읽고 쓰는 일은 배치 진입점이 하고, 그래서 이 모듈은 디스크 없이 검증된다. 자리와 형식의 근거는
docs/evaluation-design.md 6.2절과 7절.

## 왜 키를 정렬하고 들여쓰는가

커밋되는 산출물이라 **차이가 읽혀야** 한다. 한 줄에 한 값이 오고 키 순서가 고정되면 회차 간
차이가 "어느 숫자가 움직였나"로 읽힌다. 한 줄로 쓰면 숫자 하나가 바뀌어도 줄 전체가 바뀐 것으로
보이고, 키 순서가 흔들리면 아무것도 안 바뀐 회차에도 차이가 생긴다.

## 왜 측정한 커밋을 박는가

기준선은 "이 코드에서 이 숫자가 나왔다"는 주장이다. 어느 코드인지 적지 않으면, 수집이 고장난
동안 뜬 기준선이 **정상으로 얼어붙은 것**을 나중에 알아낼 방법이 없다.

## 채점기의 판을 문서에 박는다

점수를 내는 규칙(정규화·분류)이 바뀌면 그 전후의 숫자는 **같은 선에 놓을 수 없다.** 규칙을
바꿀 때 판을 올리기로 했는데, 그 판이 문서에 없으면 관문은 규칙이 바뀐 사실을 모르고 전과
후를 그대로 견준다 — 그러면 채점 규칙을 고친 것이 "지표가 나빠졌다"로 보고된다. 그래서 판을
쓰는 파이프라인의 회차와 기준선은 그 값을 함께 들고 다닌다.

## 항목별 원본 출력을 담지 않는다

`detail`에 들어오는 것은 지표판이 읽을 만큼의 요약뿐이다. 질문별·항목별 전체 결과를 담으면
회차마다 수백 킬로바이트가 커밋되고, 들여쓴 문서는 통째로 다시 쓰이므로 이력이 거의 전부를
다시 저장한다. 전체 출력은 저장소 밖에 둔다.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.core.services.evaluation.gate import Verdict
from src.core.types.evaluation import MetricValue

#: 문서 모양의 판. 열을 더하거나 뜻을 바꾸면 올린다 — 판이 다른 문서끼리 기준선을 옮기는 일을
#: 막기 위해, 승격 스크립트가 이 값을 확인한다.
DOCUMENT_VERSION = 3


def run_document(
    *,
    pipeline: str,
    measured: Mapping[str, MetricValue],
    verdict: Verdict,
    measured_at: str,
    commit: str,
    budget_enabled: bool,
    scorer_version: int | None = None,
    golden_set: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """한 회차를 커밋될 문서로 바꾼다.

    `measured_at`과 `commit`을 호출부가 넘기는 이유: 시각과 이력은 환경에서 읽어야 하고, 그것을
    여기서 읽으면 이 함수가 같은 입력에 같은 출력을 내지 않게 된다 — 그러면 시험이 시각을
    고정하려고 시계를 흉내내야 한다.

    `golden_set`은 **어느 정답집으로 쟀는가**를 적는다. 정답집은 이제 저장소 파일이 아니라
    데이터베이스에 살고 사람이 매일 바꾼다 — 그 상태를 적지 않으면 월요일의 정답집으로 만든
    기준선과 금요일의 정답집으로 만든 회차가 비교되고, **그 차이가 코드 탓으로 읽힌다.**
    증거 파일에는 신선도 관문이 있는데 정답집에는 없었다. 숫자는 정상으로 보이면서 비교 자체가
    무의미해지는 자리라, 적어 두는 것이 가장 싼 방어다.
    """
    document: dict[str, Any] = {
        "document_version": DOCUMENT_VERSION,
        "pipeline": pipeline,
        "measured_at": measured_at,
        "commit": commit,
        "budget_enabled": budget_enabled,
        "status": str(verdict.status),
        "failures": list(verdict.failures),
        "warnings": list(verdict.warnings),
        "breached": sorted(verdict.breached),
        "metrics": {
            name: {
                "value": value.value,
                "sample_size": value.sample_size,
                "detail": value.detail,
            }
            for name, value in sorted(measured.items())
        },
    }
    # 판을 쓰지 않는 파이프라인에는 열을 만들지 않는다 — 비워 두면 "판이 없다"와 "판이 0이다"가
    # 같은 모양이 된다.
    if scorer_version is not None:
        document["scorer_version"] = scorer_version
    # 정답집을 쓰지 않는 파이프라인(수집·색인)에는 열을 만들지 않는다 — 빈 칸은 "안 썼다"와
    # "비어 있었다"를 같은 모양으로 만든다.
    if golden_set is not None:
        document["golden_set"] = dict(golden_set)
    return document


def baseline_document(run: Mapping[str, Any]) -> dict[str, Any]:
    """회차 문서에서 기준선 문서를 뽑는다.

    기준선에 값과 표본 수만 남기는 이유: 설명은 그 회차의 사정이고, 다음 회차의 판정에 쓰이는
    것은 값뿐이다. 설명을 함께 들고 가면 기준선 차이에 판정과 무관한 변화가 섞여, "사람이
    기준선을 옮겼다"는 차이를 읽기 어려워진다.
    """
    baseline: dict[str, Any] = {
        "document_version": DOCUMENT_VERSION,
        "pipeline": run["pipeline"],
        "measured_at": run["measured_at"],
        "commit": run["commit"],
        "metrics": {
            name: {"value": entry["value"], "sample_size": entry["sample_size"]}
            for name, entry in sorted(run.get("metrics", {}).items())
        },
    }
    if "scorer_version" in run:
        baseline["scorer_version"] = run["scorer_version"]
    return baseline


def baseline_values(baseline: Mapping[str, Any]) -> dict[str, float]:
    """기준선 문서에서 관문이 쓰는 값만 꺼낸다."""
    return {name: float(entry["value"]) for name, entry in baseline.get("metrics", {}).items()}


def incomparable_scorer(baseline: Mapping[str, Any], *, scorer_version: int | None) -> str | None:
    """기준선이 **다른 채점 규칙에서 나온 숫자**이면 그 사유.

    견주게 두면 규칙을 고친 것이 "지표가 나빠졌다"로 보고되고, 반대로 규칙을 느슨하게 고친
    것은 "좋아졌다"로 보고된다. 둘 다 코드를 엉뚱한 방향으로 민다.
    """
    if scorer_version is None or not baseline:
        return None
    recorded = baseline.get("scorer_version")
    if recorded == scorer_version:
        return None
    return (
        f"기준선은 채점기판 {recorded}에서 나온 숫자다 — 지금 판은 {scorer_version}이라 같은"
        " 선에 놓을 수 없다. 기준선을 다시 뜰 것"
    )


def previous_breaches(run: Mapping[str, Any] | None) -> frozenset[str]:
    """지난 회차가 차단 경계를 넘긴 지표.

    회차 문서가 없으면 빈 집합이다 — 첫 회차에 '지난 회차도 넘었다'를 꾸며 내면, 처음 재는
    순간 실패하는 관문이 된다.
    """
    if not run:
        return frozenset()
    return frozenset(run.get("breached", ()))
