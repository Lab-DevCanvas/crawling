"""검색 요청·채팅 메시지의 단계 기록을 읽기 전용 JSON으로 출력한다.

실행: python scripts/inspect_search_trace.py --request-id <ID> 또는 --message-id <ID>
로직 위치: src/infra/repositories/search_trace_repository.py. 외부 추적 서비스로 전송하지 않는다.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.console import force_utf8_output  # noqa: E402
from scripts.env_file import load_env_file  # noqa: E402
from src.infra.db import get_trace_db  # noqa: E402
from src.infra.repositories.search_trace_repository import SearchTraceRepository  # noqa: E402
from src.shared.config import get_settings  # noqa: E402


def main() -> int:
    force_utf8_output()
    parser = argparse.ArgumentParser(description="검색 요청의 단계별 진단 기록 조회")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--request-id")
    group.add_argument("--message-id")
    args = parser.parse_args()
    load_env_file()
    settings = get_settings()
    try:
        repository = SearchTraceRepository(
            get_trace_db(), settings.collection_record_retention_days
        )
        rows = repository.read(request_id=args.request_id, message_id=args.message_id)
    except Exception as exc:  # noqa: BLE001 - 접속정보가 있는 예외 원문은 출력하지 않는다
        print(json.dumps({"error": type(exc).__name__}, ensure_ascii=False))
        return 1
    print(json.dumps(rows, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
