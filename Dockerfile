# FastAPI API 서버 이미지.
# 역할/범위: API 서버(src/api)만 실행하는 이미지. collector 일괄 실행(scripts/run_collectors.py)은
# 같은 이미지로 `docker run <image> python scripts/run_collectors.py`처럼 커맨드만 바꿔 재사용한다
# (별도 이미지를 만들지 않는다 — 의존성이 동일하므로 이미지 하나로 충분, docs/docker.md 참고).

FROM python:3.13-slim

ARG BUILD_REVISION=unknown
LABEL org.opencontainers.image.revision=$BUILD_REVISION

WORKDIR /app

# 시스템 의존성 캐시를 레이어로 분리 — requirements.txt만 바뀌지 않으면 재빌드 시 pip install을 건너뛴다.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

ENV PYTHONUNBUFFERED=1 \
    PYTHONIOENCODING=utf-8

EXPOSE 8000

CMD ["uvicorn", "src.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
