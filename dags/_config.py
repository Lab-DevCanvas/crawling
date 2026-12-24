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

from scripts.orchestration.cron_monitor import CronTarget
from scripts.orchestration.error_events import ErrorEvents
from scripts.orchestration.notifications import LinkBases, WebhookTarget
from scripts.orchestration.overrides import parse as parse_overrides

#: 이 파일은 `<저장소>/dags/`에 있다.
REPO_ROOT: Final = Path(__file__).resolve().parents[1]


def _env(name: str, default: str) -> str:
    return os.environ.get(name, "").strip() or default


#: 회차 상한을 작업 제한 시간보다 늘리는 폭. 앞뒤 준비 작업이 돌 시간이다.
ROUND_MARGIN: Final = timedelta(minutes=15)
CACHE_REFRESH_RETRIES: Final = 1

#: 컨테이너 시간 제한을 작업 제한 시간보다 앞당기는 폭(초).
CONTAINER_TIME_LIMIT_MARGIN_SECONDS: Final = 60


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
    #: 회차 전체를 끊는 시간. 회차를 겹치지 않으므로(`max_active_runs=1`) 끝나지 않는 회차 하나가
    #: 이후 예정을 전부 막는다. 작업별 제한 시간은 작업 프로세스 안에서 돌아 그 프로세스가 죽으면
    #: 함께 사라지지만(2026-10-31 실제 발생), 이 상한은 스케줄러가 재므로 그 경우에도 살아 있다.
    #: 다음 예정(6시간 뒤)보다 짧게 둔다.
    round_timeout: timedelta
    #: 수집 컨테이너가 떠야 하는 기계. **비어 있으면 오케스트레이터 자신의 기계**다.
    #:
    #: 왜 값으로 두는가: 수집을 어느 기계에서 돌릴지는 **아직 정해지지 않았다**(기계를 합칠지
    #: 논의 중이다). 값으로 두면 그 결정이 **코드 변경이 아니라 설정 변경**이 된다. 색인 쪽은
    #: 처음부터 그랬고 수집만 이 기계에 매여 있었다 — 그 비대칭이 결정을 코드 작업으로 만들었다.
    project: str
    zone: str
    vm_name: str
    #: 이 회차에만 덮어 쓸 값들 — `NAME=VALUE` 를 쉼표로 잇는다.
    #:
    #: 바탕값은 **서버가 비밀값 저장소에서 받아 반영한다.** 오케스트레이터는 그 값을 들고 있지
    #: 않고, 들고 있으면 그 기계 디스크에 비밀이 남는다. 그래서 여기서는 조합을 갈아끼우는 데
    #: 필요한 몇 개만 덮는다 — 덮어도 되는 이름과 그 이유는
    #: `scripts/orchestration/overrides.py`가 소유하고, 그 밖의 이름은 **거절된다.**
    overrides: tuple[tuple[str, str], ...]

    @property
    def container_time_limit_seconds(self) -> int:
        """컨테이너가 스스로 끝낼 시간. 작업 제한 시간보다 먼저 끝나 결과를 돌려줄 수 있게 한다."""
        return max(
            int(self.source_timeout.total_seconds()) - CONTAINER_TIME_LIMIT_MARGIN_SECONDS, 1
        )

    @classmethod
    def from_environment(cls) -> CollectionConfig:
        """환경에서 읽고, 없으면 기본값을 쓴다."""
        return cls(
            image=_env("COLLECTOR_IMAGE", "taco-infocroll-api"),
            memory_limit=_env("COLLECTOR_MEMORY_LIMIT", "400m"),
            env_file=_env("COLLECTOR_ENV_FILE", str(REPO_ROOT / ".env")),
            max_concurrent_sources=int(_env("COLLECTOR_MAX_CONCURRENT_SOURCES", "1")),
            source_timeout=timedelta(minutes=int(_env("COLLECTOR_SOURCE_TIMEOUT_MINUTES", "30"))),
            round_timeout=timedelta(minutes=int(_env("COLLECTOR_ROUND_TIMEOUT_MINUTES", "300"))),
            # 기본값을 비워 두는 이유: 이 모듈은 **어느 기계인지 모른다.** 비면 오케스트레이터
            # 자신의 기계에서 돌린다는 뜻이고, 그 기계에는 수집 이미지가 없으므로 회차가
            # 실패한다 — 그래서 배포가 그 셋을 채워 보낸다(docs/airflow-operations.md).
            # 여기에 기계 이름을 적지 않는 이유: 이 파일은 환경값의 진입점이지 배포 대상의
            # 목록이 아니다. 적어 두면 기계를 옮길 때 코드 변경이 된다.
            project=_env("COLLECTOR_GCP_PROJECT", ""),
            zone=_env("COLLECTOR_GCP_ZONE", ""),
            vm_name=_env("COLLECTOR_VM_NAME", ""),
            overrides=parse_overrides(_env("COLLECTOR_OVERRIDES", "")),
        )


#: 준비 상태 보고에서 정제가 쓰는 기능의 이름.
#:
#: **전부를 보는 판정을 관문에 쓰면 정제와 무관한 기능이 꺼져 있어도 정제가 막힌다** — 실제로
#: 그랬다. 알림 주소를 넣지 않은 것은 지금의 정상인데 그 때문에 정제가 영원히 돌지 않았다.
#: 이름은 `src/shared/config/readiness.py`가 소유하고, 어긋나면 그 CLI가 종료 코드 2로 거절한다.
REFINEMENT_FEATURE: Final = "데이터 정제 배치"


@dataclass(frozen=True)
class RefinementConfig:
    """정제 DAG가 쓰는 값 전부.

    메모리 상한이 수집보다 큰 이유: 정제는 소스별로 나뉘지 않고 한 회차가 여러 공고를 들고
    돈다. 그래도 상한을 두는 이유는 수집과 같다 — 상한이 없으면 기계 전체 메모리를 먹는다.
    """

    image: str
    memory_limit: str
    env_file: str
    #: 정제 배치의 진입점.
    entrypoint: tuple[str, ...]
    #: 돌릴 수 있는 상태인지 먼저 보는 진입점. 공급자 키가 없으면 0이 아닌 코드로 끝난다.
    readiness_entrypoint: tuple[str, ...]
    timeout: timedelta

    @classmethod
    def from_environment(cls) -> RefinementConfig:
        return cls(
            image=_env("REFINEMENT_IMAGE", "taco-infocroll-api"),
            memory_limit=_env("REFINEMENT_MEMORY_LIMIT", "700m"),
            env_file=_env("REFINEMENT_ENV_FILE", str(REPO_ROOT / ".env")),
            entrypoint=("python", "scripts/run_refinement.py"),
            readiness_entrypoint=(
                "python",
                "scripts/check_env_readiness.py",
                "--feature",
                REFINEMENT_FEATURE,
            ),
            timeout=timedelta(minutes=int(_env("REFINEMENT_TIMEOUT_MINUTES", "120"))),
        )


#: 평가 계열이 쓰는 이미지 이름. **색인 기계에 있는 이름이어야 한다.**
#:
#: 수집 쪽 이름(`taco-infocroll-api`)을 그대로 두면 안 된다 — 그 이름의 이미지는 수집 기계에만
#: 있고, 평가는 벡터 저장소가 있는 색인 기계에서 돈다. 거기 있는 것은 같은 저장소로 만든
#: `taco-rag-pilot`이다. 틀린 이름을 두면 회차가 "이미지를 찾을 수 없다"로 끝나는데, 그 말은
#: 이미지를 만들라고 가리키지 **기계가 틀렸다고 말하지 않는다.**
#:
#: 네 설정이 이 상수를 함께 쓰는 이유: 이름을 네 번 적으면 기계를 옮기는 날 한 곳이 남는다.
#: 태그(`:local`)를 **반드시 붙인다.** 빼면 도커가 `:latest`로 읽고, 그 태그는 그 기계에
#: 없으므로 바깥 등록소에서 받아오려 들다 `pull access denied`로 끝난다 — 그 말은 등록소
#: 권한 문제로 읽히지 **태그를 빠뜨렸다고 말하지 않는다.** `:local`이 그 기계가 "지금 쓰는
#: 판"에 붙여 두는 이름이고, 되돌리기도 그 이름을 옮기는 일로 한다
#: (`scripts/gcp_deploy_rag.sh`).
EVALUATION_IMAGE_NAME: Final = "taco-rag-pilot:local"

#: 컨테이너 안에서 평가가 파일을 남기는 자리. 이미지의 작업 폴더가 `/app`이고 진입점들이
#: `evaluation/...`을 **상대 경로**로 쓰므로, 붙이는 자리는 그 아래여야 한다.
EVALUATION_MOUNT_POINT: Final = "/app/evaluation"


@dataclass(frozen=True)
class RoundMachine:
    """회차 컨테이너가 **어디서 무엇을 읽고 어디에 남기는가.**

    평가 계열 네 회차(조합 비교·파이프라인 평가·골든셋 생성·증거 수집)가 이것을 공유한다.
    같은 값을 네 번 적지 않는 이유: 기계를 옮기는 날 **세 곳만 고쳐지고 한 곳이 남는다.**
    남은 한 곳은 멈춘 회차라 아무도 모르고, 누르는 날에야 드러난다.

    ## 왜 벡터 저장소가 있는 기계인가

    평가는 **실제 검색을 돌려** 증거를 만든다. 그 검색은 벡터 저장소에 닿아야 하고, 그 저장소는
    색인 기계에 있다. 원장(MongoDB)은 원격이라 어느 기계에서도 닿으므로 기준이 되지 않는다.

    ## 왜 기계 수준 환경파일인가

    오케스트레이터는 그 기계에 **다른 신원으로** 들어온다. 배포가 사용자 홈에 둔 파일(600)은
    그 신원으로 읽히지 않는다 — 수집이 같은 이유로 멈춘 적이 있고, 그래서 수집은
    `/etc/taco/collector.env`를 쓴다. 평가도 같은 방식을 따른다.
    """

    project: str
    zone: str
    vm_name: str
    #: 그 기계에서 **오케스트레이터의 신원으로 읽을 수 있는** 환경파일.
    env_file: str
    #: 회차를 넘어 남아야 하는 파일을 두는 그 기계의 폴더. 단계마다 컨테이너가 달라서, 증거를
    #: 쓴 쪽과 재는 쪽이 같은 파일을 봐야 한다 — 붙이지 않으면 `--rm`과 함께 사라진다.
    state_dir: str
    #: 그 기계에서 도커를 `sudo`로 불러야 하는가. 색인 기계가 그렇다 — 색인 회차가 이미 그렇게
    #: 부르고, 그 이유는 `scripts/orchestration/indexing.py` 머리말이 갖는다.
    sudo: bool
    #: 붙을 도커 네트워크. 벡터 저장소와 원장이 그 묶음의 네트워크 안에 있고, 그 안에서는
    #: 서비스 이름으로 서로를 부른다 — 밖에서 혼자 뜨면 검색이 전부 실패한다.
    network: str

    @classmethod
    def for_evaluation(cls) -> RoundMachine:
        return cls(
            # 색인 기계의 좌표를 물려받는다 — 벡터 저장소가 그 기계에 있다.
            project=_env("EVALUATION_GCP_PROJECT", _env("INDEX_GCP_PROJECT", "taco-infocrawling")),
            zone=_env("EVALUATION_GCP_ZONE", _env("INDEX_GCP_ZONE", "us-central1-a")),
            vm_name=_env("EVALUATION_VM_NAME", _env("INDEX_VM_NAME", "taco-rag-pilot-vm")),
            env_file=_env("EVALUATION_ENV_FILE", "/etc/taco/evaluation.env"),
            state_dir=_env("EVALUATION_STATE_DIR", "/opt/taco/evaluation"),
            sudo=_env("EVALUATION_SUDO", "true").strip().lower() != "false",
            network=_env("EVALUATION_NETWORK", "taco-rag-pilot_default"),
        )

    @property
    def mounts(self) -> tuple[tuple[str, str], ...]:
        return ((self.state_dir, EVALUATION_MOUNT_POINT),)


@dataclass(frozen=True)
class EvaluationConfig:
    """평가 DAG가 쓰는 값 전부.

    비교할 변형 이름을 환경에서 받는 이유: 운영 조합은 고정이지만 **견줄 상대는 그때그때
    다르다.** 코드에 박으면 다른 조합을 시험할 때마다 코드 변경이 된다.
    """

    image: str
    memory_limit: str
    env_file: str
    #: 이 회차가 도는 기계와 남기는 자리. 넷이 같은 것을 공유한다(`RoundMachine` 참고).
    machine: RoundMachine
    #: 비교할 변형 이름 둘 이상.
    variants: tuple[str, ...]
    #: 결과에 담아 둘 출력 길이 상한. 작업 사이로 넘어가는 값이라 끝없이 키울 수 없다.
    kept_output: int
    timeout: timedelta

    @classmethod
    def from_environment(cls) -> EvaluationConfig:
        names = _env("EVALUATION_VARIANTS", "baseline,keyword-only")
        machine = RoundMachine.for_evaluation()
        return cls(
            image=_env("EVALUATION_IMAGE", EVALUATION_IMAGE_NAME),
            memory_limit=_env("EVALUATION_MEMORY_LIMIT", "700m"),
            env_file=machine.env_file,
            machine=machine,
            variants=tuple(name.strip() for name in names.split(",") if name.strip()),
            kept_output=int(_env("EVALUATION_KEPT_OUTPUT", "4000")),
            timeout=timedelta(minutes=int(_env("EVALUATION_TIMEOUT_MINUTES", "60"))),
        )


@dataclass(frozen=True)
class PipelineEvaluationConfig:
    """파이프라인 평가 DAG가 쓰는 값 전부.

    변형 비교(`EvaluationConfig`)와 값을 나누는 이유: 둘은 이미지만 같고 제한 시간·증거 위치가
    다르다. 하나로 합치면 한쪽을 조일 때 다른 쪽이 함께 바뀐다.
    """

    image: str
    memory_limit: str
    env_file: str
    #: 이 회차가 도는 기계와 남기는 자리. 넷이 같은 것을 공유한다(`RoundMachine` 참고).
    machine: RoundMachine
    #: 컨테이너 안에서 증거 파일이 놓이는 폴더. 파일 이름은 `<파이프라인>.json`이다.
    #:
    #: 증거를 모으는 일은 이 DAG의 몫이 아니다 — 모으는 쪽이 이 폴더에 둔다
    #: (`scripts/evaluate_pipelines.py` 머리말).
    observations_dir: str
    #: 결과에 담아 둘 출력 길이 상한. 작업 사이로 넘어가는 값이라 끝없이 키울 수 없다.
    kept_output: int
    #: 파이프라인 **하나**의 제한 시간.
    timeout: timedelta
    #: 회차 전체를 끊는 시간. 파이프라인이 순차로 돌므로 `timeout`에 파이프라인 수를 곱한 것보다
    #: 크게 둔다. 끝나지 않는 회차가 다음 회차를 막지 않게 스케줄러가 재는 상한이다.
    round_timeout: timedelta

    @classmethod
    def from_environment(cls) -> PipelineEvaluationConfig:
        machine = RoundMachine.for_evaluation()
        return cls(
            image=_env("PIPELINE_EVALUATION_IMAGE", EVALUATION_IMAGE_NAME),
            memory_limit=_env("PIPELINE_EVALUATION_MEMORY_LIMIT", "700m"),
            env_file=machine.env_file,
            machine=machine,
            observations_dir=_env(
                "PIPELINE_EVALUATION_OBSERVATIONS_DIR", "evaluation/observations"
            ),
            kept_output=int(_env("PIPELINE_EVALUATION_KEPT_OUTPUT", "4000")),
            timeout=timedelta(minutes=int(_env("PIPELINE_EVALUATION_TIMEOUT_MINUTES", "30"))),
            round_timeout=timedelta(
                minutes=int(_env("PIPELINE_EVALUATION_ROUND_TIMEOUT_MINUTES", "150"))
            ),
        )


@dataclass(frozen=True)
class GoldenSetConfig:
    """골든셋 생성 DAG가 쓰는 값 전부.

    평가 설정과 값을 나누는 이유는 `PipelineEvaluationConfig`의 머리말과 같다 — 이미지만 같고
    제한 시간이 다르다. 생성은 질문당 후보 수만큼 공급자를 부르므로 **가장 오래 걸린다.**
    """

    image: str
    memory_limit: str
    env_file: str
    #: 이 회차가 도는 기계와 남기는 자리. 넷이 같은 것을 공유한다(`RoundMachine` 참고).
    machine: RoundMachine
    #: 질문당 후보 상한. 호출이 비용이라 낮게 둔다 — 올리는 것은 사람이 그 회차에서 결정한다.
    candidates: int
    kept_output: int
    #: 회차 전체를 끊는 시간.
    timeout: timedelta

    @classmethod
    def from_environment(cls) -> GoldenSetConfig:
        machine = RoundMachine.for_evaluation()
        return cls(
            image=_env("GOLDEN_SET_IMAGE", EVALUATION_IMAGE_NAME),
            memory_limit=_env("GOLDEN_SET_MEMORY_LIMIT", "700m"),
            env_file=machine.env_file,
            machine=machine,
            candidates=int(_env("GOLDEN_SET_CANDIDATES", "12")),
            kept_output=int(_env("GOLDEN_SET_KEPT_OUTPUT", "4000")),
            timeout=timedelta(minutes=int(_env("GOLDEN_SET_TIMEOUT_MINUTES", "180"))),
        )


@dataclass(frozen=True)
class RagEvidenceConfig:
    """RAG 증거 수집 DAG가 쓰는 값 전부.

    생성 설정과 가르는 이유: 수집은 질문당 검색 한 번이라 생성보다 훨씬 짧다. 합치면 한쪽을
    조일 때 다른 쪽이 함께 바뀐다.
    """

    image: str
    memory_limit: str
    env_file: str
    #: 이 회차가 도는 기계와 남기는 자리. 넷이 같은 것을 공유한다(`RoundMachine` 참고).
    machine: RoundMachine
    kept_output: int
    timeout: timedelta

    @classmethod
    def from_environment(cls) -> RagEvidenceConfig:
        machine = RoundMachine.for_evaluation()
        return cls(
            image=_env("RAG_EVIDENCE_IMAGE", EVALUATION_IMAGE_NAME),
            memory_limit=_env("RAG_EVIDENCE_MEMORY_LIMIT", "700m"),
            env_file=machine.env_file,
            machine=machine,
            kept_output=int(_env("RAG_EVIDENCE_KEPT_OUTPUT", "4000")),
            timeout=timedelta(minutes=int(_env("RAG_EVIDENCE_TIMEOUT_MINUTES", "60"))),
        )


@dataclass(frozen=True)
class MarketingConfig:
    """마케팅 DAG가 쓰는 값 전부 — **깨우는 데 필요한 것만.**

    기계 이름·이미지·환경파일이 여기 없는 이유: 이 DAG는 회차를 돌리지 않는다. n8n이 돌리고,
    그 명령은 `deploy/n8n/run-round.sh`가 소유한다(그 값들은 그 파일의 기본값이다). 쓰지 않는
    값을 여기 두었던 대가가 실제로 있었다 — 문서가 일곱 개의 환경변수를 "바꾸면 듣는다"고
    적고 있었고, 바꿔도 아무 일도 일어나지 않았다.

    창(`lookback_days`)을 값으로 두는 이유: 수집이 며칠 밀린 날 창이 좁으면 **쓸 공고를 하나도
    찾지 못한다.** 실제로 서버가 멈춰 있던 날 그렇게 비었다. 회차를 고치지 않고 창만 넓힐 수
    있어야 한다.
    """

    lookback_days: int
    #: 깨운 뒤 발행 회차의 결과를 기다리는 시간. 회차 하나의 상한(25분,
    #: `deploy/n8n/run-round.sh`)보다 길어야 한다.
    timeout: timedelta

    #: n8n의 발행 워크플로를 깨우는 주소. **비면 깨울 수 없다** — 그 사실을 작업이 말한다.
    #:
    #: 발행을 n8n이 돌리는 이유: 글 몇 편을 올리는 일은 가볍고, 그 가벼운 일에 오케스트레이터
    #: 워커 자리를 쥐게 하면 같은 자산으로 깨어난 색인 회차가 그 뒤에서 밀린다.
    n8n_webhook_url: str
    #: 그 주소를 아는 것만으로 발행이 돌지 않게 하는 머리말 값.
    n8n_webhook_secret: str

    @classmethod
    def from_environment(cls) -> MarketingConfig:
        return cls(
            lookback_days=int(_env("MARKETING_LOOKBACK_DAYS", "3")),
            # 브레이크(`MARKETING_DRY_RUN`)를 **여기서 읽지 않는다.** 읽으면 그 값이 이 기계의
            # 환경에 사는 셈이 되어, 브레이크를 푸는 일이 오케스트레이터 재시작을 요구한다.
            # 회차 컨테이너는 회차마다 새로 뜨므로 그쪽이 자기 환경에서 읽는다
            # (`Settings.marketing_dry_run`) — 비밀값 저장소의 값이 다음 회차부터 그대로 듣는다.
            timeout=timedelta(minutes=int(_env("MARKETING_TIMEOUT_MINUTES", "35"))),
            n8n_webhook_url=_env("N8N_MARKETING_WEBHOOK_URL", ""),
            n8n_webhook_secret=_env("N8N_WEBHOOK_SECRET", ""),
        )


@dataclass(frozen=True)
class CronMonitorConfig:
    """정해진 시각의 회차가 **돌았는지** 바깥 감시에 알릴 곳(`scripts/orchestration/cron_monitor.py`).

    오류 추적과 같은 주소(DSN)를 쓴다 — 감시가 같은 프로젝트에 붙어야 오류와 한 화면에서 보인다.
    비면 꺼진다.
    """

    dsn: str
    environment: str

    @classmethod
    def from_environment(cls) -> CronMonitorConfig:
        return cls(
            dsn=_env("SENTRY_DSN", ""),
            environment=_env("API_ENV", "production") or "production",
        )

    def target(self) -> CronTarget:
        return CronTarget(dsn=self.dsn, environment=self.environment)


@dataclass(frozen=True)
class NotificationConfig:
    """실패를 보낼 곳.

    주소가 비면 알림이 꺼진다 — 주소를 넣지 않은 환경에서 매번 실패가 쌓이는 쪽이 더 나쁘다.
    꺼진 것과 보낸 것의 구별은 보내는 쪽이 값으로 돌려준다
    (`scripts/orchestration/notifications.py`).
    """

    webhook_url: str
    #: 알림마다 붙는 찾아갈 자리의 뿌리 주소(오케스트레이터 화면·n8n 화면·저장소).
    airflow_base_url: str = ""
    n8n_base_url: str = ""
    repo_base_url: str = ""
    #: 실패 알림을 오류 추적의 사건으로도 남길 곳. 비면 남기지 않는다.
    sentry_dsn: str = ""
    sentry_org_slug: str = ""
    api_env: str = "production"
    #: 배포된 커밋. 사건이 어느 판에서 났는지 말한다. 배포 스크립트가 넣는다.
    build_revision: str = ""

    @classmethod
    def from_environment(cls) -> NotificationConfig:
        return cls(
            webhook_url=_env("FAILURE_WEBHOOK_URL", ""),
            airflow_base_url=_env("AIRFLOW_BASE_URL", ""),
            n8n_base_url=_env("N8N_BASE_URL", ""),
            repo_base_url=_env("REPO_BASE_URL", ""),
            sentry_dsn=_env("SENTRY_DSN", ""),
            sentry_org_slug=_env("SENTRY_ORG_SLUG", ""),
            api_env=_env("API_ENV", "production"),
            build_revision=_env("BUILD_REVISION", ""),
        )

    def target(self) -> WebhookTarget:
        """보낼 곳 — 뿌리 주소까지 실은 채로. DAG는 이것 하나로 알림 대상을 만든다."""
        return WebhookTarget(
            url=self.webhook_url,
            bases=LinkBases(
                airflow=self.airflow_base_url, n8n=self.n8n_base_url, repo=self.repo_base_url
            ),
            errors=ErrorEvents.of(self),
        )


@dataclass(frozen=True)
class IndexConfig:
    """색인 DAG가 쓰는 값 전부.

    수집과 달리 **다른 기계에서** 돌아야 한다(`scripts/orchestration/indexing.py` 머리말).
    그 기계의 이름·구역·배포 디렉터리가 전부 기계에 매달린 값이라 여기서 읽는다.
    """

    project: str
    zone: str
    vm_name: str
    #: 그 기계에서 컨테이너 묶음이 사는 디렉터리.
    #:
    #: **절대 경로다.** 처음에는 `~`로 적었는데, 원격 접속은 부르는 쪽의 신원에서 파생된
    #: 사용자로 들어가므로 `~`가 배포 스크립트가 쓰는 집 디렉터리와 **다를 수 있다.**
    #:
    #: 그 글만으로는 부족했다 — 이 디렉터리는 **다른 사용자의 집 아래**에 있고 그 부모가
    #: 접속 신원에게 닫혀 있다. 그래서 절대 경로를 적어도 비특권 셸은 그 자리에 들어갈 수
    #: 없고, 실제로 색인 회차 아홉 번이 전부 `cd: Permission denied` 하나로 끝났다. 지금은
    #: 작업 디렉터리를 옮기지 않고 이 값을 **특권 명령의 인자**로만 쓴다
    #: (`scripts/orchestration/indexing.py` 머리말). 그 성질이 지켜지는지는
    #: `scripts/check_index_parity.py`가 신원 축에서 본다.
    directory: str
    compose_file: str
    compose_project: str
    env_files: tuple[str, ...]
    #: 증분 색인을 돌릴 컨테이너 서비스.
    service: str
    profile: str
    #: 전수 색인을 돌릴 서비스와 프로필.
    #:
    #: 증분과 **다른 서비스를 쓴다.** 전수 배치를 위해 만들어진 정의가 이미 있고(메모리 상한과
    #: 원장 접속 기본값이 그 일에 맞춰져 있다), 증분용 정의를 빌려 쓰면 그 차이가 사라진다.
    #: 처음에는 하나를 돌려 썼는데 "서비스를 따로 두면 두 곳에서 관리된다"는 이유였다 — 그
    #: 이유는 **이미 있는 정의를 못 본** 판단이었다.
    reindex_service: str
    reindex_profile: str
    #: 하루 신규 임베딩 **요청 수** 상한. 금액 상한이 아니다.
    max_new_per_day: int
    #: 한 회차가 처리하는 건수에 상한이 있어, 큐를 비우려면 여러 번 돌려야 한다. 이 값은
    #: 그 반복의 상한이다 — 변경이 계속 들어올 때 이 작업이 끝나지 않는 것을 막는다.
    max_passes: int
    #: 색인 작업을 다시 돌릴 횟수.
    #:
    #: **0인 이유**: 재시도와 포기 판단을 작업 상태 테이블이 소유한다. 실패 횟수를 세고 다음
    #: 시도를 미루고 한도를 넘으면 포기로 표시하는 일이 이미 거기 있다. 여기서 또 세면 같은
    #: 실패가 두 번 세어져 **설계보다 빨리 포기 상태에 닿는다.**
    #:
    #: 소유권을 오케스트레이터로 옮기기로 하면 **이 값만** 올리고 저장소 쪽 백오프를 함께
    #: 줄인다. 둘은 짝으로 움직여야 하므로 한쪽만 바꾸지 않는다.
    task_retries: int
    #: 이 시간을 넘기면 작업을 끊는다. 없으면 응답 없는 회차가 다음 회차를 막는다.
    timeout: timedelta
    #: 전수 색인 한 회차의 제한 시간. 증분보다 길다 — 모든 공고를 다시 임베딩한다.
    reindex_timeout: timedelta
    #: 긴 원격 작업에 쓸 접속 이름(오케스트레이터가 들고 있는 연결).
    #:
    #: **왜 필요해졌는가**: 여섯 시간짜리 전수 색인을 평범한 원격 실행으로 돌리면 그 작업이
    #: **워커 자리를 끝까지 붙들고**, 보낸 쪽이 죽으면 원격 작업이 고아가 된다(아무도 보지
    #: 않는 채로 계속 돈다). 그래서 긴 작업은 분리 실행하고 감시를 넘기는 전용 연산자로
    #: 돌리는데, 그 연산자는 제공자 명령줄이 아니라 **오케스트레이터의 접속 연결**을 쓴다.
    #:
    #: 그 대가로 그 기계에 접속 키가 생긴다 — 제공자 명령줄을 쓸 때는 키 파일이 없었다.
    #: 키는 클라우드의 OS Login으로 그 기계 전용으로 만들고, 회수는 계속 클라우드에서 한다.
    ssh_conn_id: str
    #: 전수 색인이 한 번에 처리할 공고 수.
    reindex_batch_limit: int
    #: 전수 색인이 **새로 만들** 청크 수의 상한.
    #:
    #: 증분의 하루 요청 상한과 다른 축이다 — 전수는 한 회차에 세대 전체를 다시 만들므로
    #: "하루 몇 건"이 아니라 "이 회차에 몇 개까지"로 조인다. 진입점이 받는 인자도 다르다.
    reindex_max_new_chunks: int

    @classmethod
    def from_environment(cls) -> IndexConfig:
        # 배포가 넘기는 세 파일을 그대로 적는다. 비밀값 파일(`.env.rag-infisical`)이 빠져
        # 있었는데, 증분 색인에는 무해했다 — 그 서비스는 묶음 파일의 `env_file:`로 세 파일을
        # 스스로 읽는다. 그러나 **전수 재색인이 쓰는 서비스는 `environment:`에 접속 문자열을
        # 두고 있고 그쪽이 `env_file:`을 덮는다.** 그래서 한 파일이 빠지면 전수 재색인이
        # 배포와 **다른 자격증명·질의 옵션**으로 조용히 돈다. 세 자리가 같은지는
        # `scripts/check_index_parity.py`가 집합으로 대조한다.
        env_files = _env(
            "INDEX_ENV_FILES", ".env.rag-gcp,.env.rag-source-runtime,.env.rag-infisical"
        )
        return cls(
            project=_env("INDEX_GCP_PROJECT", "taco-infocrawling"),
            zone=_env("INDEX_GCP_ZONE", "us-central1-a"),
            vm_name=_env("INDEX_VM_NAME", "taco-rag-pilot-vm"),
            directory=_env("INDEX_REMOTE_DIRECTORY", "/home/johnhan/rag-pilot"),
            compose_file=_env("INDEX_COMPOSE_FILE", "docker-compose.rag-gcp.yml"),
            compose_project=_env("INDEX_COMPOSE_PROJECT", "taco-rag-pilot"),
            env_files=tuple(name.strip() for name in env_files.split(",") if name.strip()),
            service=_env("INDEX_SERVICE", "sync-worker"),
            profile=_env("INDEX_COMPOSE_PROFILE", "sync"),
            reindex_service=_env("REINDEX_SERVICE", "indexer"),
            reindex_profile=_env("REINDEX_COMPOSE_PROFILE", "batch"),
            max_new_per_day=int(_env("INDEX_MAX_NEW_PER_DAY", "500")),
            max_passes=int(_env("INDEX_MAX_PASSES", "20")),
            task_retries=int(_env("INDEX_TASK_RETRIES", "0")),
            timeout=timedelta(minutes=int(_env("INDEX_TIMEOUT_MINUTES", "60"))),
            reindex_timeout=timedelta(minutes=int(_env("REINDEX_TIMEOUT_MINUTES", "360"))),
            ssh_conn_id=_env("INDEX_SSH_CONN_ID", "taco_index_vm"),
            reindex_batch_limit=int(_env("REINDEX_BATCH_LIMIT", "100")),
            reindex_max_new_chunks=int(_env("REINDEX_MAX_NEW_CHUNKS", "10000")),
        )


@dataclass(frozen=True)
class RepairConfig:
    """자동 수정 고리가 쓰는 값 전부.

    고리를 **켜고 끄는 값을 따로 두지 않는다.** 자격증명이 없으면 기동 검사가 막으므로
    (`src/core/services/repair/budget.py`의 `credential_problem`), 켜짐 여부를 묻는 자리가
    하나다. 둘로 두면 "켜졌지만 돌지 않는다"와 "꺼졌다"가 구별되지 않고, 그 구별이 안 되는
    상태에서 사람은 고리가 돌고 있다고 믿는다.

    모형 이름을 값으로 받는 이유: 큰 모형과 작은 모형의 역할은 코드가 정하고
    (`diagnose.MODEL_PLAN`), **어느 모형이 그 역할을 맡는지**는 바뀐다. 코드에 박으면 모형이
    바뀔 때 고리의 판정부를 고쳐야 하는데 그 자리는 고리에게 읽기 전용이다.
    """

    #: 진단에 쓰는 모형. 진단이 틀리면 그 뒤 전부가 헛되므로 여기 쓰는 것이 가장 싸다.
    big_model: str
    #: 생성·정리·요약에 쓰는 모형.
    small_model: str
    #: 모형 한 번 호출에 허용할 시간(초).
    model_timeout: int
    #: 한 작업에 허용할 시간. 전체 시험 두 번, 모형 호출 두 번, PR의 CI 대기를 포함한다. 병합 뒤의
    #: 배포와 검증은 다음 회차가 확인하므로 포함하지 않는다.
    timeout: timedelta
    #: 이벤트와 회차 사이에 남겨야 하는 기록. 오케스트레이터의 파일이다.
    event_ledger: str
    event_marker: str
    attempt_file: str
    republish_file: str
    delivery_file: str
    #: 고리가 실행되는 기계. 수집 컨테이너와 **같은 기계**이므로 같은 환경값을 읽는다 — 배포가 채워
    #: 보내는 이름이 하나여야 한쪽만 비는 일이 없다.
    vm: str
    zone: str
    project: str
    #: 아래는 **그 기계의 경로**다. 오케스트레이터 컨테이너의 경로가 아니다.
    #:
    #: 고리가 고치는 작업 복사본. 배포 스크립트가 준비한다.
    workspace: str
    #: 회차에 넘길 입력을 적는 폴더. 작업 복사본 안에 두면 고리가 그 파일까지 커밋할 수 있다.
    io_dir: str
    #: 고리의 자격증명이 든 파일. 배포 스크립트가 쓴다.
    env_file: str
    #: 고리가 실행되는 이미지(`deploy/repair/Dockerfile`). 배포 스크립트가 만든다.
    loop_image: str
    #: 컨테이너의 사용자. 작업 복사본의 소유자와 같아야 git이 거절하지 않는다.
    run_as: str
    #: 컨테이너의 메모리 상한. 같은 기계에서 사용자 API가 실행된다.
    memory_limit: str

    @classmethod
    def from_environment(cls) -> RepairConfig:
        return cls(
            big_model=_env("REPAIR_BIG_MODEL", "claude-opus-5-5"),
            small_model=_env("REPAIR_SMALL_MODEL", "claude-haiku-5-5"),
            model_timeout=int(_env("REPAIR_MODEL_TIMEOUT_SECONDS", "900")),
            timeout=timedelta(minutes=int(_env("REPAIR_TIMEOUT_MINUTES", "120"))),
            event_ledger=_env("REPAIR_EVENT_LEDGER", "/opt/airflow/state/repair-events.jsonl"),
            event_marker=_env("REPAIR_EVENT_MARKER", "/opt/airflow/state/repair-events.read"),
            attempt_file=_env("REPAIR_ATTEMPT_FILE", "/opt/airflow/state/repair-attempts.json"),
            republish_file=_env(
                "REPAIR_REPUBLISH_FILE", "/opt/airflow/state/repair-republished.json"
            ),
            delivery_file=_env("REPAIR_DELIVERY_FILE", "/opt/airflow/state/repair-delivery.json"),
            vm=_env("COLLECTOR_VM_NAME", ""),
            zone=_env("COLLECTOR_GCP_ZONE", ""),
            # 비밀값 저장소에 고리용 프로젝트가 있으면 그 값을, 없으면 수집 기계의 값을 쓴다.
            project=_env("REPAIR_PROJECT", _env("COLLECTOR_GCP_PROJECT", "")),
            workspace=_env("REPAIR_WORKSPACE", "/opt/taco/repair-workspace"),
            io_dir=_env("REPAIR_IO_DIR", "/opt/taco/repair-io"),
            env_file=_env("REPAIR_ENV_FILE", "/opt/taco/repair.env"),
            loop_image=_env("REPAIR_LOOP_IMAGE", "taco-repair-loop"),
            run_as=_env("REPAIR_RUN_AS", "1000:1000"),
            memory_limit=_env("REPAIR_MEMORY_LIMIT", "900m"),
        )
