"""동기 정제 배치에서 Google 구조화 생성 어댑터를 재사용한다. 분류 정책은 도메인이 맡는다."""

from asyncio import Runner

from src.infra.ai_google import GoogleAI
from src.shared.errors.ai_search import AIProviderError
from src.shared.errors.refinement import RefinementAIError


class GoogleSchemaGuidedText:
    def __init__(self, provider: GoogleAI, runner: Runner):
        self.provider = provider
        self.runner = runner

    def complete(
        self,
        *,
        task_name: str,
        task_instructions: str,
        system: str,
        user: str,
        output_schema: dict,
        max_output_tokens: int,
    ) -> dict:
        try:
            return self.runner.run(
                self.provider.structured_object(system, user, output_schema, max_output_tokens)
            )
        except AIProviderError as exc:
            raise RefinementAIError(
                "구조화 분류 응답을 받지 못했습니다.", details={"status": exc.status_code}
            ) from exc
