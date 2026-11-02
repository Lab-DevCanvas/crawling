"""
2단계 정제 배치 CLI — `run_refinement_batch()`(src/core/services/refinement/refinement_runner.py)를
호출해 콘솔에 결과를 출력하는 얇은 래퍼다(`scripts/run_collectors.py`와 동일한 원칙).
저장소 구현체(`ActivityRepository`·`MongoRawDocumentReader`)를 조립해 넘기는 것도 이 파일의
몫이다 — 배치 경로의 조립 지점이다(API 경로의 조립 지점은 `src/api/deps.py`).

실행법:
    cd <저장소 루트>
    python scripts/run_refinement.py [--force] [source1 source2 ...]

인자 없이 실행하면 `common_activities` 전체를 대상으로 한다.

`--force`는 스킵 판정을 건너뛰고 대상 문서를 전부 다시 정제한다. 평상시엔 필요 없다 — 원문이
바뀌거나 처리 파이프라인 버전(`CURRENT_PROCESSING_VERSION`)이 오르면 스킵 판정이 알아서 다시
돌린다. 원문도 파이프라인도 그대로인데 결과만 다시 만들고 싶을 때(예: AI 응답이 부실했을 때)만
쓴다. 모든 정제 단계가 AI 호출이라 건당 비용이 드는 점을 유의한다. `ANTHROPIC_API_KEY`가 저장소 루트의
`.env`(배포 서버에서는 컨테이너 환경변수)에 설정돼 있어야 한다 — 없으면 AI 공급자
생성 시점이 아니라 실제 AI API 호출 시점에 인증 에러가 난다.

cron 연동은 아직 없다 — 사람이 필요할 때 수동 실행하는 배치다. 버전/변경 관리 덕분에 raw가 안
바뀐 문서는 재실행해도 AI를 다시 호출하지 않고(비용 낭비 방지), 품질 게이트가 구조화 추출 직후
publish_status를 자동으로 매기지만, 그래도 수동 실행을 권장한다 — REVIEW_REQUIRED로 표시된
문서를 사람이 살펴보는 관리 화면이 아직 없기 때문이다.
"""

import sys
from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

from dotenv import load_dotenv  # noqa: E402

load_dotenv(CRAWLING_ROOT / ".env")

from src.core.services.refinement.refinement_runner import run_refinement_batch  # noqa: E402
from src.core.services.refinement.structured_extractor import StructuredExtractor  # noqa: E402
from src.infra.ai_anthropic import AnthropicSchemaGuidedText  # noqa: E402
from src.infra.db import get_batch_db  # noqa: E402
from src.infra.postgres import engine as pg_engine  # noqa: E402
from src.infra.postgres.opportunity_repository import (  # noqa: E402
    PostgresOpportunityRepository,
)
from src.infra.raw_document_reader import MongoRawDocumentReader  # noqa: E402
from src.infra.repositories.activity_repository import ActivityRepository  # noqa: E402
from src.shared.config import get_settings  # noqa: E402


def main() -> None:
    args = sys.argv[1:]
    force = "--force" in args
    sources = [a for a in args if a != "--force"] or None
    unknown = [a for a in (sources or []) if a.startswith("-")]
    if unknown:
        print(
            f"[run_refinement] 알 수 없는 옵션: {', '.join(unknown)} — "
            "사용법: python scripts/run_refinement.py [--force] [source1 ...]",
            file=sys.stderr,
        )
        raise SystemExit(2)

    db = get_batch_db()

    if force:
        print(
            "[run_refinement] --force: 스킵 판정을 건너뛰고 전부 다시 정제한다(AI 호출 비용 발생)"
        )

    # 구조화 저장소는 접속 문자열이 있을 때만 켠다. 없으면 정제는 그대로 돌고 그 경로만 꺼진다 —
    # 쓰지 않는 경로 때문에 배치 전체가 멈추지 않게 하기 위함이다.
    # AI 공급자를 여기서 만들어 넘긴다 — 도메인은 어느 공급자인지 모른다.
    #
    # 단계 구성을 넣는 자리도 여기다. 싸고 빠른 공급자에게 먼저 묻고 모자랄 때만 비싼 쪽으로
    # 올리려면, 아래를 `StagedExtractor([싼쪽, 비싼쪽], 판정)`으로 바꾸면 된다
    # (`src/core/services/refinement/staged_extractor.py`). 정제 모듈은 그 변화를 모른다 —
    # 작업 Port만 보기 때문이다. 지금은 공급자가 하나라 단계를 두지 않는다.
    settings = get_settings()
    extractor = StructuredExtractor(
        AnthropicSchemaGuidedText(settings.anthropic_api_key, settings.anthropic_model)
    )

    if pg_engine.is_configured():
        with pg_engine.session_scope() as session:
            summary = run_refinement_batch(
                ActivityRepository(db),
                MongoRawDocumentReader(db),
                sources=sources,
                force=force,
                extractor=extractor,
                opportunity_repo=PostgresOpportunityRepository(session),
            )
    else:
        print(
            "[run_refinement] DATABASE_URL이 없어 구조화 저장소 기록을 건너뛴다 "
            "— 정제 자체는 그대로 진행한다."
        )
        summary = run_refinement_batch(
            ActivityRepository(db),
            MongoRawDocumentReader(db),
            sources=sources,
            force=force,
            extractor=extractor,
        )

    print(
        f"[run_refinement] 처리 {summary.processed}건 — 구조화 추출/정규화 {summary.refined}건, "
        f"카테고리 분류 {summary.categorized}건, 자격조건 구조화 {summary.eligibility_structured}건, "
        f"중복 병합 {summary.merged}건 반영"
    )
    print(f"[run_refinement] 구조화 저장소 기록 {summary.opportunities_written}건")
    print(
        f"[run_refinement] 품질 게이트 — PUBLISHED {summary.published}건, "
        f"REVIEW_REQUIRED {summary.review_required}건"
    )
    if summary.skipped_no_raw:
        print(f"[run_refinement] raw 문서를 못 찾아 건너뜀: {len(summary.skipped_no_raw)}건")
    if summary.skipped_no_text:
        print(f"[run_refinement] 정제할 텍스트가 없어 건너뜀: {len(summary.skipped_no_text)}건")
    if summary.skipped_parse_error:
        print(
            f"[run_refinement] AI 응답 파싱 실패로 건너뜀(REVIEW_REQUIRED 후보): {len(summary.skipped_parse_error)}건"
        )
    if summary.skipped_api_error:
        print(
            f"[run_refinement] AI API 호출 자체가 실패해 건너뜀(재시도 대상): {len(summary.skipped_api_error)}건"
        )
    category_failures = (
        len(summary.category_skipped_no_text)
        + len(summary.category_skipped_parse_error)
        + len(summary.category_skipped_api_error)
    )
    if category_failures:
        print(
            f"[run_refinement] 카테고리 분류 실패로 건너뜀: {category_failures}건 "
            f"(텍스트없음 {len(summary.category_skipped_no_text)}, "
            f"파싱실패 {len(summary.category_skipped_parse_error)}, "
            f"API실패 {len(summary.category_skipped_api_error)})"
        )
    if summary.skipped_unchanged:
        print(f"[run_refinement] raw가 안 바뀌어 재추출 생략: {len(summary.skipped_unchanged)}건")
    if summary.version_bumped:
        print(
            f"[run_refinement] 정제 결과가 의미 있게 바뀌어 버전이 오름: {len(summary.version_bumped)}건"
        )


if __name__ == "__main__":
    main()
