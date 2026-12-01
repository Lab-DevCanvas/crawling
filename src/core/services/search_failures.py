"""
색인 회차의 **실패 사유를 요약에 싣는** 모양 — 순수 로직.

역할/범위: 실패를 종류별로 묶어 회차 요약에 담을 표로 바꾼다. 실패를 세는 일은
`search_sync.py`가, 그 요약으로 회차를 판정하는 일은 `scripts/orchestration/indexing.py`가
소유한다.

## 왜 필요한가 — 사유가 사라지고 있었다

실패 사유는 작업 상태 표의 `error` 열에만 남고, 나중에 **재시도가 성공하면 지워진다**
(`finish()`가 `error=NULL`로 덮는다). 회차 요약은 개수만 담았다. 그래서 "1건이 실패했다"는
빨간불이 울려도 **무엇이 왜 실패했는지가 어디에도 남지 않았고**, 그 빨간불을 보고 할 수 있는
행동이 없었다. 실제로 그렇게 끝난 회차가 있다(2026-11-26).

## 왜 건마다 남기지 않고 종류별로 묶는가

이 요약은 오케스트레이터의 작업 사이를 건너가 메타데이터 저장소에 들어간다. 건마다 남기면
공급자 장애로 한 회차가 수백 건 실패할 때 요약이 통째로 비대해진다.

묶는 쪽이 진단에도 맞다. 평소 실패는 수백 건 중 한두 건이고, 많아질 때는 **같은 원인**
(공급자 한도·네트워크)이 반복되는 꼴이다. 그러면 종류별 건수가 곧 진단이고, 식별자는
하나를 들여다보기 위한 **표본**으로만 필요하다. 같은 판단이 알림에도 적혀 있다 — 요약은
본문에, 전문은 첨부로.

## 사람이 읽는 글은 여기서 만들지 않는다

그 글은 배선(`scripts/orchestration/indexing.py`)이 만든다. 알림과 로그가 그 글을 쓰고, 그
모듈은 오케스트레이터 환경에서 돌아 이 파일을 불러올 수 없다 — 여기에 같은 서식을 두면 두 벌이
되고 한쪽만 고쳐진다. 이 파일은 **담는 모양**만 소유한다.

## 왜 꼬리를 자르지 않고 상한을 선언하는가

실행 출력에는 "꼬리를 얼마나 남기나"라는 관례가 있지만(`kept_output`), 이 블록은 꼬리를 자를
대상이 아니라 **구조가 이미 유한한 표**다. 꼬리를 자르면 마지막 항목이 반쯤 잘린 글자로
남고, 그 반쪽은 읽는 사람에게 아무 뜻이 없다.

대신 상한을 선언하고 **최악 크기를 수치로 적는다**: 5 x (60 + 30 + 3 x 80) = 1,650자. 건수와
표의 뼈대를 더해도 2KB를 넘지 않는다. 적지 않으면 다음 사람이 종류 수를 올릴 때 저장소에
들어갈 크기가 다시 미지가 된다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Final

#: 요약에 실을 사유의 종류 수. 다섯을 넘으면 원인이 하나가 아니라 **회차 전체가 깨진 것**이고,
#: 그 경우는 "아무것도 색인하지 못했다"는 판정이 이미 빨간불로 잡는다. 넘긴 사실은 적는다.
MAX_KINDS: Final = 5

#: 종류 문자열의 상한. 값은 우리 코드가 만드는 예외 이름에 상태 코드가 붙은 꼴이라 실제로는
#: 30자 안이다. 60은 방어선이고, 넘으면 자른다 — 이 한 칸만은 자르기가 뜻을 잃지 않는다.
MAX_KIND_CHARS: Final = 60

#: 단계 이름의 상한. 값이 우리 코드의 리터럴이다.
MAX_STAGE_CHARS: Final = 30

#: 종류마다 남길 대표 공고 식별자 수와 그 길이. 식별자는 `{소스}:{원본 id}` 꼴이다.
MAX_SAMPLES: Final = 3
MAX_SAMPLE_CHARS: Final = 80

#: 요약의 사유 블록이 들어가는 키. 읽는 쪽과 쓰는 쪽이 같은 글자를 쓰게 한 곳에 둔다.
FAILURE_KEY: Final = "failure_kinds"
TRUNCATED_KEY: Final = "failure_kinds_truncated"


def _clip(value: str, limit: int) -> str:
    text = str(value or "").strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


@dataclass
class FailureLedger:
    """한 회차의 실패를 종류별로 모은다.

    쓰는 쪽은 색인 회차이고 읽는 쪽은 판정이다. 회차 안에서만 살고 저장소에 닿지 않는다 —
    사유를 **요약에 실어** 보내는 것이 목적이고, 따로 담으면 두 벌이 된다.
    """

    #: (종류, 단계) -> 건수와 대표 식별자.
    _counts: dict[tuple[str, str], int] = field(default_factory=dict)
    _samples: dict[tuple[str, str], list[str]] = field(default_factory=dict)

    def record(self, *, kind: str, stage: str, item_id: str) -> None:
        """실패 하나를 센다.

        종류가 상한을 넘어도 **세는 것은 멈추지 않는다** — 멈추면 전체 건수가 종류 수에 따라
        달라지고, 그러면 "몇 건 실패했나"가 상한의 함수가 된다. 요약에 싣는 단계에서만 자른다.
        """
        key = (_clip(kind, MAX_KIND_CHARS), _clip(stage, MAX_STAGE_CHARS))
        self._counts[key] = self._counts.get(key, 0) + 1
        samples = self._samples.setdefault(key, [])
        if len(samples) < MAX_SAMPLES:
            samples.append(_clip(item_id, MAX_SAMPLE_CHARS))

    def payload(self) -> dict[str, Any]:
        """요약에 실을 두 키.

        건수가 많은 종류를 앞에 둔다 — 상한에서 잘리는 쪽이 **약한 신호**여야 한다. 같은
        건수면 이름으로 정렬해 같은 입력에 같은 출력이 나오게 한다(회차 간 비교가 흔들리지
        않게).
        """
        ordered = sorted(self._counts.items(), key=lambda item: (-item[1], item[0][0], item[0][1]))
        kinds = [
            {
                "kind": kind,
                "stage": stage,
                "count": count,
                "samples": list(self._samples.get((kind, stage), ())),
            }
            for (kind, stage), count in ordered[:MAX_KINDS]
        ]
        return {
            FAILURE_KEY: kinds,
            # 잘린 사실을 적는다. 적지 않으면 읽는 사람이 **이게 전부라고 믿는다.**
            TRUNCATED_KEY: max(0, len(ordered) - MAX_KINDS),
        }
