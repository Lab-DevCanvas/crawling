"""
GoldenSetRepository — 평가가 읽는 정답집을 **질문과 판정에서 만든다.**

역할/범위: 품질로 올라간 질문을 모으고, 그 질문의 판정을 접어 표(적합·부적합·정해지지 않음)로
바꾼다. 접는 규칙은 `src/core/services/evaluation/judgements.py`가, 척도의 값은 선언이 소유한다.

## 입력은 판정뿐이다

후보 컬렉션은 **정답집의 입력이 아니다.** 기계가 뽑은 후보가 그대로 정답이 되면 평가가 자기
출력을 자기 정답으로 채점한다 — 파일이던 동안에는 후보가 별도 폴더에 있다는 사실이 그 방벽이었고
(검사기가 그 폴더의 판정을 막았다), 이제는 **이 저장소가 후보를 읽지 않는다**는 사실이 그 방벽이다.

## 판은 "지금"이다

회차가 읽는 순간의 판정으로 접는다. 골든셋이 바뀌지 않는다는 전제는 장치가 아니라 가정이고
(docs/evaluation-workbench-plan.md 3·9절), 회차 문서가 판정 컷오프 시각을 적어 그 가정이 깨졌을
때 되짚을 수 있게 한다.
"""

from pymongo.database import Database

from src.core.services.evaluation.judgements import fold
from src.core.types.golden import GoldenQuestion
from src.infra.repositories.golden_authoring_repository import QuestionRepository
from src.infra.repositories.judgement_repository import JudgementRepository
from src.shared.config.judgement_scales import active_scale


class GoldenSetRepository:
    def __init__(self, db: Database):
        self._questions = QuestionRepository(db)
        self._judgements = JudgementRepository(db)

    def rag_questions(self) -> tuple[GoldenQuestion, ...]:
        """품질로 올라간 질문과 접힌 판정. 초안과 폐기는 빠진다."""
        scale = active_scale()
        folded = {
            entry.question_id: entry for entry in fold(self._judgements.list_all(), scale=scale)
        }
        questions = []
        for question in self._questions.list_by_status("approved"):
            entry = folded.get(question.question_id)
            questions.append(
                GoldenQuestion(
                    id=question.question_id,
                    text=question.text,
                    expects_empty=question.expects_empty,
                    gating=question.gating,
                    relevant=entry.relevant if entry else frozenset(),
                    irrelevant=entry.irrelevant if entry else frozenset(),
                    # 갈린 항목은 "정해지지 않음"에 들어간다 — 적합도 부적합도 아니다.
                    unjudged=entry.conflicted if entry else frozenset(),
                    # 티켓 지표의 분모. **정답집이 소유한다** — 회차가 자기 분모를 들고 오면
                    # 적게 요구하는 회차가 높은 점수를 받는다.
                    required_evidence=question.required_evidence,
                    required_facts=question.required_facts,
                    answerability=question.answerability,
                    profile_id=question.profile_id,
                )
            )
        return tuple(questions)
