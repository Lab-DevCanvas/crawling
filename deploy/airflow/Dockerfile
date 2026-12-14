# 오케스트레이터 이미지 — 공식 **slim** 이미지에 **쓰는 제공자만**과 **클라우드 명령줄**을
# 더한다.
#
# ## 왜 제공자 판본을 다시 설치하는가
#
# 공식 이미지에 SSH 제공자가 이미 들어 있는데 그 판본이 6.0.1이고, 그것은 CVE-2026-111422(명령
# 주입) 수정 **이전** 판본이다. 이미지를 그대로 띄우면 requirements-airflow.txt가 7.0.1을 고정해
# 둔 것이 배포에 닿지 않는다 — 고정은 파일에만 남고 돌아가는 것은 취약한 판본이 된다. 그 어긋남은
# 아무 오류도 내지 않으므로, 설치해 둔 판본을 직접 확인하지 않으면 드러나지 않는다.
#
# 기동할 때마다 설치하지 않는 이유: 그러면 재시작이 네트워크에 의존하고, 그 사이 올라온 새
# 판본이 조용히 들어온다 — 고정의 의미가 사라진다.
#
# ## 왜 클라우드 명령줄이 필요한가
#
# DAG가 다른 기계에서 일을 시킬 때 쓰는 통로가 그것이다(`scripts/orchestration/remote.py`). 넣지
# 않으면 **모든 원격 작업이 `gcloud: not found`로 끝난다** — 그 실패는 배포에도, DAG 파싱에도,
# 어느 검사에도 걸리지 않고 회차를 돌려 봐야 드러난다. 실제로 그 상태로 기계가 올라가 있었다.
#
# ## 왜 slim 기반인가
#
# 평범한 `apache/airflow` 이미지는 제공자 29개를 미리 담는다 — 아마존·애저·스노플레이크·
# 구글·쿠버네티스·셀러리·포스트그레스 등. 이 배포는 LocalExecutor + SimpleAuthManager +
# sqlite로 돌고 DAG가 쓰는 제공자는 **ssh 하나**다. 쓰지 않는 29개가 디스크 1.4GB를
# 차지했고 이 기계의 디스크는 10GB뿐이다.
#
# slim에는 제공자가 하나도 없으므로 requirements-airflow.txt가 `standard`와 `ssh`를
# 명시한다. 실행기나 인증 관리자를 바꾸는 날에는 그에 맞는 제공자를 거기 **먼저** 더해야
# 한다 — 빠지면 기동이 깨진다.
#
# ## 왜 gsutil과 bq를 지우는가
#
# `google-cloud-cli` 꾸러미는 `gcloud`와 함께 저장소 명령줄(`gsutil`, 104MB)과 BigQuery
# 명령줄(`bq`)을 끌고 온다. 이 저장소는 **그 둘을 쓰지 않는다** — 쓰는 것은
# `gcloud compute ssh` 하나다(`scripts/orchestration/remote.py`). 오케스트레이터 기계의
# 디스크는 10GB뿐이고 2026-12-12에 84%까지 찼었으므로, 쓰지 않는 104MB를 이미지에 넣어 둘
# 이유가 없다.
#
# 지운 뒤 `gcloud --version`을 돌려 본다 — 꾸러미 구조가 바뀌어 `gcloud` 자체가 그 폴더에
# 기대는 날이 오면 **빌드가 그 자리에서 깨져야** 한다. 그러지 않으면 회차를 돌려 봐야
# 드러난다.
#
# 자격증명은 넣지 않는다. 접속은 그 기계의 신원으로 하므로 이 이미지에 키가 들어갈 자리가 없다.
#
# **IPv4를 강제하는 이유**: 이 네트워크의 기계에는 IPv6 경로가 없는데 apt는 IPv6 주소를 먼저
# 고른다. 그러면 `Network is unreachable`로 설치가 실패한다.
ARG AIRFLOW_IMAGE=apache/airflow:slim-3.3.2
FROM ${AIRFLOW_IMAGE}

# 설치는 root로 한다. 끝나고 원래 사용자로 돌아간다 — 돌려놓지 않으면 오케스트레이터가 root로
# 돌고, 상태 폴더의 주인을 맞춰 둔 것이 어긋난다.
USER root
RUN set -eu; \
    apt-get -o Acquire::ForceIPv4=true update; \
    apt-get -o Acquire::ForceIPv4=true install -y --no-install-recommends \
        apt-transport-https ca-certificates curl gnupg; \
    curl -fsSL https://packages.cloud.google.com/apt/doc/apt-key.gpg \
        | gpg --dearmor -o /usr/share/keyrings/cloud.google.gpg; \
    echo 'deb [signed-by=/usr/share/keyrings/cloud.google.gpg]' \
        'https://packages.cloud.google.com/apt cloud-sdk main' \
        > /etc/apt/sources.list.d/google-cloud-sdk.list; \
    apt-get -o Acquire::ForceIPv4=true update; \
    apt-get -o Acquire::ForceIPv4=true install -y --no-install-recommends google-cloud-cli; \
    rm -rf /var/lib/apt/lists/* \
        /usr/lib/google-cloud-sdk/platform/gsutil \
        /usr/lib/google-cloud-sdk/platform/bq \
        /usr/lib/google-cloud-sdk/bin/gsutil \
        /usr/lib/google-cloud-sdk/bin/bq; \
    gcloud --version > /dev/null
USER airflow

COPY requirements-airflow.txt /tmp/requirements-airflow.txt
RUN pip install --no-cache-dir -r /tmp/requirements-airflow.txt
