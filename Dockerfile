# FastAPI API 서버 이미지.
# 역할/범위: API 서버(src/api)만 실행하는 이미지. collector 일괄 실행(scripts/run_collectors.py)은
# 같은 이미지로 `docker run <image> python scripts/run_collectors.py`처럼 커맨드만 바꿔 재사용한다
# (별도 이미지를 만들지 않는다 — 의존성이 동일하므로 이미지 하나로 충분, docs/docker.md 참고).

FROM python:3.13-slim

ARG BUILD_REVISION=unknown
LABEL org.opencontainers.image.revision=$BUILD_REVISION

WORKDIR /app

# 한글 글꼴. **Instagram 카드의 제목이 읽히는 유일한 이유**가 이것이다 — 없으면 Pillow가 기본
# 글꼴로 그리고 거기에는 한글이 없어서 제목 자리에 네모가 찍힌다. 글꼴 파일을 저장소에 두지 않는
# 이유는 배포본이고 저장소가 공개라서다(글꼴에는 저마다의 재배포 조건이 있다).
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-nanum \
    && rm -rf /var/lib/apt/lists/*

# 시스템 의존성 캐시를 레이어로 분리 — requirements.txt만 바뀌지 않으면 재빌드 시 pip install을 건너뛴다.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

ENV PYTHONUNBUFFERED=1 \
    PYTHONIOENCODING=utf-8

EXPOSE 8000

CMD ["uvicorn", "src.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
