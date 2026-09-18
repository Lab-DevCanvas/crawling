"""`python -m src.collectors.government_policy.youthcenter` 단독 실행 진입점.

수집기 하나만 손으로 돌려 원본 응답을 확인할 때 쓴다. 실행 본문은
`src/collectors/cli.py`가 공통으로 갖고 있다(`docs/collector-integration.md` 참고).
"""

from src.collectors.cli import run_source_cli

if __name__ == "__main__":
    raise SystemExit(run_source_cli("youthcenter"))
