# FastAPI API 서버 이미지.
# 역할/범위: API 서버(src/api)만 실행하는 이미지. collector 일괄 실행(scripts/run_collectors.py)은
# 같은 이미지로 `docker run <image> python scripts/run_collectors.py`처럼 커맨드만 바꿔 재사용한다
# (별도 이미지를 만들지 않는다 — 의존성이 동일하므로 이미지 하나로 충분, docs/docker.md 참고).

FROM python:3.13-slim

ARG BUILD_REVISION=unknown
LABEL org.opencontainers.image.revision=$BUILD_REVISION

WORKDIR /app

# 한글 글꼴. **카드뉴스의 글자가 읽히는 유일한 이유**가 이것이다 — 없으면 Pillow가 기본 글꼴로
# 그리고 거기에는 한글이 없어서 글자 자리에 네모가 찍힌다. 카드는 Pretendard(SIL OFL) 네 굵기를
# 쓰고(`marketing/cards.toml`의 `[font]`), 판을 고정하고 내려받은 파일의 지문을 확인한다 — 같은
# 판이 아니면 이미지를 만들지 않는다. 글꼴 파일을 저장소에 두지 않는 이유는 배포본이라서다.
COPY deploy/fonts/install_fonts.py /tmp/install_fonts.py
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-nanum tesseract-ocr tesseract-ocr-kor tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/* \
    && python /tmp/install_fonts.py /usr/share/fonts/opentype/pretendard \
    && rm /tmp/install_fonts.py

# 시스템 의존성 캐시를 레이어로 분리 — requirements.txt만 바뀌지 않으면 재빌드 시 pip install을 건너뛴다.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# 리비전은 이미지 라벨과 같은 값이다. 앱은 자기 이미지의 라벨을 읽을 수 없어 환경변수로도 넣는다.
ENV PYTHONUNBUFFERED=1 \
    PYTHONIOENCODING=utf-8 \
    BUILD_REVISION=$BUILD_REVISION

EXPOSE 8000

CMD ["uvicorn", "src.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
