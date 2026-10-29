# 오케스트레이터 이미지 — 공식 이미지에 **이 저장소가 고정한 제공자 판본**을 더한다.
#
# 왜 공식 이미지를 그대로 쓰지 않는가: 공식 이미지에 SSH 제공자가 이미 들어 있는데 그 판본이
# 6.0.1이고, 그것은 CVE-2026-111422(명령 주입) 수정 **이전** 판본이다. 이미지를 그대로 띄우면
# requirements-airflow.txt가 7.0.1을 고정해 둔 것이 배포에 닿지 않는다 — 고정은 파일에만 남고
# 돌아가는 것은 취약한 판본이 된다. 그 어긋남은 아무 오류도 내지 않으므로, 설치해 둔 판본을
# 직접 확인하지 않으면 드러나지 않는다.
#
# 기동할 때마다 설치하지 않는 이유: 그러면 재시작이 네트워크에 의존하고, 그 사이 올라온 새
# 판본이 조용히 들어온다 — 고정의 의미가 사라진다.
ARG AIRFLOW_IMAGE=apache/airflow:3.3.2
FROM ${AIRFLOW_IMAGE}
COPY requirements-airflow.txt /tmp/requirements-airflow.txt
RUN pip install --no-cache-dir -r /tmp/requirements-airflow.txt
