"""
수집기 하나를 손으로 돌리는 공통 CLI 본문.

역할/범위: 각 collector 패키지의 `__main__.py`는 소스명만 넘기고 실제 실행은 전부 이 함수가 한다 —
"키가 없으면 어떻게 알리는가", "예외를 어떻게 출력하는가", "종료 코드는 무엇인가"가 수집기마다
제각각이 되지 않게 하기 위함이다. collector 인스턴스는 `src/collectors/factory.py`가 만들므로
API 키 확인 로직도 여기 다시 쓰지 않는다.

실행 규약(저장소 전체 공통):
    python -m src.collectors.<category>.<site>       # 예: python -m src.collectors.contest.allcon

MongoDB 적재는 하지 않는다. 이 진입점은 "원본 응답을 눈으로 확인"하는 용도이고, 정식 실행 경로는
`scripts/run_collectors.py`(cron)와 `/crawl-jobs` API다. 수집 결과를 파일로 보고 싶으면
`COLLECTOR_SAVE_LOCAL_JSON=1`로 켠다(`src/collectors/base.py` 참고).
"""

from __future__ import annotations

from src.collectors.factory import build_collectors
from src.collectors.http import describe_error


def run_source_cli(source: str, mode: str = "today") -> int:
    """`source` 수집기를 한 번 실행하고 프로세스 종료 코드(0=성공, 1=실패)를 반환한다."""
    collector = build_collectors().get(source)
    if collector is None:
        print(f"[{source}] 실행할 수 없다 — 이 소스에 필요한 API 키가 비어 있다(.env 확인).")
        return 1

    try:
        collector.run(mode=mode)  # type: ignore[attr-defined]
    except Exception as e:  # noqa: BLE001 — 사람이 보는 CLI라 스택트레이스 대신 한 줄로 알린다
        print(f"[{source}] 실패: {describe_error(e)}")
        return 1
    return 0
