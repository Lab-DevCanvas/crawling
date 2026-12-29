"""
collector 실행 + MongoDB 적재 CLI — 수집을 돌리는 단일 진입점. 하루 두 번 깨우는 자리는
오케스트레이터의 수집 DAG이고(docs/airflow-operations.md), OS cron은 되돌릴 때 쓰는 길로
남아 있다(cron/README.md).

역할/범위: 실제 "collector를 만들고 실행하고 저장하는" 로직은 `src/core/services/collection/crawl_runner.py`에 있다
(scripts/는 재사용 가능한 로직을 두지 않고 호출만 한다는 원칙 — docs/directory-structure.md
"폴더별 역할" 표 참고). 이 파일은 저장 구현체(`MongoCrawlStorage`)를 조립해 `run_all()`/`run_source()`에
넘기고 콘솔에 결과를 출력하는 CLI 래퍼다 — 배치 경로의 조립 지점이다(API 경로의 조립 지점은
`src/api/deps.py`).
`src/api/routers/crawl_jobs.py`(수동 크롤링 트리거 API)도 같은 `crawl_runner`를 호출해 cron과 API가
"collector를 어떻게 실행/저장하는지"에 대해 항상 같은 동작을 보장한다.

실행법:
    cd <저장소 루트>
    python scripts/run_collectors.py             # 전체 소스를 한 프로세스에서 순차 실행
    python scripts/run_collectors.py <source>    # 소스 하나만 실행
    python scripts/run_collectors.py --list      # 실행 가능한 소스 이름만 한 줄에 하나씩 출력

    설정값은 저장소 루트의 .env에서 읽는다(.env.example 참고). 배포 서버의 cron은 컨테이너
    환경변수로 주입된 값을 쓴다 — docs/secrets-and-config.md.

소스 하나만 받는 형태가 있는 이유: 깨우는 쪽이 전체를 한 프로세스에서 돌리지 않고 소스마다
**별도 컨테이너**를 띄워 순차 실행한다(수집 DAG와, 되돌릴 때 쓰는 `cron/collect_all.sh`가 같은
모양이다). 한 소스가 쓴 메모리가 프로세스에 남아 다음 소스로 누적되는 것을 막기 위함이다 —
근거와 사고 이력은 cron/README.md 참고. `--list`는 그 루프가 소스 목록을 얻는 통로이고, 목록의
단일 출처는 여전히 `build_collectors()`다(셸 스크립트에 소스 이름을 적어두지 않는다).

종료 코드: 실패한 소스가 하나라도 있으면 1, 없으면 0. 일부 항목만 받지 못한 부분수집(`PARTIAL`)은
0이고 결과 줄과 경고로 드러난다. 등록되지 않은 소스 이름을 넘기면 2.
운영자가 비활성화(`SourceConfig.enabled=False`)한 소스는 실패가 아니므로 0이다 — cron 로그에서
"꺼둔 소스"와 "깨진 소스"가 구분돼야 하기 때문이다. 시간 제한에 걸리면 124, 메모리 상한에 걸리면
137이고, 그 직전에 실행하던 자리가 표준 오류에 남는다(`scripts/limit_watch.py`).

예약: 하루 두 번(KST 12:00/18:00) 돈다. 그 시각을 가진 자리는 수집 DAG이고
(docs/airflow-operations.md), 같은 시각의 cron 항목은 꺼진 채로 남아 있다
(`cron/crontab.example` · `cron/README.md`) — 두 자리가 함께 켜지면 수집이 두 번 돈다.

감사 원장: 회차의 시작과 끝을 남긴다(`scripts/audit_trail.py`). 남기지 않으면 하루 두 번 도는
일이 원장에 한 줄도 없고, 그러면 하루 요약이 아무 일도 없었던 하루와 수집이 멈춘 하루를 같은
모양으로 보여 준다.

중복 방지: `store_collector_result()`가 쓰는 `RawRepository`/`ActivityRepository`의 upsert가
(source, source_native_id) 기준으로 이미 있는 문서를 갱신할 뿐 새 문서를 만들지 않으므로, 매일
"오늘자 데이터만" 재수집해도 내용이 같으면 중복 저장되지 않는다(DB 유니크 인덱스로 이중 방어 —
docs/mongodb-schema.md "중복 방지 키" 참고).

실패 처리: 전체 실행에서는 한 collector가 실패해도(예: bokjiro 429) 나머지 collector는 계속
실행한다 — 전체가 한 소스 실패로 멈추면 안 되기 때문. 실패한 소스는 콘솔에 요약으로 남긴다.
소스 하나만 실행할 때는 그 소스의 실패가 곧 이 프로세스의 실패다.
"""

import json
import sys
import traceback
from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

from scripts.audit_trail import audited_round  # noqa: E402
from scripts.env_file import load_env_file  # noqa: E402
from scripts.limit_watch import watch_limits  # noqa: E402
from src.core.services.collection.crawl_runner import (  # noqa: E402
    build_collectors,
    run_all,
    run_source,
)
from src.infra.crawl_storage import MongoCrawlStorage  # noqa: E402
from src.infra.db import ensure_indexes, get_batch_db  # noqa: E402
from src.infra.retry import StorageRetry  # noqa: E402
from src.shared.config import get_settings  # noqa: E402
from src.shared.errors.crawl import SourceDisabledError, UnknownSourceError  # noqa: E402
from src.shared.observability.logging_setup import configure_logging  # noqa: E402
from src.shared.secret_scrub import scrub, scrubbed_output  # noqa: E402

USAGE = "사용법: python scripts/run_collectors.py [<source> | --list]"


#: 기계가 읽는 결과 줄의 머리말. 사람이 읽는 줄과 **같은 통로에 있지만 모양이 다르다** —
#: 머리말로 가려내므로 사람용 글이 바뀌어도 읽는 쪽이 깨지지 않는다.
RESULT_PREFIX = "[run_collectors] result "


def _print_result_line(source: str, result: dict) -> None:
    """이 소스가 몇 건을 가져왔는지 기계가 읽을 수 있게 내보낸다.

    ## 왜 필요한가

    건수는 사람이 읽는 글에만 있었고, 오케스트레이터는 그 글을 해석하지 않았다. 그래서
    **0건을 가져온 소스가 성공과 구별되지 않았다** — 실제로 열세 소스 중 둘이 한 건도
    가져오지 않았는데 회차가 전부 초록이었고 이력에도 "완료"만 남았다.

    사람이 읽는 글을 해석하는 쪽을 두지 않는 이유: 그 글은 사람을 위해 바뀌는 글이고, 바뀌면
    해석하는 쪽이 조용히 0을 읽는다. 기계용 줄을 따로 두면 모양이 계약이 된다.
    """
    print(
        RESULT_PREFIX
        + json.dumps(
            {
                "source": source,
                "raw": int(result["raw_count"]),
                "common": int(result["common_count"]),
                "status": result.get("status", "SUCCESS"),
                "targets": int(result.get("targets", 0)),
                "failed": int(result.get("failed", 0)),
                "deferred": int(result.get("deferred", 0)),
                "storage_retries": int(result.get("storage_retries", 0)),
                "quality_issues": [str(one) for one in result.get("quality_issues") or []],
            },
            ensure_ascii=False,
        )
    )


def _print_sources() -> int:
    """실행 가능한 소스 이름을 한 줄에 하나씩 출력한다(cron/collect_all.sh의 루프 입력).

    DB에 연결하지 않는다 — 목록만 필요한 호출에서 MongoDB가 없다는 이유로 실패하면 안 된다.
    """
    for source in build_collectors():
        print(source)
    return 0


def _check_sources(source: str) -> None:
    """수집 성공 뒤 한정된 표본을 순환 점검한다. 점검 장애는 수집 결과와 분리한다."""
    import time
    from collections import Counter

    from src.collectors.availability import SOURCES, probe
    from src.collectors.http import request_policy
    from src.collectors.period import today_kst
    from src.infra.repositories.activity_repository import ActivityRepository

    if source not in SOURCES:
        return
    try:
        repo = ActivityRepository(get_batch_db())
        rows = repo.availability_candidates(source, today_kst().isoformat(), int(time.time()))
        counts: Counter[str] = Counter()
        start = time.monotonic()
        unknown = 0
        for row in rows:
            if time.monotonic() - start > 100 or unknown >= 3:
                break
            state = probe(source, row["source_native_id"])
            unknown = unknown + 1 if state == "unknown" else 0
            counts[repo.record_availability(row, state, int(time.time()))] += 1
            time.sleep(max(0.65, request_policy(source).interval_seconds))
        print(f"[availability] {source} {dict(counts)} unknown_streak={unknown}")
    except Exception as exc:
        print(f"[availability] {source} {type(exc).__name__}", file=sys.stderr)


def _poster_options(source: str | None = None) -> dict:
    from functools import partial

    from src.core.services.collection.poster import PosterEnricher
    from src.infra.lh_document import read_notice
    from src.infra.local_ocr import TesseractOCR
    from src.infra.repositories.poster_repository import BudgetedOCR, VerifiedPosters
    from src.infra.vision_ocr import VisionOCR, poster_candidate

    limit = get_settings().poster_ocr_monthly_limit
    if limit <= 0 and source not in ("lh_apply", None):
        return {}
    local = TesseractOCR()
    return {
        "posters": PosterEnricher(
            partial(poster_candidate, verified=VerifiedPosters(get_batch_db()))
            if limit > 0
            else poster_candidate,
            BudgetedOCR(get_batch_db(), VisionOCR(), limit, fallback=local) if limit > 0 else None,
            read_notice,
            priority_engine=BudgetedOCR(
                get_batch_db(), VisionOCR(), limit, priority=True, fallback=local
            )
            if limit > 0
            else None,
        )
    }


def _prepared_storage() -> MongoCrawlStorage:
    """인덱스를 보장한 저장소. 재시도 횟수를 저장과 함께 세려고 같은 정책 객체를 넘긴다."""
    retry = StorageRetry()
    db = get_batch_db()
    retry.call(lambda: ensure_indexes(db))
    return MongoCrawlStorage(db, retry)


def _run_one(source: str) -> int:
    """소스 하나 — 회차의 **경계**를 감사 원장에 남기고 돌린다.

    남기는 이유: 배포 서버의 수집은 소스마다 컨테이너 하나이고, 그 컨테이너가 하는 일이 곧 한
    회차다. 경계를 적지 않으면 하루 두 번 도는 일이 원장에 한 줄도 없고, 그러면 하루 요약이
    아무 일도 없었던 하루와 수집이 멈춘 하루를 **같은 모양으로** 보여 준다(실제로 그랬다).

    이름에 소스를 섞지 않고 `detail`에 담는 이유: 세는 쪽은 이름으로 묶으므로, 이름이 소스마다
    다르면 "수집 회차가 몇 번 돌았는가"를 세려면 열세 줄을 더해야 한다.
    """
    with audited_round("run_collectors.source") as detail:
        detail["source"] = source
        exit_code = _run_one_unaudited(source)
        detail["exit_code"] = exit_code
    return exit_code


def _run_one_unaudited(source: str) -> int:
    try:
        result = run_source(_prepared_storage(), source, **_poster_options(source))
    except UnknownSourceError:
        print(f"[run_collectors] 등록되지 않은 소스: {source}", file=sys.stderr)
        print(f"[run_collectors] {USAGE} — 이름 목록은 --list", file=sys.stderr)
        return 2
    except SourceDisabledError:
        # 운영자가 의도적으로 끈 상태다 — 고장이 아니므로 성공으로 끝낸다.
        print(f"[run_collectors] {source}: 운영자가 비활성화해 건너뜀")
        return 0
    except Exception as e:  # noqa: BLE001 — cron 로그에 사유를 남기고 종료 코드로만 알린다
        print(f"[run_collectors] {source} 실패(전체 재시도 소진): {scrub(str(e))}", file=sys.stderr)
        # 호출 흐름이 없으면 자동 수정 고리가 어느 코드를 읽어야 하는지 알 수 없다.
        print(scrub(traceback.format_exc()), file=sys.stderr)
        return 1

    status = result.get("status", "SUCCESS")
    if status == "FAILED":
        reason = result.get("error") or "대상 항목을 하나도 받지 못했다"
        print(f"[run_collectors] {source} 실패: {reason}", file=sys.stderr)
        _print_result_line(source, result)
        return 1
    if status == "SUCCESS":
        _check_sources(source)
    if status == "PARTIAL":
        print(
            f"[run_collectors] {source}: 부분수집 — 대상 {result['targets']}건 중 "
            f"{result['failed']}건을 받지 못했다",
            file=sys.stderr,
        )

    print(
        f"[run_collectors] {source}: raw {result['raw_count']}건, "
        f"common {result['common_count']}건 적재 완료, "
        f"재게시 {result.get('merged_reposts', 0)}건 묶음"
    )
    _print_result_line(source, result)
    return 0


def _run_all() -> int:
    """전체 소스 — 회차의 경계를 남기고 돌린다. 이유는 `_run_one`에 있다."""
    with audited_round("run_collectors.all") as detail:
        exit_code = _run_all_unaudited(detail)
        detail["exit_code"] = exit_code
    return exit_code


def _run_all_unaudited(detail: dict[str, object]) -> int:
    summary = run_all(_prepared_storage(), **_poster_options())

    for source, result in summary["results"].items():
        if result.get("status") == "SUCCESS":
            _check_sources(source)
        print(
            f"[run_collectors] {source}: raw {result['raw_count']}건, common {result['common_count']}건 적재 완료"
        )

    skipped = summary.get("skipped", [])
    if skipped:
        print(
            f"[run_collectors] 운영자가 비활성화(SourceConfig.enabled=False)해 건너뛴 소스: {', '.join(skipped)}"
        )

    failures = summary["failures"]
    # 끝 기록에 **몇 소스가 실패했는가**를 담는다. 수치가 없으면 "회차가 성공했다"가 큐가
    # 비어 있었다는 뜻인지 쉼 없이 일했다는 뜻인지 가릴 수 없다.
    detail["sources"] = len(summary["results"])
    detail["failed"] = len(failures)
    detail["skipped"] = len(skipped)
    if failures:
        for source, error in failures.items():
            print(f"[run_collectors] {source} 실패(전체 재시도 소진): {error}")
        print(f"[run_collectors] 실패한 소스: {', '.join(failures)}")
        return 1

    print(
        "[run_collectors] 전체 소스 성공(비활성화된 소스 제외)"
        if skipped
        else "[run_collectors] 전체 소스 성공"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    load_env_file()
    # 이 프로세스의 로그를 **거를 수 있는 모양으로** 세우고, 깨운 쪽이 넣은 추적 식별자를
    # 물려받는다. 부르지 않으면 이 컨테이너의 모든 줄에 식별자가 없고, 그러면 알림이 들고 온
    # 글자로 기계 안의 로그를 거를 수 없다 — 그 거르기가 이 체계의 알맹이다.
    configure_logging(get_settings())
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) > 1:
        print(f"[run_collectors] 인자가 너무 많다. {USAGE}", file=sys.stderr)
        return 2
    # 어느 경로로 나가는 글이든 비밀값을 지운다. 예외 추적까지 덮으려고 호출부가 아니라 스트림을 감싼다.
    with scrubbed_output():
        if not args:
            return _run_all()
        if args[0] == "--list":
            return _print_sources()
        if args[0].startswith("-"):
            print(f"[run_collectors] 알 수 없는 옵션: {args[0]}. {USAGE}", file=sys.stderr)
            return 2
        watch_limits()
        return _run_one(args[0])


if __name__ == "__main__":
    raise SystemExit(main())
