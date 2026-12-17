"""
수집 실행의 결과를 작업 이력에 남긴다 — **소스마다 한 건**.

사용법:
    python scripts/record_pipeline_run.py '<요약 JSON>'
    python scripts/record_pipeline_run.py --encoded <압축해 base64로 바꾼 요약 JSON>

오케스트레이터는 두 번째 모양으로 부른다. 요약에는 실패한 소스의 출력이 들어 있고, 그 안의 `&` 같은
글자는 원격 명령에 실을 수 없다(`scripts/orchestration/containers.py`의 `encode_summary`).

## 왜 이 스크립트가 따로 있는가

오케스트레이터는 이 저장소의 의존성을 갖지 않는다(`scripts/orchestration/__init__.py` 참고).
그래서 저장소에 쓰는 일도 **컨테이너 안에서** 해야 하고, 그 진입점이 이것이다.

## 왜 소스마다 남기는가 — "전체"로 남기면 소스별 칸을 덮는다

운영 대시보드는 소스별 상태를 이렇게 찾는다(`src/infra/repositories/dashboard_repository.py`):

    {"source": {"$in": [<소스명>, "all"]}}  를 created_at 역순으로 하나

즉 `source="all"` 레코드는 **모든 소스의 칸에 걸린다.** 전체 실행을 한 건으로 남기면

- 열셋 중 하나만 실패해도 **성공한 열둘이 전부 실패로 보이고**,
- 예정 실행이 하루 두 번 "전체"를 쌓으므로 **사람이 소스 하나만 돌린 이력이 영구히 가려진다.**

전체 실행의 이력은 오케스트레이터가 이미 갖는다. 그래서 이 컬렉션에는 **소스별로** 남겨,
화면이 소스마다 자기 상태를 보게 한다.

## 비어 있는 요약을 성공으로 넘기지 않는다

소스를 한 건도 돌리지 못한 회차는 성공한 회차가 아니다. 그것을 완료로 남기면 **화면이 초록인
동안 어떤 소스는 며칠째 비어 있을 수 있다** — 이 파일이 막으려는 것이 정확히 그 상태다.
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

from src.infra.db import get_batch_db  # noqa: E402
from src.infra.repositories.crawl_job_repository import CrawlJobRepository  # noqa: E402
from src.shared.secret_scrub import scrub  # noqa: E402


class MalformedSummary(ValueError):
    """요약의 모양이 맞지 않다 — 기록할 수 없다.

    **같은 이름의 예외가 `scripts/orchestration/indexing.py`에도 있다.** 둘은 다른 요약을 읽고
    다른 환경에서 산다 — 이쪽은 컨테이너 안에서 수집 요약을, 저쪽은 오케스트레이터 환경에서
    색인 회차의 출력을 읽는다. 환경이 갈려 한 벌로 묶을 수 없으므로 두 벌이지만, 이름이 같아
    한쪽을 잡는 `except`가 다른 쪽을 잡는다고 믿기 쉽다.
    """


def _sources(summary: dict[str, object]) -> list[tuple[str, int, dict[str, object]]]:
    """요약에서 소스별 결과를 꺼낸다. 모양이 어긋나면 거절한다.

    모양 검사를 여기서 하는 이유: 틀린 모양을 너그럽게 받으면 **아무 소스도 돌지 않은 회차가
    완료로 남는다.** 실제로 빈 객체(`{}`)와 글자로 온 실패 목록이 모두 완료로 기록됐다.
    """
    rows = summary.get("sources")
    if not isinstance(rows, list) or not rows:
        raise MalformedSummary(
            "요약에 소스별 결과가 없다 — 수집이 한 건도 돌지 않았거나 요약이 잘못됐다"
        )
    checked: list[tuple[str, int, dict[str, object]]] = []
    for row in rows:
        if not isinstance(row, dict):
            raise MalformedSummary(f"소스별 결과가 객체가 아니다: {row!r}")
        source = row.get("source")
        exit_code = row.get("exit_code")
        if not isinstance(source, str) or not isinstance(exit_code, int):
            raise MalformedSummary(f"소스별 결과의 모양이 맞지 않다: {row!r}")
        checked.append((source, exit_code, row))
    return checked


def _job_status(exit_code: int, row: dict[str, object]) -> tuple[str, str | None]:
    """소스별 결과를 (작업 상태, 실패 사유)로 바꾼다.

    메모리 상한 초과와 그 밖의 실패는 손 쓸 곳이 다르므로 종료 코드와 함께 사유에 남긴다.
    """
    if exit_code != 0:
        reason = "메모리 상한 초과" if row.get("out_of_memory") else "수집 실패"
        return "failed", f"{reason}(종료 코드 {exit_code})"
    return ("partial", None) if row.get("status") == "PARTIAL" else ("completed", None)


def record(summary: dict[str, object]) -> list[str]:
    """소스마다 이력 한 건을 남기고 그 식별자들을 돌려준다.

    실패한 소스는 **실패로** 남긴다. 그리고 종료 코드를 함께 남긴다 — 메모리 상한 초과(137)와
    그 밖의 실패는 손 쓸 곳이 다르고, 코드를 버리면 그 구별이 사라진다.
    """
    repository = CrawlJobRepository(get_batch_db())
    round_id = summary.get("round_id")
    if round_id is not None and not isinstance(round_id, str):
        raise MalformedSummary(f"회차 식별자가 문자열이 아니다: {round_id!r}")
    job_ids: list[str] = []
    for source, exit_code, row in _sources(summary):
        status, error = _job_status(exit_code, row)
        if round_id:
            job_ids.append(repository.record_round(source, round_id, status, dict(row), error))
            continue
        job_id = repository.create(source)
        repository.mark_running(job_id)
        if status == "failed":
            repository.mark_failed(job_id, error or "수집 실패")
        elif status == "partial":
            repository.mark_partial(job_id, dict(row))
        else:
            repository.mark_completed(job_id, dict(row))
        job_ids.append(job_id)
    return job_ids


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="수집 실행의 결과를 작업 이력에 남긴다")
    parser.add_argument("summary", nargs="?", help="요약 JSON")
    parser.add_argument("--encoded", help="zlib으로 압축해 base64로 바꾼 요약 JSON")
    try:
        args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    except SystemExit as exc:
        return int(exc.code or 0)
    if (args.summary is None) == (args.encoded is None):
        print("[record_pipeline_run] 요약 하나를 넘겨야 한다", file=sys.stderr)
        return 2
    try:
        text = (
            zlib.decompress(base64.b64decode(args.encoded, validate=True)).decode("utf-8")
            if args.encoded is not None
            else args.summary
        )
        summary = json.loads(text)
    except (ValueError, zlib.error) as exc:
        print(f"[record_pipeline_run] 요약을 읽을 수 없다: {exc}", file=sys.stderr)
        return 2
    if not isinstance(summary, dict):
        print("[record_pipeline_run] 요약은 객체여야 한다", file=sys.stderr)
        return 2

    try:
        job_ids = record(summary)
    except MalformedSummary as exc:
        print(f"[record_pipeline_run] {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - 기록 실패가 수집 결과를 버리게 하지 않는다
        print(f"[record_pipeline_run] 기록하지 못했다: {scrub(str(exc))}", file=sys.stderr)
        return 1
    print(f"[record_pipeline_run] 소스 {len(job_ids)}건을 작업 이력에 남겼다")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
