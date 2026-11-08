"""
수집 파이프라인의 지표 — 덮개·신선도·손실.

역할/범위: 한 회차의 소스별 관측을 받아 지표 값을 계산한다. 관측을 모아 오는 일은 배치
진입점이 한다. 근거는 docs/evaluation-design.md 4.3절.

## 왜 정답집이 아닌가

수집에는 AI가 없다. "이 항목을 가져온 것이 맞는가"에 사람의 판정이 필요한 자리가 없고, 대신
**가져왔어야 하는 것을 가져왔는가**가 전부다. 그래서 데이터 품질의 확립된 차원(완전성·유효성·
시의성·유일성)에 얹는다.

## 소스를 섞지 않는다

소스 열셋은 성질이 다르다 — 주택정책에 직무가 없고 공모전에 급여가 없다. 그래서 필수 필드는
**소스가 선언**하고, 소스를 가로질러 평균하지 않는다. 평균을 내면 소스 구성이 바뀔 때 숫자가
움직이고, 그 숫자는 원인이 둘 이상이라 한 번 설명되고 나면 아무도 보지 않는다.

지표 하나는 숫자 하나여야 하는데 "소스별·필드별"은 숫자 여럿이다. 그 둘을 동시에 지키는 방법은
평균이 아니라 **가장 나쁜 짝**이다 — 평균은 좋아진 소스가 나빠진 소스를 가리지만, 최소값은
가리지 않는다. 어느 짝이 그 값을 냈는지는 설명에 담는다.

## 0건은 자기 계수를 갖는다

소스가 정상적으로 0건을 돌려주는 것과 선택자가 깨져 0건이 되는 것은 **구별되지 않는다.**
그래서 성공률 안에 녹이지 않고 따로 센다 — 녹이면 "성공률 92%"가 되고, 그 8%가 정상인지
고장인지 숫자가 말하지 못한다.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from src.core.types.evaluation import MetricSpec, MetricValue

#: 설명에 담는 "가장 나쁜 짝"의 개수. 커밋되는 산출물이라 전부 담지 않는다 — 전체 표는
#: 저장소 밖의 원본 출력에 있다.
WORST_SHOWN = 5


@dataclass(frozen=True)
class SourceObservation:
    """소스 하나를 한 회차에서 관측한 것."""

    source: str
    #: 목록 화면에서 본 항목 수.
    listed: int
    #: 상세까지 받아 실제로 저장된 항목 수.
    stored: int
    #: 이 회차에 **필드를 들여다본** 항목 수. 채움률의 분모다.
    #:
    #: `stored`와 가르는 이유: 저장 수는 마지막 회차의 수이고, 필드를 보는 것은 창 안의 모든
    #: 문서다. 둘을 한 숫자로 쓰면 분자와 분모가 다른 집합이 되고, 창 안 120건 중 20건의
    #: 제목이 비었는데 마지막 회차가 80건을 저장했으면 **채움률이 1.0으로 보고된다** — 필수
    #: 필드 결함이 지표에서 사라진다.
    inspected: int = 0
    #: 그 소스가 **필수라고 선언한** 필드. 선언하지 않은 필드는 채워지지 않아도 결함이 아니다.
    required_fields: tuple[str, ...] = ()
    #: 필드 이름 -> 그 필드가 채워진 저장 항목 수.
    filled: Mapping[str, int] = field(default_factory=dict)
    #: 소스 식별자가 겹친 항목 수.
    duplicates: int = 0
    #: 항목별 (게시 시각 -> 수집 시각) 시간 차. 게시 시각을 주지 않는 소스는 빈 수열이다.
    freshness_lag_hours: Sequence[float] = ()

    def __post_init__(self) -> None:
        """있을 수 없는 관측을 **들어오는 자리에서** 거절한다.

        채워진 항목이 저장 항목보다 많거나 중복이 저장 항목보다 많으면 비율이 1을 넘는다. 그런
        값은 "좋다"로 읽히고(채움률 1.8), 임계와 비교되는 순간 아무 뜻도 없다. 거절하면 증거를
        읽는 쪽이 사유를 말하고 멈춘다 — 증거를 모으는 쪽이 세는 법을 틀린 것이라서, 숫자가
        아니라 그쪽을 고쳐야 한다.
        """
        for name, count in self.filled.items():
            if count > self.inspected:
                raise ValueError(
                    f"{self.source}.{name}: 채워진 항목 {count}개가 들여다본 항목"
                    f" {self.inspected}개보다 많다"
                )
        if self.duplicates > self.stored:
            raise ValueError(
                f"{self.source}: 중복 {self.duplicates}개가 저장 항목 {self.stored}개보다 많다"
            )


def _value(spec: MetricSpec, value: float, sample_size: int, **detail: object) -> MetricValue:
    return MetricValue(spec=spec, value=value, sample_size=sample_size, detail=dict(detail))


def source_success_rate(spec: MetricSpec, observations: Sequence[SourceObservation]) -> MetricValue:
    """항목을 하나 이상 저장한 소스의 비율.

    표본은 **소스 수**다 — 항목 수로 하면 큰 소스 하나가 나머지 열둘의 고장을 가린다.
    """
    succeeded = [o.source for o in observations if o.stored > 0]
    failed = sorted(o.source for o in observations if o.stored == 0)
    rate = len(succeeded) / len(observations) if observations else 0.0
    return _value(spec, rate, len(observations), 저장_없는_소스=failed)


def zero_item_sources(spec: MetricSpec, observations: Sequence[SourceObservation]) -> MetricValue:
    """항목 0건으로 끝난 소스의 수. 성공률에 녹이지 않는 이유는 머리말에 있다."""
    zero = sorted(o.source for o in observations if o.listed == 0)
    return _value(spec, float(len(zero)), len(observations), 소스=zero)


def required_field_fill(spec: MetricSpec, observations: Sequence[SourceObservation]) -> MetricValue:
    """선언된 (소스, 필수 필드) 짝 중 **가장 나쁜** 채움률.

    들여다본 항목이 0건인 소스는 짝에서 빠진다 — 분모가 0이면 채움률이 정의되지 않고, 그것을
    0으로 세면 수집 실패가 정제 결함으로 보고된다. 그 소스의 0건은 `zero_item_sources`가 센다.

    표본은 **실제로 들여다본 항목 수**이고 짝의 수가 아니다. 짝으로 세면 소스 하나에 항목 한
    건만 저장돼도 필수 필드가 다섯이면 표본이 5가 되어, 최소 표본을 "필드를 많이 선언했다"는
    사실만으로 채운다 — 관문이 요구하는 것은 들여다본 항목의 수다.
    """
    pairs: dict[str, float] = {}
    for observation in observations:
        if observation.inspected <= 0:
            continue
        for name in observation.required_fields:
            filled = observation.filled.get(name, 0)
            pairs[f"{observation.source}.{name}"] = filled / observation.inspected
    if not pairs:
        return _value(spec, 0.0, 0, 사유="채움률을 정의할 수 있는 짝이 없다")
    worst = sorted(pairs.items(), key=lambda item: item[1])
    looked_at = sum(o.inspected for o in observations if o.inspected > 0 and o.required_fields)
    return _value(
        spec,
        worst[0][1],
        looked_at,
        짝=len(pairs),
        가장_나쁜_짝={name: round(rate, 4) for name, rate in worst[:WORST_SHOWN]},
    )


def detail_loss_rate(spec: MetricSpec, observations: Sequence[SourceObservation]) -> MetricValue:
    """목록에 있었으나 상세를 받지 못해 저장되지 않은 항목의 비율.

    목록 수가 0인 소스는 분모에서 빠진다 — 0건 소스가 유실률을 0으로 끌어내리면, 수집이 아예
    안 되는 상태가 "유실 없음"으로 보고된다.
    """
    counted = [o for o in observations if o.listed > 0]
    listed = sum(o.listed for o in counted)
    if listed == 0:
        return _value(spec, 0.0, 0, 사유="목록 항목이 없다")
    lost = sum(max(o.listed - o.stored, 0) for o in counted)
    by_source = {
        o.source: round(max(o.listed - o.stored, 0) / o.listed, 4)
        for o in counted
        if o.stored < o.listed
    }
    worst = dict(sorted(by_source.items(), key=lambda item: -item[1])[:WORST_SHOWN])
    # 저장이 목록보다 많은 소스는 유실이 음수라 **유실률을 끌어내린다.** 0으로 자르되 그 사실을
    # 설명에 남긴다 — 세는 법이 틀렸다는 신호이고, 가리면 다음 사람이 같은 자리에서 헤맨다.
    over = sorted(o.source for o in counted if o.stored > o.listed)
    return _value(
        spec,
        lost / listed,
        listed,
        소스별_유실률=worst,
        목록보다_저장이_많은_소스=over,
    )


def duplicate_rate(spec: MetricSpec, observations: Sequence[SourceObservation]) -> MetricValue:
    """소스 식별자 기준 중복 비율."""
    stored = sum(o.stored for o in observations)
    if stored == 0:
        return _value(spec, 0.0, 0, 사유="저장 항목이 없다")
    duplicates = sum(o.duplicates for o in observations)
    offenders = sorted(
        ((o.source, o.duplicates) for o in observations if o.duplicates > 0),
        key=lambda item: -item[1],
    )
    return _value(
        spec,
        duplicates / stored,
        stored,
        소스별_중복=dict(offenders[:WORST_SHOWN]),
    )


def freshness_lag_p90(spec: MetricSpec, observations: Sequence[SourceObservation]) -> MetricValue:
    """게시부터 수집까지 걸린 시간의 90분위(시간 단위).

    평균이 아니라 분위를 쓰는 이유: 오래된 공고 하나가 평균을 끌어올리면 "대체로 빠른데 꼬리가
    길다"와 "전반적으로 느리다"가 같은 숫자로 보인다. 느린 쪽 꼬리가 바로 사용자가 겪는 것이다.
    """
    lags = sorted(lag for o in observations for lag in o.freshness_lag_hours)
    if not lags:
        return _value(spec, 0.0, 0, 사유="게시 시각을 주는 소스가 없다")
    # 가장 가까운 순위 방식. 보간하지 않는 이유는 표본이 작을 때 실제로 관측되지 않은 값이
    # 지표로 나가는 것을 막기 위해서다.
    index = min(len(lags) - 1, max(0, math.ceil(0.9 * len(lags)) - 1))
    return _value(spec, lags[index], len(lags), 최대=lags[-1], 중앙=lags[len(lags) // 2])
