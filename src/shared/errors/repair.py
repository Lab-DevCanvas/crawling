"""자동 수정 고리의 예외 — 고리가 스스로 멈춰야 하는 상태들."""

from src.shared.errors.base import AppError


class RepairLedgerIncomplete(AppError):
    """회차 기록이 모자라거나 울타리를 넘어, 그 회차를 성공으로 받아들일 수 없다.

    이것을 예외로 올리는 이유: 기록이 모자란 것은 **아무것도 실패시키지 않는다.** 고리는 그대로
    돌고 시험은 통과하고 배포도 된다. 빠진 것은 나중에 "그때 왜 그렇게 고쳤지"를 물을 때 드러나고,
    그때는 되짚을 방법이 없다. 그래서 그 자리에서 멈춘다.
    """

    code = "REPAIR_LEDGER_INCOMPLETE"
