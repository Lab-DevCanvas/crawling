"""
기계가 만든 **공고별 라벨**의 모양.

역할/범위: 질문 하나에 대한 공고 하나의 목적 적합·자격 판정과 그 근거를 담는다. 어디에 담는지는
`src/core/ports/evaluation_labels.py`가, 지표가 이것으로 무엇을 재는지는
`src/core/services/evaluation/rag_service.py`가 소유한다.

## 왜 사유를 담는가

사람이 표에서 이 행을 보고 고치는 것이 이 체계의 확인 수단이다. 판정만 있고 사유가 없으면
사람이 **무엇을 확인해야 하는지 알 수 없고**, 그러면 고치는 일이 판정을 다시 처음부터 매기는
일이 된다 — 그것을 피하려고 생성 파이프라인을 둔 것이다.

## 왜 인용을 담는가

사유는 모델이 쓴 글이고, 글은 그럴듯하게 틀릴 수 있다. 원문 구절이 함께 있으면 사람이 그
구절만 보고도 판정이 맞는지 가릴 수 있고, **코드가 그 구절이 원문에 실제로 있는지** 먼저
걸러낸다. 걸러내지 않으면 없는 근거를 든 라벨이 표에 남아 사람의 시간을 쓴다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

#: 이 공고가 질문의 **목적**에 맞는가. 주거 지원을 찾는 질문에 취업 교육 공고가 오면 불일치다.
PurposeMatch = Literal["match", "mismatch", "unknown"]

#: 이 사용자가 **자격**을 충족하는가. `unknown`은 잘못이 아니다 — 프로필이나 원문에 그 조건을
#: 판정할 재료가 없다는 뜻이고, 그것을 충족이나 불충족으로 바꾸면 추정이 사실이 된다.
EligibilityVerdict = Literal["met", "unmet", "unknown"]


@dataclass(frozen=True)
class ItemLabelRecord:
    """질문 하나 × 공고 하나의 라벨."""

    question_id: str
    #: `"{source}:{native_id}"` — 정답집·판정·후보가 항목을 가리키는 꼴과 같다. 원장의 문서
    #: 식별자를 쓰지 않는 이유: 공고가 닫히면 그 문서는 사라질 수 있고, 그러면 라벨이 가리킬
    #: 대상이 없어진다.
    item_id: str
    purpose_match: PurposeMatch = "unknown"
    eligibility: EligibilityVerdict = "unknown"
    #: 왜 그 판정인가 — 사람이 표에서 읽는다.
    reason: str = ""
    #: 판정을 뒷받침하는 원문 구절. 코드가 원문에 있는지 먼저 걸러낸다.
    quotes: tuple[str, ...] = field(default_factory=tuple)
    #: 원문에서 그 조건을 확인할 수 없었던 항목(예: "상세 자격은 첨부 PDF 참조").
    #:
    #: **프로필 정보 부족과 가른다.** 둘을 섞으면 "무엇을 더 수집해야 하는가"와 "사용자에게
    #: 무엇을 더 물어야 하는가"를 구별할 수 없다 — 티켓이 그 구별을 요구한다.
    missing_in_source: tuple[str, ...] = field(default_factory=tuple)
    missing_in_profile: tuple[str, ...] = field(default_factory=tuple)
    #: 무엇이 만들었는가. 사람이 고친 라벨을 다음 생성 회차가 덮지 않게 하는 표식이다.
    origin: Literal["machine", "human"] = "machine"
    #: 사람이 이 행을 직접 보고 확인했는가. 이름이 있으면 확인된 것이다.
    verified_by: str | None = None
    verified_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    def is_human_owned(self) -> bool:
        """사람이 손댄 라벨인가 — 담는 쪽이 이것을 보고 건너뛴다."""
        return self.origin == "human" or bool(self.verified_by)
