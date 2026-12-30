# 회차 연기 테스트용 이미지 — 아무 데도 접속하지 않는다.
#
# 왜 필요한가: 파싱 테스트는 **파일이 읽히는지**만 본다. 그래프가 끝까지 흐르는지는 돌려 봐야
# 안다. 진짜 수집 이미지로 돌리면 소스 사이트에 요청이 나가고 저장소에 쓰므로 CI에서 매번
# 돌릴 수 없고, 돌리지 못하는 관문은 관문이 아니다. 이 이미지는 진짜 진입점의 **출력 모양만**
# 흉내낸다.
#
# 만드는 법 — **빌드 맥락은 저장소 뿌리다**:
#     docker build -t taco-collector-stub -f tests/dags/stub/Dockerfile .
#
# 맥락을 저장소 뿌리로 두는 이유: 콘솔 출력 인코딩 가드(`scripts/console.py`)를 그대로 가져다
# 쓴다. 같은 네 줄을 여기 복사하면 한쪽만 고쳐지는 상태가 만들어지고, 이 저장소는 그 부류를
# 이미 겪었다(그래서 `scripts/checks/console_encoding.py`가 생겼다).
#
# 경로를 진짜 이미지와 같게 둔다 — 배선이 `scripts/run_collectors.py`를 부르므로, 그 자리에
# 없으면 배선이 아니라 경로 때문에 실패한다.
FROM python:3.13-slim
WORKDIR /app
COPY tests/dags/stub/run_collectors.py scripts/run_collectors.py
COPY tests/dags/stub/record_pipeline_run.py scripts/record_pipeline_run.py
COPY scripts/console.py scripts/console.py
COPY tests/dags/stub/retry_posters.py scripts/retry_posters.py
COPY tests/dags/stub/retry_posters.py scripts/audit_posters.py
