# 자동 수정 고리의 회차가 도는 이미지 — 저장소 이미지에 **git과 gh**를 더한다.
#
# ## 왜 별도 이미지가 필요한가
#
# 측정으로 드러났다. 회차 하나가 쓰는 것은 넷이다: 저장소 의존성, pytest, git, gh. 그런데
# 그 넷이 한 자리에 모여 있지 않았다.
#
# | 자리 | 있는 것 | 없는 것 |
# |---|---|---|
# | 오케스트레이터 컨테이너 | gcloud | 쓰기 가능한 저장소 사본, 저장소 의존성, pytest |
# | 수집 기계의 호스트 | git, gh, gcloud, docker | 3.12 이상 해석기, 저장소 의존성, pytest |
# | 저장소 이미지 | 해석기 3.13, 저장소 의존성, pytest | git, gh |
#
# 해석기 판이 특히 걸렸다: 호스트의 3.11에서는 이 저장소의 PEP 695 문법
# (`async def _run[T](...)`)에서 **시험 수집이 통째로 터지고**, 그 빨강이 "고치기 전부터
# 빨갰다"로 읽혀 모든 회차가 거절된다. 환경 문제가 판정 문제로 둔갑하는 모양이다.
#
# 그래서 저장소 이미지를 밑으로 삼는다 — 해석기 판과 의존성이 **배포되는 것과 같아야** 하기
# 때문이다. 고리가 재는 초록이 배포될 자리의 초록이어야 뜻이 있다.
#
# ## 도구는 이미지에, 자격증명은 바깥에
#
# 모형 명령줄(`claude`)은 **이미지에 넣는다.** 넣지 않고 호스트에서 걸어 주려 했더니 그 실행
# 파일이 자기 런타임을 함께 요구해 걸어 주는 것만으로는 돌지 않았고, 기동 검사는 "`claude`가
# 이 자리에 없다"로 모든 회차를 거절했다.
#
# 자격증명은 반대로 **이미지에 넣지 않는다.** 그것은 사람의 구독에 달린 값이고, 이미지에
# 박으면 이미지를 가진 누구나 쓸 수 있게 된다. 집행 쪽이 `--env-file`로 넣는다 — 명령줄에
# 실으면 그 기계의 프로세스 목록과 작업 로그에 그대로 남는다.
ARG BASE_IMAGE=taco-infocroll-api:latest
FROM ${BASE_IMAGE}

USER root

# `--no-install-recommends`인 이유: 이 이미지는 회차를 돌리는 데 쓰는 것뿐이고, 권하는 꾸러미가
# 함께 들어오면 수집 기계의 디스크를 먹는다(그 기계의 보존 정책이 80%를 넘지 않게 잡혀 있다).
RUN apt-get update \
    && apt-get install -y --no-install-recommends git gh nodejs npm \
    && rm -rf /var/lib/apt/lists/*

# 모형 명령줄. 판본을 고정하는 이유는 이 저장소가 제공자 판본을 고정하는 이유와 같다 —
# 고정하지 않으면 이미지를 다시 만들 때마다 다른 판본이 조용히 들어오고, 고리의 행동이
# 이미지를 만든 날짜에 달리게 된다.
ARG CLAUDE_CLI_VERSION=2.1.34
RUN npm install -g --no-fund --no-audit "@anthropic-ai/claude-code@${CLAUDE_CLI_VERSION}" \
    && npm cache clean --force

# 개발 의존성. 회차가 재는 초록은 **CI가 재는 초록과 같아야** 뜻이 있고, 이 저장소의 시험
# 몇 개는 포맷터를 직접 부른다(생성 파일이 커밋된 것과 같은지 보는 시험들). 배포 이미지에는
# 없는 것이 맞고 — 그래서 여기서 더한다. 그 기계에서 돌려 보니 `ruff`가 없어 시험 셋이
# 빨갰고, 그 빨강은 고리에게 "고치기 전부터 빨갰다"로 읽혀 **모든 회차가 거절됐다.**
#
# 저장소 최상위 폴더를 맥락으로 만든다. 만드는 일은 `deploy/repair/prepare.sh`가 한다.
COPY requirements.txt requirements-dev.txt /tmp/deps/
RUN pip install --no-cache-dir -r /tmp/deps/requirements-dev.txt && rm -rf /tmp/deps

# 컨테이너는 작업 복사본의 소유자(1000)로 실행된다. 이름 없는 사용자로 실행하면 사용자 정보를
# 묻는 도구가 실패한다.
RUN useradd --uid 1000 --create-home repair

# 작업 복사본은 **마운트로** 들어온다. 이미지에 복사하지 않는 이유: 고리가 고치는 것은 그
# 복사본이고, 이미지에 박으면 고친 것이 컨테이너가 죽을 때 함께 사라진다.
WORKDIR /workspace
