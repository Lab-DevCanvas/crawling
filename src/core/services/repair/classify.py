"""
터진 오류가 **이 저장소의 코드를 고쳐서 나을 종류인지** 가린다 — 규칙 쪽 판정.

역할/범위: `code`·`http_status`·`details`만 보고 판정한다. 모형의 판정과 합치는 일은
`agreed()`가, 실제로 고치는 일은 고리가 맡는다.

## 규칙을 새로 발명하지 않는다

기계가 읽는 오류 분류가 이미 있다 — `AppError` 계층이고, 모든 도메인 예외가 스스로 `http_status`와
`code`와 구조화된 `details`를 들고 있다. 그래서 자유 텍스트 로그를 긁지 않는다: 문구가 바뀌어도
`code`는 그대로이므로 **불필요하고 중복적인 검지가 생기지 않는다.**

## 4xx를 수정 대상에서 빼는 것이 이 규칙의 핵심이다

400·401·403·404·409·422는 **서버가 제대로 거절한 것**이다. 부르는 쪽이 잘못된 값을 보냈고 코드는
약속대로 동작했다. 그것을 "고치라"고 고리에 넘기면 고리가 통과시킬 수 있는 가장 싼 길은 **그 검사를
약화시키는 것**이다 — 그러면 오류는 사라지고 울타리도 사라진다. 조사한 사례가 경고한 바로 그 길이다.

그래서 4xx는 고칠 수 있음/없음이 아니라 **고칠 것이 아님**으로 가른다. 실제 결함이 거절 뒤에 숨어
있다면 그것은 사람이 판단할 일이다.

## 429·502·503·504도 코드 대상이 아니다

한도 초과와 외부 의존성 중단은 코드를 고쳐서 낫지 않는다. 그걸 고리에 넘기면 재시도 횟수를 늘리거나
한도 검사를 지우는 쪽으로 간다 — 둘 다 고장을 숨긴다.

예외는 **설정이 잘못돼 503이 된 경우**다(`CONFIGURATION_INVALID`). 그것은 저장소 안에 고칠 것이
있다.

## 모르는 오류는 시도한다

`code`가 없는 예외(제삼자 라이브러리, 예상 못 한 터짐)는 코드 대상으로 본다. 기반 우선순위가
(1) 사람 개입 최소화, (2) 예산 절약이므로, 애매하면 범위와 비용을 묶은 채로 시도한다. 분류 오답의
두 방향 중 거짓 "못 고침"이 덜 위험하다는 뜻이 아니라 — 그쪽은 고리가 놀고 사람이 처리하므로
덜 위험하고, 거짓 "고칠 수 있음"은 울타리가 받아낸다.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Verdict(Enum):
    """그 오류를 어떻게 다루는가."""

    #: 이 저장소의 코드를 고쳐서 나을 종류다. 고리가 시도해도 된다.
    CODE = "code"
    #: 기계·한도·외부 사이트 쪽이다. 코드를 고쳐서 낫지 않으므로 기록하고 알린다.
    ENVIRONMENT = "environment"
    #: 서버가 제대로 거절한 것이다. **고칠 것이 아니다** — 고치려 들면 검사를 약화시키게 된다.
    REFUSAL = "refusal"


@dataclass(frozen=True)
class Signal:
    """깨운 오류 하나. 로그 글이 아니라 기계가 읽는 값들이다."""

    #: `AppError.code`. 계층 밖에서 터진 예외면 비어 있다.
    code: str = ""
    #: `AppError.http_status`. 모르면 `None`.
    http_status: int | None = None
    #: 예외가 들고 있던 구조화된 맥락.
    details: dict[str, object] | None = None
    #: 예외 클래스 이름. `code`가 없을 때 사람이 읽을 단서로만 쓴다 — 판정에 쓰지 않는다
    #: (이름은 문구처럼 바뀌고, 바뀌면 검지가 조용히 어긋난다).
    exception: str = ""


#: 서버가 제대로 거절한 상태코드. 고치려 들면 검사를 약화시키게 되는 자리다.
_REFUSAL_STATUSES = frozenset({400, 401, 403, 404, 409, 422})

#: 코드를 고쳐서 낫지 않는 상태코드.
#:
#: 502·504가 함께 있는 이유: 429·503을 뺀 근거가 그 둘에 똑같이 적용된다. 게이트웨이 오류와
#: 상위 시간 초과를 "고치라"고 넘기면 고리는 재시도를 늘리거나 시간 제한을 늘리는 쪽으로 가고,
#: 둘 다 고장을 숨긴다.
_ENVIRONMENT_STATUSES = frozenset({429, 502, 503, 504})

#: 상태코드가 환경 쪽이어도 **저장소 안에 고칠 것이 있는** 코드들.
_CODE_DESPITE_STATUS = frozenset({"CONFIGURATION_INVALID"})

#: 수집 실패 중 **영구**인 것은 코드 대상이다 — 사이트 구조가 바뀌어 파싱이 깨진 경우가 여기다.
#: 일시적인 것은 다음 회차에 나으므로 고칠 것이 없다.
_COLLECTION_ITEM_DETAIL = "COLLECTION_ITEM_DETAIL"
_PERMANENT = "permanent"


def classify(signal: Signal) -> Verdict:
    """규칙 쪽 판정."""
    if signal.code in _CODE_DESPITE_STATUS:
        return Verdict.CODE
    if signal.code == _COLLECTION_ITEM_DETAIL:
        kind = (signal.details or {}).get("kind")
        return Verdict.CODE if kind == _PERMANENT else Verdict.ENVIRONMENT
    if signal.http_status in _REFUSAL_STATUSES:
        return Verdict.REFUSAL
    if signal.http_status in _ENVIRONMENT_STATUSES:
        return Verdict.ENVIRONMENT
    # 500, 그리고 상태코드를 모르는 경우(계층 밖에서 터진 예외). 둘 다 시도한다.
    return Verdict.CODE


def agreed(rule: Verdict, model: Verdict) -> tuple[bool, str]:
    """수정 단계로 가도 되는가, 그리고 그 사유.

    둘 다 `CODE`일 때만 간다. 한쪽이라도 아니면 가지 않는다 — 거짓 "고칠 수 있음"은 예산을 태우고
    엉뚱한 수정을 배포까지 보낸다.

    **불일치한 사실 자체가 기록에 남아야 한다**(`ledger.RepairRun.verdicts_disagree`). 어느 쪽이
    맞았는지는 나중에 알게 되고, 그때 이 기록이 없으면 비교할 것이 없다.

    `REFUSAL`에는 특별한 자리를 둔다. 규칙이 거절로 본 것을 모형이 코드 결함이라 해도 가지 않는다 —
    그 자리에서 고리가 통과시킬 수 있는 가장 싼 길이 검사를 약화시키는 것이기 때문이다. 모형의
    동의가 그 울타리를 열어서는 안 된다.
    """
    if Verdict.REFUSAL in (rule, model):
        return False, (
            "거절로 분류됐다 — 서버가 제대로 거절한 것을 고치려 들면 그 검사를 약화시키게 된다. "
            "거절 뒤에 실제 결함이 있다면 그 판단은 사람이 한다."
        )
    if rule is Verdict.CODE and model is Verdict.CODE:
        return True, "규칙과 모형이 모두 코드 대상으로 봤다"
    return False, (
        f"둘이 동의하지 않았다(규칙={rule.value}, 모형={model.value}) — 거짓 \"고칠 수 있음\"은 "
        f"예산을 태우고 엉뚱한 수정을 배포까지 보낸다"
    )
