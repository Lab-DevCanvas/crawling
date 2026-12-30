"""
수집을 소스마다 컨테이너 하나로 돌린다 — 지금 `cron/collect_all.sh`가 하는 것과 같은 모양.

## 왜 컨테이너를 소스마다 따로 띄우는가

셸 스크립트가 세 가지 이유를 적어 두었고 그것을 그대로 지킨다:

1. **환경 격리** — 소스 하나가 남긴 상태가 다음 소스에 영향을 주지 않는다.
2. **API 보호** — 돌고 있는 API 컨테이너 안에서 수집을 돌리면 수집이 그 컨테이너의 메모리를
   먹고 API가 함께 죽는다.
3. **호스트 보호** — 상한이 없으면 수집이 기계 전체 메모리를 먹는다. 실제로 그렇게 기계가
   통째로 응답 불능이 된 일이 한 번 있었고, 지금 상한은 그 사고의 결과다.

같은 프로세스 안에서 수집을 돌리면 세 가지가 전부 깨진다. 그래서 이 모듈은 수집을 직접 하지
않고 **컨테이너를 띄우는 명령만 만든다.**

## 값을 환경에서 읽지 않는다

이미지 이름·메모리 상한·환경파일 경로를 전부 인자로 받는다. 읽는 쪽을 두면 "오케스트레이터가
아는 값"과 "이 저장소가 아는 값"이 둘로 갈려, 어느 쪽이 쓰였는지 모르게 된다. 기본값은 배선
지점이 한 곳에서 선언한다.
"""

from __future__ import annotations

import base64
import json
import subprocess
import sys
import zlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Final

from scripts.orchestration.diagnostics import (
    MAX_FULL_TEXT,
    MAX_SUMMARY_LINE,
    IncidentReport,
    redact,
)
from scripts.orchestration.remote import RemoteHost, wherever
from scripts.orchestration.trace import TRACE_ENV, sanitize

#: 컨테이너가 메모리 상한에 걸려 커널에 종료될 때의 종료 코드(128 + SIGKILL).
#:
#: 다른 실패와 구별해 남기는 이유: 원인이 다르고 손을 쓸 곳이 다르다. 상한 초과는 상한이나
#: 수집 방식을 고쳐야 하고, 나머지는 대상 사이트나 코드를 봐야 한다. 섞어 두면 "수집이 실패함"
#: 하나로 뭉쳐져 어느 쪽인지 사람이 로그를 열어 봐야 한다.
OOM_EXIT_CODE: Final = 137

#: 컨테이너 안의 시간 제한이 끊었을 때의 종료 코드(`timeout` 명령의 값).
TIME_LIMIT_EXIT_CODE: Final = 124

#: 시간 제한이 보낸 종료 요청을 무시할 때 강제로 끊기까지 기다리는 시간(초).
TIME_LIMIT_KILL_AFTER_SECONDS: Final = 30

#: 작업이 결과를 남기지 못하고 끝난 소스에 붙이는 종료 코드. 실제 프로세스의 값이 아니다.
NO_RESULT_EXIT_CODE: Final = -1

#: 컨테이너 안에서 수집을 실행하는 진입점.
COLLECTOR_ENTRYPOINT: Final = ("python", "scripts/run_collectors.py")

#: 소스 목록을 달라는 인자. 이 호출은 저장소에 연결하지 않는다.
LIST_FLAG: Final = "--list"

#: 이력을 남기는 진입점.
RECORD_ENTRYPOINT: Final = "scripts/record_pipeline_run.py"

#: 수집 진입점이 내보내는 **기계가 읽는 결과 줄**의 머리말.
#:
#: 사람이 읽는 글과 같은 통로로 오지만 모양이 다르다. 머리말로 가려내므로 사람용 글이 바뀌어도
#: 이쪽이 깨지지 않는다 — 사람용 글을 해석하면 그 글이 바뀔 때 조용히 0을 읽는다.
RESULT_PREFIX: Final = "[run_collectors] result "


@dataclass(frozen=True)
class ContainerSpec:
    """컨테이너를 띄울 때 쓰는 값."""

    image: str
    memory_limit: str
    env_file: str
    #: 이 컨테이너가 떠야 하는 기계.
    #:
    #: **비어 있으면 이 기계**다. 기본값을 비워 두는 이유: 지금 쓰는 경로(크론)와 로컬 시험은
    #: 같은 기계에서 돌고, 그 쪽에 기계 이름을 요구하면 쓰지 않는 값을 채우게 된다.
    #:
    #: 이 칸이 있어야 하는 이유: 수집을 어느 기계에서 돌릴지는 **아직 정해지지 않았다**(기계를
    #: 합칠지 논의 중이다). 값으로 두면 그 결정이 **코드 변경이 아니라 설정 변경**이 된다.
    #: 색인 쪽은 처음부터 그렇게 되어 있었고, 수집만 이 기계에 매여 있었다.
    host: RemoteHost = RemoteHost(project="", zone="", name="")
    #: 이 회차에만 덮어 쓸 값들. 바탕값은 **서버가 비밀값 저장소에서 받아 반영한다** —
    #: 오케스트레이터는 그 값을 들고 있지 않고, 들고 있으면 그 기계 디스크에 비밀이 남는다.
    #:
    #: 덮어도 되는 이름과 그 이유는 `scripts/orchestration/overrides.py`가 소유한다.
    overrides: tuple[tuple[str, str], ...] = ()
    #: 붙을 도커 네트워크. 비면 기본 네트워크다.
    #:
    #: 평가가 이것을 필요로 하는 이유: 벡터 저장소와 원장이 **묶음(compose)의 네트워크 안에**
    #: 있고, 그 안에서는 서비스 이름(`postgres`)으로 서로를 부른다. 묶음 밖에서 혼자 뜬
    #: 컨테이너는 그 이름을 풀 수 없어 검색이 전부 `AISearchUnavailableError`로 끝난다 —
    #: 그 말은 검색이 꺼졌다고 읽히지 **네트워크가 다르다고 말하지 않는다.**
    network: str = ""
    #: 그 기계에서 도커를 **`sudo`로** 불러야 하는가.
    #:
    #: 기계마다 다르다. 수집 기계에서는 오케스트레이터의 신원이 `docker` 그룹에 있어 그냥
    #: 부르면 되고, 색인 기계에서는 그렇지 않아 `sudo`가 필요하다 — 색인 회차가 이미 그렇게
    #: 부른다(`scripts/orchestration/indexing.py` 머리말이 그 이유를 갖는다).
    #:
    #: 값으로 두는 이유: 코드가 늘 `sudo`를 붙이면 그 신원이 **그 기계에서 필요 이상으로
    #: 넓어지고**, 늘 붙이지 않으면 색인 기계의 회차가 전부 `permission denied`로 끝난다.
    #: 실제로 후자였다 — 평가 회차 넷이 그 상태였고, 멈춰 있어 드러나지 않았다.
    sudo: bool = False
    #: 회차를 넘어 **남아야 하는 자리**. `(기계의 경로, 컨테이너 안의 경로)` 짝이다.
    #:
    #: 이 칸이 없던 동안 평가가 성립하지 않았다. 평가는 단계마다 **다른 컨테이너**를 띄우는데,
    #: 증거를 모으는 단계가 파일을 쓰고 재는 단계가 그 파일을 읽는다. 컨테이너는 `--rm`으로
    #: 사라지므로 **쓴 파일이 함께 사라졌고**, 재는 단계는 "증거 파일을 읽지 못했다"로 끝났다.
    #: 기준선도 같은 이유로 아무도 채울 수 없어, 하락 판정이 영원히 돌지 않았다 — 선언된 지표와
    #: 임계가 전부 글자로만 남은 상태였고, 그때 "통과했다"는 "아무것도 비교하지 않았다"였다.
    #:
    #: 수집·색인에는 비워 둔다. 그쪽이 남기는 것은 파일이 아니라 저장소의 문서다.
    mounts: tuple[tuple[str, str], ...] = ()
    #: 컨테이너 안에서 스스로 끝낼 시간(초). 0이면 제한하지 않는다.
    #:
    #: 오케스트레이터 쪽 제한 시간만 두면 부족하다. 작업 프로세스가 죽거나 SSH가 끊겨도 원격
    #: 컨테이너는 계속 돌고(2026-10-31 실제 발생), 그러면 다음 소스와 겹쳐 메모리 배분을 넘긴다.
    #: 컨테이너 안에 두면 **누가 죽든 시간이 지나면 끝난다.**
    time_limit_seconds: int = 0


@dataclass(frozen=True)
class CommandResult:
    """실행 결과 — 종료 코드와 양쪽 출력.

    `stderr`를 담는 이유: 수집 스크립트는 실패 사유를 표준 오류로 쓴다. 캡처하고 담지 않으면
    **실패했다는 사실만 남고 왜 실패했는지가 사라진다** — 지금 쓰는 cron은 두 출력을 모두 로그에
    흘려보내 사람이 읽을 수 있었다.
    """

    exit_code: int
    stdout: str
    stderr: str = ""


@dataclass(frozen=True)
class SourceOutcome:
    """소스 하나의 수집 결과."""

    source: str
    exit_code: int
    #: 그 소스가 가져온 공고 수. 수집 진입점이 말하지 않았으면 `None`.
    #:
    #: `None`과 `0`을 가른다 — **"가져온 것이 없다"와 "몇 건인지 모른다"는 다른 사실이다.**
    #: 모름을 0으로 바꾸면 진입점이 그 줄을 내보내지 않게 된 날 모든 소스가 0건으로 보이고,
    #: 그러면 경고가 전부 켜져 아무 뜻도 없게 된다.
    collected: int | None = None
    #: 수집 진입점이 말한 상태(`SUCCESS`·`PARTIAL`·`FAILED`). 말하지 않았으면 `None`.
    status: str | None = None
    #: 이번 회차 대상 중 상세를 받지 못해 저장하지 않은 항목 수.
    failed_items: int = 0
    #: 한도 때문에 다음 회차로 넘긴 항목 수. 실패가 아니다.
    deferred_items: int = 0
    #: 저장한 데이터의 품질 문제(최소 채움 비율 미달, 선언하지 않은 원천 필드). 수집 성공과 별개다.
    quality_issues: tuple[str, ...] = ()
    #: **실패한** 소스가 남긴 출력. 성공한 소스에는 비워 둔다.
    #:
    #: ## 왜 담는가
    #:
    #: 담지 않던 때에는 알림이 "실패한 소스가 있다: xxx"까지만 말할 수 있었다. 왜 실패했는지는
    #: 그 컨테이너의 출력에만 있고, 그 출력은 작업 로그로 흘러간 뒤 **작업 사이로 넘어가지
    #: 않아서** 판정하는 자리에 닿지 않았다. 그래서 알림을 받은 사람이 할 수 있는 일이 "그
    #: 기계의 작업 로그를 열어라"뿐이었다.
    #:
    #: 성공한 소스에 비워 두는 이유: 열세 소스의 출력을 전부 작업 사이로 나르면 그 값이 회차마다
    #: 오케스트레이터 저장소에 쌓인다. 성공한 소스가 말해야 하는 것(건수·상태)은 이미 수치로
    #: 들어 있다.
    output: str = ""

    @property
    def ok(self) -> bool:
        return self.exit_code == 0

    @property
    def out_of_memory(self) -> bool:
        """메모리 상한에 걸려 종료됐는가."""
        return self.exit_code == OOM_EXIT_CODE

    def as_record(self) -> dict[str, object]:
        """기록으로 남길 모양."""
        return {
            "source": self.source,
            "exit_code": self.exit_code,
            "ok": self.ok,
            "out_of_memory": self.out_of_memory,
            "collected": self.collected,
            "status": self.status,
            "failed_items": self.failed_items,
            "deferred_items": self.deferred_items,
            "quality_issues": list(self.quality_issues),
            "output": self.output[-MAX_FAILURE_OUTPUT:],
        }


#: 실패한 소스의 출력에서 들고 나가는 길이 상한.
#:
#: 작업 사이로 넘어가는 값이라 끝없이 키울 수 없다. 역추적 하나와 그 앞의 로그 몇십 줄이
#: 들어가는 크기로 둔다 — 알림 첨부로 그대로 나가는 글이기도 하다.
MAX_FAILURE_OUTPUT: Final = 20_000

#: 명령을 실제로 돌리는 함수. 테스트는 다른 것을 넘긴다.
Runner = Callable[[Sequence[str]], CommandResult]


#: 기계의 로그에서 이 저장소의 회차를 찾는 꼬리표의 머리. 발행 회차가 쓰는 `taco-marketing`과
#: 같은 모양이어야 한다 — 읽는 사람이 한 가지 규칙만 알면 되게.
LOG_TAG_PREFIX: Final = "taco-"


def _log_tag(spec: ContainerSpec) -> str:
    """journald에서 이 회차를 거를 꼬리표.

    이미지 이름에서 만드는 이유: 회차마다 이름을 따로 받으면 부르는 쪽이 하나를 빠뜨렸을 때
    꼬리표가 비고, 그러면 그 회차의 줄만 조용히 섞인다. 이미지는 **항상 있다.**
    """
    name = spec.image.rsplit("/", 1)[-1].split(":", 1)[0] or "batch"
    # 이미지 이름이 이미 머리를 달고 있으면 두 번 붙이지 않는다 — `taco-taco-…`는 사람이
    # 오타로 읽고, 거르는 규칙을 두 가지로 만든다.
    if name.startswith(LOG_TAG_PREFIX):
        return name
    return LOG_TAG_PREFIX + name


def build_command(spec: ContainerSpec, *arguments: str, trace_id: str = "") -> list[str]:
    """컨테이너를 띄우는 명령을 만든다.

    기계 이름이 비면 이 기계에서 돌리고, 있으면 그 기계로 보낸다(`wherever` 참고).

    `--memory-swap`을 `--memory`와 같게 두는 이유: 스왑을 쓰지 못하게 막는다. 스왑이 켜진
    기계에서는 상한에 걸린 수집이 스왑으로 흘러들어가 디스크를 때리며 기계를 느리게 만드는데,
    그 증상이 과거 사고에서 실제로 나타났다. 상한에 걸리면 **그 컨테이너만 죽는 쪽**이 낫다.

    추적 식별자를 환경으로 넣는 이유: 그 컨테이너가 남기는 로그와 감사 기록이 이 회차와 같은
    글자를 적어야, 알림 하나로 양쪽을 찾을 수 있다. 덮는 값과 **섞지 않는다** — 덮는 값은
    허용 목록이 지키는 설정값이고, 이것은 설정이 아니라 사건의 이름이다.

    ## 로그를 기계에 남기는 이유

    `--rm`은 컨테이너가 끝나면 그 **로그까지** 지운다. 알림에 실리는 것은 요약과 역추적이고,
    그 사이의 출력 — 어느 소재를 왜 건너뛰었는지, 몇 건에서 느려졌는지 — 은 사라졌다. 사람이
    사흘 뒤에 "그날 무슨 일이 있었나"를 물으면 답할 자리가 없었다.

    그래서 journald로 보낸다. 기계가 보존 기간을 소유하고(`scripts/gcp_vm_ready.sh`가
    14일로 정한다), 꼬리표로 회차 종류를 가를 수 있다. 발행 회차는 이미 그렇게 돌고 있었고
    (`deploy/n8n/run-round.sh`), 나머지만 빠져 있었다.
    """
    local = [
        *(["sudo"] if spec.sudo else []),
        "docker",
        "run",
        "--rm",
        # `--rm`이 지우는 로그를 기계에 남긴다(위 docstring). 꼬리표가 없으면 모든 회차의
        # 줄이 한 덩어리로 섞여, 읽는 사람이 무엇을 거를지 알 수 없다.
        "--log-driver",
        "journald",
        "--log-opt",
        f"tag={_log_tag(spec)}",
        f"--memory={spec.memory_limit}",
        f"--memory-swap={spec.memory_limit}",
        "--env-file",
        spec.env_file,
        *[part for pair in spec.mounts for part in ("-v", f"{pair[0]}:{pair[1]}")],
        *(["--network", spec.network] if spec.network else []),
        # 덮는 값은 **파일 뒤**에 둔다. 앞에 두면 파일이 다시 덮어, 겹쳐 썼다고 믿는데 실제로는
        # 바탕값으로 도는 상태가 된다 — 그 회차는 성공으로 끝나고 결과만 틀리다.
        *[part for name, value in spec.overrides for part in ("-e", f"{name}={value}")],
        *(["-e", f"{TRACE_ENV}={sanitize(trace_id)}"] if trace_id else []),
        spec.image,
        *_time_limit(spec),
        *arguments,
    ]
    # 기계 이름이 비면 이 목록을 그대로 돌리고, 있으면 그 기계로 보낸다. 가르는 곳을 한 군데
    # 두어 부르는 쪽에 분기가 생기지 않게 한다 — 그리고 원격으로 갈 때는 **울타리**를 지난다.
    return wherever(spec.host, local)


def _time_limit(spec: ContainerSpec) -> list[str]:
    """컨테이너 안 명령 앞에 붙일 시간 제한. 제한이 없으면 아무것도 붙이지 않는다."""
    if spec.time_limit_seconds <= 0:
        return []
    return ["timeout", "-k", str(TIME_LIMIT_KILL_AFTER_SECONDS), str(spec.time_limit_seconds)]


def run_subprocess(command: Sequence[str]) -> CommandResult:
    """기본 실행기 — 표준 출력을 모아 돌려준다.

    종료 코드로 예외를 던지지 않는다(`check=False`). 수집 실패는 **기록할 결과**이고, 예외로
    바꾸면 소스 하나의 실패가 나머지 소스의 결과까지 가져간다.

    해독 방식을 명시하는 이유: `text=True`만 쓰면 파이썬이 **그 기계의 로케일**로 해독한다.
    컨테이너가 내보내는 글은 UTF-8이고 이 저장소의 로그는 한국어라, 로케일이 UTF-8이 아닌
    기계에서는 출력이 깨지거나 해독 자체가 터진다. 같은 명령이 기계에 따라 다르게 동작하는
    상태이고, 이 저장소가 반복해 당한 부류다. `errors`를 둔 이유도 같다 — 글자 하나 때문에
    수집 결과를 잃는 쪽보다, 그 글자만 대체 문자로 남는 쪽이 낫다.
    """
    completed = subprocess.run(  # noqa: S603 - 인자를 목록으로 넘기므로 셸을 거치지 않는다
        list(command),
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return CommandResult(
        exit_code=completed.returncode,
        stdout=completed.stdout or "",
        stderr=completed.stderr or "",
    )


def _reject_non_names(sources: Sequence[str]) -> None:
    """목록 통로에 이름이 아닌 것이 왔으면 거절한다.

    이 통로는 **소스 이름만** 나르기로 한 자리인데, 같은 통로로 진단을 내보내면 그 글의 낱말이
    소스 이름이 된다. 그러면 없는 소스로 컨테이너를 띄우려 들고, 그 실패가 "수집 실패"로
    기록되면서 **원인은 어디에도 나타나지 않는다.** 실제로 그 상태였다(키가 빠진 환경에서만
    드러나는 종류라 오래 보이지 않았다).

    걸러내지 않고 거절하는 이유: 걸러내면 통로가 더럽혀진 사실 자체가 사라진다. 소스 하나가
    조용히 빠진 수집은 성공한 수집처럼 보인다.
    """
    strange = [name for name in sources if not name.replace("_", "").isalnum()]
    if strange:
        raise RuntimeError(
            f"소스 목록에 이름이 아닌 것이 있다: {', '.join(strange)} — "
            f"이 통로는 소스 이름만 나른다. 진단은 표준 오류로 보낼 것"
        )


#: 실패 메시지에 붙일 꼬리 길이. 길면 알림이 잘리고 짧으면 원인이 안 보인다.
FAILURE_TAIL_CHARS: Final = 400


def _tail(output: str) -> str:
    """터진 명령이 남긴 말의 **끝부분.** 원인은 보통 마지막 줄에 있다.

    이 자리가 필요한 이유: 종료 코드만 적어 보내면 "이미지와 환경파일을 확인할 것" 같은 추측만
    남고, 실제 원인(권한, 자격, 없는 파일)은 어디에도 나타나지 않는다. 그 상태로 수집이 나흘
    멈춰 있었고, 원인을 찾으려고 사람이 같은 명령을 손으로 다시 돌려야 했다.
    """
    text = " ".join(output.split())
    if len(text) <= FAILURE_TAIL_CHARS:
        return text
    return "..." + text[-FAILURE_TAIL_CHARS:]


def list_sources(spec: ContainerSpec, *, runner: Runner = run_subprocess) -> list[str]:
    """수집할 수 있는 소스 이름.

    목록을 이 저장소에서 직접 읽지 않고 컨테이너에 묻는 이유: 목록의 단일 출처가 이미지 안의
    코드이고, 오케스트레이터 환경에는 그 코드를 불러올 의존성이 없다. 양쪽에서 각자 읽으면
    목록이 갈라질 수 있다.

    빈 목록은 **실패로 본다.** 소스가 하나도 없는 수집은 성공한 수집이 아니라 이미지나 환경파일이
    잘못됐다는 신호이고, 성공으로 넘기면 그날 수집이 통째로 비어도 아무 소리가 나지 않는다.
    """
    result = runner(build_command(spec, *COLLECTOR_ENTRYPOINT, LIST_FLAG))
    if result.exit_code != 0:
        raise RuntimeError(
            f"소스 목록을 얻지 못했다(종료 코드 {result.exit_code}) — "
            f"{_tail(result.stderr) or _tail(result.stdout) or '터진 쪽이 아무 말도 남기지 않았다'}"
        )
    sources = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    if not sources:
        raise RuntimeError("수집할 수 있는 소스가 없다 — 이미지나 환경파일을 확인할 것")
    _reject_non_names(sources)
    return sources


#: 도커에 닿지 못했을 때 그 기계가 내놓는 말. 판 사이에 문구가 조금씩 다르므로 **두 조각**을
#: 본다 — 둘 중 하나만 보면 판이 바뀐 날 조용히 못 알아본다.
NO_DOCKER_MARKS: Final = ("docker.sock", "Cannot connect to the Docker daemon")


def no_machine_hint(output: str) -> str:
    """출력이 "이 기계에 도커가 없다"면 **진짜 원인**을 말한다. 아니면 빈 문자열.

    왜 이 판독이 필요한가: 오케스트레이터에는 도커가 없다(일부러 그렇다 — 그 기계는 깨우기만
    한다). 그래서 회차 설정에 기계 이름이 비어 있으면 명령이 **자기 기계에서** 돌려고 하고,
    돌아오는 말은 `dial unix /var/run/docker.sock: no such file or directory`다. 그 말은
    사실이지만 **손댈 곳을 가리키지 않는다** — 고칠 것은 도커가 아니라 비어 있는 기계 이름이다.

    실제로 마케팅 회차가 그 말만 남기고 죽었고, 평가 계열 회차들도 같은 자리에 있다.
    """
    if not any(mark in output for mark in NO_DOCKER_MARKS):
        return ""
    return (
        "이 회차가 **오케스트레이터 자기 기계에서** 컨테이너를 띄우려 했다 — 그 기계에는 "
        "도커도 이미지도 없다. 고칠 곳은 도커가 아니라 비어 있는 기계 이름(`*_VM_NAME`·"
        "`*_GCP_PROJECT`·`*_GCP_ZONE`)과 환경파일(`*_ENV_FILE`)이다"
    )


def entrypoint_record(result: CommandResult, *, kept: int) -> dict[str, object]:
    """회차 결과를 작업 사이로 넘길 모양으로. **두 출력을 모두 싣는다.**

    표준 출력만 싣던 동안 알림이 "출력 없음"이라고 말했다. 실패 사유는 보통 **표준 오류**로
    나오기 때문이다 — 실제로 평가 회차가 `permission denied while trying to connect to the
    docker API`로 죽었는데, 그 문장이 기록에도 알림에도 남지 않았다. 그러면 알림을 받은 사람이
    볼 수 있는 것은 "종료 1"뿐이고, 그것으로는 손댈 곳을 고를 수 없다.

    꼬리를 자르는 이유: 이 값은 작업 사이로 넘어가므로 끝없이 키울 수 없다. **끝에서** 자르는
    이유: 원인은 보통 마지막에 있다.
    """
    said = "\n".join(part for part in (result.stdout.strip(), result.stderr.strip()) if part)
    return {"exit_code": result.exit_code, "output": said[-kept:]}


def run_entrypoint(
    spec: ContainerSpec,
    entrypoint: Sequence[str],
    *,
    runner: Runner = run_subprocess,
    trace_id: str = "",
) -> CommandResult:
    """컨테이너 안의 진입점 하나를 돌린다 — 수집 말고 다른 배치가 쓰는 자리.

    왜 수집과 같은 함수를 쓰지 않는가: 수집은 **소스별 결과를 값으로** 돌려줘야 하고(한 소스의
    실패가 다음 소스를 막지 않도록), 그 때문에 `SourceOutcome`을 만든다. 다른 배치는 소스라는
    개념이 없어 그 모양이 맞지 않는다.

    출력은 **성공해도** 내보낸다. 버리면 그 배치가 무엇을 했는지가 사라지고, 그것이 0건을
    가져온 소스를 성공과 구별할 수 없게 만든 바로 그 실수다.
    """
    result = runner(build_command(spec, *entrypoint, trace_id=trace_id))
    headline = (
        f"[{entrypoint[-1]}] 완료"
        if result.exit_code == 0
        else f"[{entrypoint[-1]}] 실패 — 종료 코드 {result.exit_code}"
    )
    _report(headline, result)
    return result


def _result_line(stdout: str) -> dict[str, object]:
    """수집 진입점의 결과 줄을 읽는다. 없거나 깨졌으면 빈 값.

    마지막 줄부터 찾는다. 사람이 읽는 글이 앞뒤에 섞이기 때문이다.
    """
    for line in reversed(stdout.splitlines()):
        text = line.strip()
        if not text.startswith(RESULT_PREFIX):
            continue
        try:
            parsed = json.loads(text[len(RESULT_PREFIX) :])
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _count(parsed: Mapping[str, object], key: str) -> int:
    """결과 줄의 건수. 없거나 정수가 아니면 0."""
    value = parsed.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _messages(parsed: Mapping[str, object], key: str) -> tuple[str, ...]:
    """결과 줄의 사유 목록. 없거나 목록이 아니면 빈 값."""
    value = parsed.get(key)
    return tuple(str(one) for one in value) if isinstance(value, list) else ()


def collected_count(stdout: str) -> int | None:
    """그 소스가 몇 건을 가져왔는지. 말하지 않았으면 `None`.

    `None`과 `0`을 가른다 — **"가져온 것이 없다"와 "몇 건인지 모른다"는 다른 사실이다.** 모름을
    0으로 바꾸면 수집 진입점이 그 줄을 내보내지 않게 된 날 **모든 소스가 0건으로 보인다.**

    마지막 줄을 읽는다. 사람이 읽는 글이 앞뒤에 섞이고, 읽기 전용 원장 계정처럼 기동 경고를
    남기는 환경도 있다.
    """
    for line in reversed(stdout.splitlines()):
        text = line.strip()
        if not text.startswith(RESULT_PREFIX):
            continue
        try:
            parsed = json.loads(text[len(RESULT_PREFIX) :])
        except json.JSONDecodeError:
            return None
        common = parsed.get("common")
        return common if isinstance(common, int) and not isinstance(common, bool) else None
    return None


def collect_source(
    spec: ContainerSpec, source: str, *, trace_id: str = "", runner: Runner = run_subprocess
) -> SourceOutcome:
    """소스 하나를 컨테이너 하나로 수집한다.

    실패해도 예외를 던지지 않고 결과로 돌려준다 — 부르는 쪽이 소스별로 성공·실패를 가려 기록할
    수 있어야 하고, 한 소스의 실패가 다음 소스를 막아서는 안 된다.
    """
    result = runner(build_command(spec, *COLLECTOR_ENTRYPOINT, source, trace_id=trace_id))
    parsed = _result_line(result.stdout)
    status = parsed.get("status")
    outcome = SourceOutcome(
        source=source,
        exit_code=result.exit_code,
        collected=collected_count(result.stdout),
        status=status if isinstance(status, str) else None,
        failed_items=_count(parsed, "failed"),
        deferred_items=_count(parsed, "deferred"),
        quality_issues=_messages(parsed, "quality_issues"),
        # 실패한 소스만 출력을 들고 나간다 — 이유는 그 칸의 설명에 있다. 표준 오류를 앞에
        # 두는 이유: 파이썬은 역추적을 그쪽에 쓰고, 그것이 사유의 알맹이다.
        # 길이 상한은 뒤에서 자르므로, 표준 출력이 길면 앞의 역추적이 먼저 사라진다. 그래서 각각
        # 절반까지만 싣는다.
        output=(
            ""
            if result.exit_code == 0
            else "\n".join(
                text[-MAX_FAILURE_OUTPUT // 2 :] for text in (result.stderr, result.stdout)
            ).strip()
        ),
    )
    # 사유를 내보내는 자리를 결과를 아는 쪽에 둔다. 부르는 쪽(배선)에 두면 그 판단이
    # 어느 검사도 받지 않는 자리로 새고, 실제로 그렇게 됐다가 검사기가 잡았다.
    #
    # **성공한 수집의 출력도 내보낸다.** 수집기는 몇 건을 가져왔는지를 그 출력에 적는데, 버리면
    # **0건을 가져온 소스가 성공과 구별되지 않는다.** 실제로 그 상태였다 — 열세 소스 중 둘이
    # 한 건도 가져오지 않았는데 화면이 전부 초록이었고, 이력에도 "완료"만 남았다. 지금 쓰는
    # cron은 두 출력을 모두 로그로 흘려보내 사람이 읽을 수 있었다.
    headline = (
        f"[collect] {source} 완료"
        if outcome.ok
        else f"[collect] {source} 실패 — 종료 코드 {outcome.exit_code}"
    )
    _report(headline, result)
    return outcome


def summarize(outcomes: Sequence[SourceOutcome]) -> dict[str, object]:
    """실행 전체의 요약 — 기록으로 남길 모양.

    실패한 소스 이름을 따로 담는다. 숫자만 남기면 "셋 중 하나가 실패"는 보이지만 **어느 것이**
    실패했는지 보이지 않아, 다시 돌릴 대상을 사람이 찾아야 한다.
    """
    failed = [outcome.source for outcome in outcomes if not outcome.ok]
    out_of_memory = [outcome.source for outcome in outcomes if outcome.out_of_memory]
    # 성공했는데 한 건도 가져오지 않은 소스. **실패가 아니다** — 이유는 `empty_reason`에 있다.
    empty = [outcome.source for outcome in outcomes if outcome.ok and outcome.collected == 0]
    # 일부 항목을 받지 못한 소스. 회차를 실패시키지는 않지만 사람이 볼 수 있어야 한다.
    partial = [outcome.source for outcome in outcomes if outcome.ok and outcome.status == "PARTIAL"]
    return {
        "sources": [outcome.as_record() for outcome in outcomes],
        "total": len(outcomes),
        # 실패한 소스의 출력을 **소스 이름과 함께** 모은다. 판정하는 자리가 이것으로 알림
        # 첨부를 만든다 — 뭉쳐 두면 어느 소스의 글인지 가릴 수 없다.
        "failure_output": {
            outcome.source: outcome.output for outcome in outcomes if not outcome.ok
        },
        "succeeded": len(outcomes) - len(failed),
        "failed_sources": failed,
        "out_of_memory_sources": out_of_memory,
        "empty_sources": empty,
        "partial_sources": partial,
        "quality_issues": {
            outcome.source: list(outcome.quality_issues)
            for outcome in outcomes
            if outcome.quality_issues
        },
    }


def outcome_from_record(record: Mapping[str, object]) -> SourceOutcome:
    """기록된 모양을 결과로 되돌린다.

    작업 사이로 넘어온 값은 타입이 지워진 채 온다. 여기서 확인하지 않고 그냥 변환하면 모양이
    어긋났을 때 **요약이 조용히 틀린 숫자를 말한다** — 예를 들어 종료 코드가 글자로 오면 실패가
    성공으로 세어질 수 있다.
    """
    source = record.get("source")
    exit_code = record.get("exit_code")
    if not isinstance(source, str) or not isinstance(exit_code, int) or isinstance(exit_code, bool):
        raise ValueError(f"수집 결과의 모양이 맞지 않다: {record!r}")
    collected = record.get("collected")
    if collected is not None and (not isinstance(collected, int) or isinstance(collected, bool)):
        # 모양이 어긋난 건수를 모름으로 바꾸지 않는다 — 그러면 경고가 조용히 사라진다.
        raise ValueError(f"수집 결과의 건수가 정수가 아니다: {record!r}")
    status = record.get("status")
    return SourceOutcome(
        source=source,
        exit_code=exit_code,
        collected=collected,
        status=status if isinstance(status, str) else None,
        failed_items=_count(record, "failed_items"),
        deferred_items=_count(record, "deferred_items"),
        quality_issues=_messages(record, "quality_issues"),
        output=output if isinstance(output := record.get("output"), str) else "",
    )


def summarize_records(
    records: Sequence[Mapping[str, object] | None],
    *,
    expected: Sequence[str] = (),
    round_id: str = "",
) -> dict[str, object]:
    """기록된 결과들을 요약으로 바꾼다 — 배선이 직접 변환하지 않게 하는 자리.

    `expected`에 있는데 결과가 없는 소스는 **실패로 센다.** 작업이 시간 제한이나 프로세스 사망으로
    끝나면 결과가 남지 않는다. 그대로 두면 그 소스가 요약에서 사라져 나머지만 보고 회차가 초록이
    된다 — 가장 나쁜 실패가 가장 조용해진다.
    """
    outcomes = [outcome_from_record(record) for record in records if record is not None]
    seen = {outcome.source for outcome in outcomes}
    outcomes += [
        SourceOutcome(source=name, exit_code=NO_RESULT_EXIT_CODE)
        for name in expected
        if name not in seen
    ]
    summary = summarize(outcomes)
    if round_id:
        # 같은 회차를 다시 기록해도 이력이 두 벌 생기지 않게 회차를 식별해 넘긴다.
        summary["round_id"] = round_id
    return summary


def _report(headline: str, result: CommandResult) -> None:
    """컨테이너가 남긴 글을 작업 로그로 내보낸다.

    담아 두기만 하고 내보내지 않으면 "실패했다"만 남고 **왜 실패했는지가 사라진다** — 지금 쓰는
    cron은 두 출력을 모두 로그로 흘려보내 사람이 읽을 수 있었다.

    **둘 다 내보낸다.** 한쪽을 다른 쪽이 있을 때 버리면, 경고 한 줄이 표준 오류에 났다는 이유로
    **몇 건을 가져왔는지가 사라진다.** 수집기는 건수를 표준 출력에 적는다.
    """
    print(headline, file=sys.stderr)
    for stream in (result.stdout, result.stderr):
        tail = stream.strip()
        if tail:
            print(tail, file=sys.stderr)


#: 이력에 남기는 소스별 출력의 길이. 전문은 알림 첨부와 작업 로그에 있다.
MAX_RECORDED_OUTPUT: Final = 2_000

#: 요약을 부호화해 넘긴다는 표시. 받는 쪽은 `scripts/record_pipeline_run.py`다.
ENCODED_SUMMARY_FLAG: Final = "--encoded"


def encode_summary(summary: Mapping[str, object]) -> str:
    """요약을 명령 인자로 안전하게 보낼 글자로 바꾼다.

    실패한 소스의 출력에는 어떤 글자든 올 수 있다. JSON 그대로 보내면 주소의 `&` 하나를 원격
    울타리가 거절해, **소스가 실패한 회차일수록** 기록과 판정이 함께 사라진다. 인자 하나의 길이에도
    상한이 있으므로(리눅스 128KB) 출력의 꼬리만 남기고 압축한다.
    """
    slim = {key: value for key, value in summary.items() if key != "failure_output"}
    rows = summary.get("sources")
    if isinstance(rows, list):
        slim["sources"] = [
            {**row, "output": str(row.get("output") or "")[-MAX_RECORDED_OUTPUT:]}
            if isinstance(row, dict)
            else row
            for row in rows
        ]
    packed = zlib.compress(json.dumps(slim, ensure_ascii=False).encode("utf-8"))
    return base64.b64encode(packed).decode("ascii")


def audit_posters(spec: ContainerSpec, *, trace_id: str, runner: Runner = run_subprocess) -> None:
    """보충 후 별도 컨테이너에서 교차 판독한다."""
    result = runner(build_command(spec, "python", "-m", "scripts.audit_posters", trace_id=trace_id))
    _report(f"[ocr-review] trace={sanitize(trace_id)} exit={result.exit_code}", result)
    if result.exit_code:
        raise RuntimeError("포스터 교차 판독 실패")


def retry_posters(spec: ContainerSpec, *, trace_id: str, runner: Runner = run_subprocess) -> None:
    """누락된 포스터 본문만 별도 수집 컨테이너에서 보충한다."""
    result = runner(build_command(spec, "python", "-m", "scripts.retry_posters", trace_id=trace_id))
    _report(f"[ocr] trace={sanitize(trace_id)} exit={result.exit_code}", result)
    if result.exit_code:
        raise RuntimeError("포스터 보충 실패")


def refresh_activity_cache(
    spec: ContainerSpec, *, matrix: str = "", trace_id: str, runner: Runner = run_subprocess
) -> None:
    """수집 기계의 내부망에서만 공개 캐시를 갱신한다."""
    result = runner(
        build_command(
            replace(
                spec,
                network="taco-cache",
                overrides=((*spec.overrides, ("ACTIVITY_REDIS_URL", "redis://taco-redis:6379/0"))),
            ),
            "python",
            "-m",
            "scripts.refresh_activity_cache",
            *([f"--matrix={matrix}"] if matrix else []),
            trace_id=trace_id,
        )
    )
    _report(f"[cache] trace={sanitize(trace_id)} exit={result.exit_code}", result)
    if result.exit_code:
        raise RuntimeError("공개 공고 캐시 갱신 실패")


def record_summary(
    spec: ContainerSpec, summary: dict[str, object], *, runner: Runner = run_subprocess
) -> CommandResult:
    """요약을 이력에 남기는 일을 컨테이너 안에서 실행한다.

    기록 실패로 **수집 결과를 버리지는 않지만, 조용히 넘기지도 않는다.** 예외를 올리면 이미 끝난
    수집이 실패로 기록되고, 아무 말도 하지 않으면 저장소가 죽어 있어도 아무도 모른다.
    """
    result = runner(
        build_command(
            spec,
            "python",
            RECORD_ENTRYPOINT,
            ENCODED_SUMMARY_FLAG,
            encode_summary(summary),
        )
    )
    # **성공해도 내보낸다.** 버리면 몇 건을 남겼는지가 사라지고, "이력을 남겼다"만 남는다 —
    # 0건을 가져온 소스가 성공과 구별되지 않게 만든 바로 그 실수다.
    headline = (
        "[record] 이력을 남겼다"
        if result.exit_code == 0
        else f"[record] 이력을 남기지 못했다 — 종료 코드 {result.exit_code}"
    )
    _report(headline, result)
    return result


def empty_reason(summary: Mapping[str, object]) -> str:
    """경고로 남길 이유. 실패는 아니지만 사람이 알아야 하는 것.

    한 건도 가져오지 않은 소스를 **빨간불로 바꾸지 않는다** — 새 공고가 없는 회차는 정상이므로
    매일 실패가 오게 되고, 그러면 사람이 알림을 무시해 감시가 없는 것과 같아진다. 이어지는
    0건은 밖에서 도는 소스별 신선도 검사가 잡는다.

    그래도 회차에 남긴다: 한 회차의 0건은 정상이지만 그것이 이어지면 그 소스는 멈춘 것이고,
    적어 두지 않으면 그 구별을 할 자료가 남지 않는다.
    """
    empty = summary.get("empty_sources")
    if isinstance(empty, list) and empty:
        names = ", ".join(str(name) for name in empty)
        return f"한 건도 가져오지 않은 소스 {len(empty)}개: {names}"
    return ""


def partial_reason(summary: Mapping[str, object]) -> str:
    """경고로 남길 이유 — 일부 항목을 받지 못한 소스.

    빨간불로 바꾸지 않는다. 받은 항목은 정상 저장됐고, 받지 못한 항목은 실패 기록에 남아 있다.
    전부 받지 못한 소스는 진입점이 실패로 끝내므로 여기가 아니라 `failure_reason`이 잡는다.
    """
    partial = summary.get("partial_sources")
    if isinstance(partial, list) and partial:
        names = ", ".join(str(name) for name in partial)
        return f"일부 항목을 받지 못한 소스 {len(partial)}개: {names}"
    return ""


def quality_reason(summary: Mapping[str, object]) -> str:
    """수집은 성공했지만 저장한 데이터가 기준에 미달한 이유. 없으면 빈 문자열.

    경고로 남기지 않고 실패로 다룬다. 최소 비율은 실제 비율보다 낮게 정해 두었으므로
    (`src/core/services/collection/field_contract.py`) 미달은 원천 구조가 바뀌었다는 뜻이고, 고칠
    때까지 매 회차 빈 값이 저장된다.
    """
    issues = summary.get("quality_issues")
    if not isinstance(issues, Mapping) or not issues:
        return ""
    return "; ".join(
        f"{source}: {', '.join(str(one) for one in found)}" for source, found in issues.items()
    )


def warning_reasons(summary: Mapping[str, object]) -> list[str]:
    """회차를 실패시키지는 않지만 작업 로그에 남길 이유들. 없으면 빈 목록."""
    return [reason for reason in (empty_reason(summary), partial_reason(summary)) if reason]


def record_failure_reason(summary: Mapping[str, object]) -> str:
    """이력을 남기지 못한 이유. 없으면 빈 문자열.

    **이것이 빨간불이 되어야 한다.** 기록이 실패해도 수집은 이미 끝났으므로 다른 어느 수치도
    달라지지 않는다 — 저장소가 죽은 날 이력에 아무것도 남지 않는데 회차는 초록이고, 대시보드는
    낡은 값을 보여 준다. 그 상태는 수집이 멈춘 것과 화면에서 구별되지 않는다.
    """
    code = summary.get("record_exit_code")
    if isinstance(code, int) and code:
        return f"이력을 남기지 못했다(종료 코드 {code}) — 대시보드가 낡은 값을 보여 준다"
    return ""


def failure_reason(summary: dict[str, object]) -> str | None:
    """이 회차가 실패인 이유. 성공이면 `None`.

    판정을 여기 두는 이유: 배선이 판단하면 그 판단은 타입 검사도 커버리지도 받지 못한다.

    소스를 한 건도 돌리지 못한 회차를 **성공으로 보지 않는다** — 그렇게 두면 소스 목록을 얻지
    못했거나 이미지가 깨진 날에도 화면이 초록이다. 실제로 그 상태였다.
    """
    total = summary.get("total")
    if not isinstance(total, int) or total <= 0:
        return "수집한 소스가 없다 — 소스 목록을 얻지 못했거나 이미지·환경파일이 잘못됐다"
    failed = summary.get("failed_sources")
    if isinstance(failed, list) and failed:
        return f"실패한 소스가 있다: {', '.join(str(name) for name in failed)}"
    return None


#: 보고 요약에 실을 꼬리 줄 수. 상자는 좁으므로 **마지막 몇 줄**만 — 원인은 보통 끝에 있다.
REPORT_TAIL_LINES: Final = 4


def round_failure_report(
    records: Sequence[Mapping[str, object]],
    *,
    what: str,
    filename: str = "round-output.txt",
    context: tuple[str, ...] = (),
) -> IncidentReport | None:
    """회차가 남긴 **출력 전문**을 알림에 실을 수 있는 보고로 바꾼다. 실패가 없으면 `None`.

    ## 왜 사유 한 줄로는 부족한가

    판정이 보내는 사유는 "무엇이 실패했는가"만 말한다("골든셋 생성 실패", "RAG 증거 수집 실패").
    **왜**는 그 기계에서 터진 역추적과 실행 출력에 있고, 그것이 붙지 않으면 알림을 받은 사람이
    기계에 접속해 로그를 뒤져야 한다. 접속할 수 없는 시간대에는 그냥 다음 날로 넘어간다.

    수집 회차는 이 전문을 이미 싣고 있었다(`collection_failure_report`). 나머지 회차 여덟은
    사유 한 줄만 보냈다 — 같은 알림 체계인데 **어느 회차의 알림은 쓸모가 있고 어느 회차의
    알림은 없는** 상태였다. 이 함수는 그 비대칭을 없앤다.

    ## 왜 요약과 전문을 가르는가

    받는 쪽의 상자는 좁다. 전문을 상자에 밀어 넣으면 잘려 나가고, 잘린 자리가 보통 원인이
    있는 끝부분이다. 그래서 전문은 **파일로** 보내고 상자에는 마지막 몇 줄만 둔다.
    """
    broken = [one for one in records if int(str(one.get("exit_code", 0) or 0)) != 0]
    if not broken:
        return None
    sections: list[str] = list(context)
    lines: list[str] = []
    for index, one in enumerate(broken, start=1):
        exit_code = int(str(one.get("exit_code", 0) or 0))
        name = str(one.get("stage") or one.get("pipeline") or one.get("variant") or f"{index}")
        body = str(one.get("output", "")).strip()
        sections += [
            "",
            f"=== {what} · {name} · 종료 코드 {exit_code} ===",
            body or "(그 회차가 남긴 출력이 없다 — 아무 말도 하지 않고 끝났다)",
        ]
        tail = [line for line in body.splitlines() if line.strip()][-REPORT_TAIL_LINES:]
        lines.append(f"· {name}(종료 {exit_code})")
        lines += [f"  {redact(line)}"[:MAX_SUMMARY_LINE] for line in tail] or ["  출력 없음"]
    return IncidentReport(
        summary=lines,
        full=redact("\n".join(sections))[:MAX_FULL_TEXT],
        signature=f"RoundFailure:{what}:{'+'.join(str(one.get('exit_code')) for one in broken)}"[
            :120
        ],
        # 이름을 `what`에서 만들지 않는 이유: 그 글은 한국어이고, 받는 쪽에서 내려받아 여는
        # **파일 이름**이다. 한글과 공백이 섞인 이름은 받는 쪽과 운영체제에 따라 깨진다.
        filename=filename,
        context=context,
    )


def collection_failure_report(
    summary: dict[str, object], *, context: tuple[str, ...] = ()
) -> IncidentReport | None:
    """실패한 소스들의 출력을 **알림에 실을 수 있는 보고**로 바꾼다. 실패가 없으면 `None`.

    ## 왜 배선이 아니라 여기인가

    이 변환은 요약의 모양을 알아야 한다(어느 칸에 어느 소스의 출력이 들어 있는지). 배선에 두면
    그 판단이 타입 검사도 커버리지도 받지 않는 자리로 새고, 이 저장소는 그렇게 샌 판단을 이미
    검사기로 걷어낸 적이 있다.

    소스가 여럿 실패하면 **하나의 보고에 소스별로 나눠 담는다.** 소스마다 알림을 보내면 열세
    소스가 함께 죽는 날 알림이 열세 개가 되고, 그때가 바로 채널이 읽히지 않는 순간이다.
    """
    outputs = summary.get("failure_output")
    failed = summary.get("failed_sources")
    if not isinstance(failed, list) or not failed:
        return None
    collected = outputs if isinstance(outputs, dict) else {}
    sections: list[str] = list(context)
    for name in failed:
        body = collected.get(name)
        sections += [
            "",
            f"=== {name} ===",
            str(body).strip() if body else "(그 소스가 남긴 출력이 없다 — 결과 없이 끝났다)",
        ]
    lines = [f"실패한 소스: {', '.join(str(name) for name in failed)}"]
    for name in failed:
        tail = [line for line in str(collected.get(name, "")).splitlines() if line.strip()]
        lines.append(f"· {name}: {redact(tail[-1]) if tail else '출력 없음'}"[:MAX_SUMMARY_LINE])
    return IncidentReport(
        summary=lines,
        full=redact("\n".join(sections))[:MAX_FULL_TEXT],
        signature=f"CollectionFailure:{'+'.join(sorted(str(name) for name in failed))}"[:120],
        filename="collection-output.txt",
        context=context,
    )
