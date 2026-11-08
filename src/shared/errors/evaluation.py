"""판정 화면이 받은 요청을 거절하는 예외 — 중앙 핸들러가 4xx로 바꾼다."""

from src.shared.errors.base import NotFoundError, UnprocessableEntityError


class JudgementQuestionNotFoundError(NotFoundError):
    """정답집에도 후보 파일에도 없는 질문 id."""

    code = "JUDGEMENT_QUESTION_NOT_FOUND"

    def __init__(self, question_id: str):
        super().__init__(f"질문 '{question_id}'을(를) 찾을 수 없습니다.")


class JudgementRejectedError(UnprocessableEntityError):
    """척도 밖의 값, 빈 사유·판정자, 질문에 속하지 않는 항목처럼 담을 수 없는 판정.

    메시지는 무엇을 고쳐야 하는지만 말한다. 거절을 저장소의 `ValueError`에 맡기지 않는 이유:
    그 예외는 `AppError`가 아니어서 중앙 핸들러를 타지 못하고 서버 결함(500)으로 보인다.
    """

    code = "JUDGEMENT_REJECTED"
