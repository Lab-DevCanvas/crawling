"""Infisical의 한 환경 비밀값을 실행 환경으로 내보내는 CLI.

배포 워크플로가 쓴다 — 내보낸 뒤의 단계들은 그 값을 평범한 환경변수로 읽으므로, 배포
스크립트(`scripts/gcp_deploy.sh`)는 Infisical을 전혀 모른다. 그 경계를 둔 이유: 비밀값을
어디서 받는지가 바뀌어도 배포 절차는 그대로여야 한다.

**자격증명이 없으면 아무것도 하지 않고 0으로 끝난다.** Infisical을 쓰지 않는 환경에서도 기존
환경변수로 그대로 배포되어야 하고, 그 상태가 정상이다.

사용법:
    python scripts/export_infisical_env.py --environment prod
    python scripts/export_infisical_env.py --environment prod --env-file "$GITHUB_ENV"
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.console import force_utf8_output  # noqa: E402
from scripts.infisical import (  # noqa: E402
    Credentials,
    InfisicalError,
    env_file_lines,
    fetch_secrets,
    login,
    mask_lines,
)
from src.shared.config.settings import get_settings  # noqa: E402

force_utf8_output()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Infisical 비밀값을 실행 환경으로 내보낸다")
    parser.add_argument("--environment", required=True, help="Infisical 환경 이름(dev/prod 등)")
    parser.add_argument(
        "--env-file",
        default="",
        help="값을 append할 파일 경로. 생략하면 받은 키 이름만 보여주고 내보내지 않는다",
    )
    args = parser.parse_args(argv)

    settings = get_settings()
    credentials = Credentials(
        project_id=settings.infisical_project_id,
        client_id=settings.infisical_client_id,
        client_secret=settings.infisical_client_secret,
    )
    if not credentials.configured:
        print("[export_infisical_env] 자격증명이 없어 건너뛴다 — 기존 환경변수를 그대로 쓴다")
        return 0

    try:
        secrets = fetch_secrets(login(credentials), credentials.project_id, args.environment)
    except InfisicalError as error:
        print(f"[export_infisical_env] 실패: {error}", file=sys.stderr)
        return 1

    if not secrets:
        print(
            f"[export_infisical_env] 환경 '{args.environment}'에 비밀값이 없다 — "
            f"환경 이름을 확인할 것",
            file=sys.stderr,
        )
        return 1

    # 값을 내보내기 **전에** 가리라고 먼저 지시한다. 순서가 바뀌면 그 사이에 값이 찍힐 수 있다.
    for line in mask_lines(secrets):
        print(line)

    if args.env_file:
        with Path(args.env_file).open("a", encoding="utf-8") as handle:
            handle.write("\n".join(env_file_lines(secrets)) + "\n")

    print(f"[export_infisical_env] {len(secrets)}개 내보냈다: {', '.join(sorted(secrets))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
