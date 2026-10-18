"""
DAG가 쓰는 값의 **유일한 진입점** — 기계에 매달린 것은 전부 여기서만 읽는다.

## 왜 `Settings`를 쓰지 않는가

오케스트레이터는 이 저장소와 환경을 공유할 수 없다(`requirements-airflow.txt` 참고). 그래서
`src.shared.config`를 불러올 수 없다 — 그 모듈이 쓰는 설정 라이브러리가 그 환경에 없다.

규칙의 취지는 "환경변수의 이름과 기본값을 정하는 곳이 **하나**"다. 그 취지를 두 번째 환경에서도
지키기 위해, 이 파일이 `dags/`의 유일한 그 자리가 된다. 다른 DAG 파일은 환경을 직접 읽지 않고
여기서 받는다 — 검사기가 그것을 강제한다(`scripts/checks/env_access.py`).

## 왜 값을 밖에서 주도록 하는가

어느 기계에 오케스트레이터를 두는지가 아직 정해지지 않았다. 이미지 이름·메모리 상한·환경파일
경로·동시 실행 수가 코드에 박혀 있으면 기계를 옮길 때 코드를 고쳐야 하고, 그 값이 테스트에도
묶이지 않아 **아무도 모르게 바뀔 수 있다**(실제로 상한을 `40g`으로 바꿔도 모든 관문이 통과했다).

## 경로를 절대 경로로 만드는 이유

`docker run --env-file .env`의 상대 경로는 **명령을 실행하는 프로세스의 작업 디렉터리**를 기준으로
풀린다. 지금 쓰는 cron은 `cd <저장소>`로 그것을 보장하지만, 작업 런너의 작업 디렉터리는 `/`다.
그대로 두면 배포에서 환경파일을 찾지 못하고, 더 나쁘게는 **그 자리에 있는 다른 환경파일로 수집한다.**
그래서 이 파일의 위치에서 저장소 뿌리를 구해 절대 경로로 넘긴다.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Final

#: 이 파일은 `<저장소>/dags/`에 있다.
REPO_ROOT: Final = Path(__file__).resolve().parents[1]


def _env(name: str, default: str) -> str:
    return os.environ.get(name, "").strip() or default


@dataclass(frozen=True)
class CollectionConfig:
    """수집 DAG가 쓰는 값 전부."""

    image: str
    memory_limit: str
    env_file: str
    #: 한 번에 돌릴 소스 수.
    #:
    #: **1이 기본값인 이유**: 수집 컨테이너는 각자 메모리 상한을 갖지만, 동시에 돌면 그 상한이
    #: 더해진다. 소스가 열셋이면 상한 400MB가 5.2GB가 되고, 그것은 어느 기계에서도 배분을
    #: 넘긴다. 이 저장소에는 수집이 기계 메모리를 모두 먹어 **기계가 통째로 응답 불능이 된**
    #: 기록이 있고, 지금 상한이 그 사고의 결과다. 올릴 때는 그 기계의 여유를 재서 올린다.
    max_concurrent_sources: int
    #: 소스 하나가 이 시간을 넘기면 그 작업을 끊는다.
    #:
    #: 없으면 응답 없는 컨테이너가 무한히 "도는 중"으로 남고, 회차 중복을 막아 둔 설정 때문에
    #: **이후 모든 예정 수집이 큐에서 멈춘다.** 지금 쓰는 cron은 회차가 서로 독립이라 그런 일이
    #: 없었다 — 오케스트레이터로 옮기면서 새로 생기는 위험이다.
    source_timeout: timedelta

    @classmethod
    def from_environment(cls) -> CollectionConfig:
        """환경에서 읽고, 없으면 기본값을 쓴다."""
        return cls(
            image=_env("COLLECTOR_IMAGE", "taco-infocroll-api"),
            memory_limit=_env("COLLECTOR_MEMORY_LIMIT", "400m"),
            env_file=_env("COLLECTOR_ENV_FILE", str(REPO_ROOT / ".env")),
            max_concurrent_sources=int(_env("COLLECTOR_MAX_CONCURRENT_SOURCES", "1")),
            source_timeout=timedelta(minutes=int(_env("COLLECTOR_SOURCE_TIMEOUT_MINUTES", "30"))),
        )
