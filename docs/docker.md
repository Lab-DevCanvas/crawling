# Docker 표준

> **이 문서의 역할/범위**: `Dockerfile`과 `docker-compose.yml`이 무엇을 위한 것인지, 어떻게
> 실행하는지, 이번 범위에 무엇이 포함되지 않는지를 정의한다. 비밀값을 컨테이너에 어떻게
> 주입하는지는 [`secrets-and-config.md`](./secrets-and-config.md)와 함께 본다.
>
> **작성일**: 2026-08-24 · **최종 갱신**: 2026-08-29(실제 배포처가 GCP e2-micro VM으로 확정된 것을
> 반영해 "범위 밖" 서술 갱신) · **버전**: 1.2.0

## 이 파일들의 범위

- **목적**: 로컬 데모/팀 공유 — 팀원이 Python 버전이나 의존성을 직접 맞추지 않고도
  `docker compose up`만으로 API 서버 + MongoDB를 동시에 띄워볼 수 있게 한다. 실제 배포도 이
  `Dockerfile`을 그대로 재사용한다(`docs/deployment-gcp.md` 참고) — 배포용 별도 이미지는 없다.
- **범위 밖**: ECS/K8s 등 컨테이너 오케스트레이션, 멀티스테이지 최적화, 프로덕션 보안 하드닝. 실제
  클라우드 배포처(GCP Compute Engine e2-micro VM + `docker run` 단일 컨테이너)는 이미
  확정·배포됐다(`docs/deployment-gcp.md` 참고) — 여기서 다루지 않는 것은 그 이상의 오케스트레이션
  뿐이다.

## Dockerfile — 이미지 하나로 API 서버 + collector 스크립트 둘 다 실행

```dockerfile
FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
ENV PYTHONUNBUFFERED=1 PYTHONIOENCODING=utf-8
EXPOSE 8000
CMD ["uvicorn", "src.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

- 별도 이미지를 API용/collector용으로 나누지 않는다 — 의존성(requirements.txt)이 동일하므로
  이미지 하나로 충분하다. collector 일괄 실행은 커맨드만 바꿔 같은 이미지를 재사용한다:
  ```bash
  docker run --env-file .env <image> python scripts/run_collectors.py
  ```
- `requirements.txt`만 먼저 COPY해서 `pip install`을 별도 레이어로 분리했다 — 코드만 바뀌고
  의존성이 그대로면 재빌드 시 `pip install` 단계가 캐시되어 빌드가 빨라진다.
- `.dockerignore`로 `.env`, `__pycache__`, `res/`(용량이 크고 이미지에 넣을 이유가 없음)를
  빌드 컨텍스트에서 제외한다.

## docker-compose.yml — 로컬 데모(API + MongoDB)

```yaml
services:
  mongo:
    image: mongo:7
    ports: ["27017:27017"]
    volumes: ["mongo_data:/data/db"]

  api:
    build: .
    ports: ["8000:8000"]
    environment:
      MONGODB_URI: mongodb://mongo:27017
      MONGODB_DB_NAME: taco_infocroll
      API_ENV: local
    env_file: [".env"]
    depends_on: [mongo]

volumes:
  mongo_data:
```

- `mongo` 서비스는 오프라인/네트워크 제한 환경을 위한 대체 옵션이다 — 팀 공유 기본값은 MongoDB
  Atlas 무료 클러스터이고(`secrets-and-config.md` "팀 공유 MongoDB" 절), Atlas를 쓸 때는 `.env`의
  `MONGODB_URI`가 이미 Atlas 접속 문자열이므로 `docker-compose.yml`의 `environment:` 줄을 지우고
  `env_file`의 값을 그대로 쓰면 된다.
- 로컬 `mongo` 컨테이너를 쓰고 싶을 때는 `api` 서비스의 `environment:`가 `MONGODB_URI`를 `mongo`
  컨테이너 주소로 덮어써서, 호스트에서 직접 uvicorn을 띄울 때 쓰는 `mongodb://localhost:27017`과
  컨테이너 네트워크 안에서의 주소가 다른 문제를 해결한다.
- `env_file: [".env"]`로 API 키 등 나머지 비밀값(`DATA_GO_KR_SERVICE_KEY_DECODING` 등)을 그대로
  전달한다 — `.env` 파일이 로컬에 없으면 `docker compose up`이 실패하므로, `.env.example`을
  복사해 채워두는 것이 전제다.

## 실행법

```bash
cd Project/crawling
docker compose up --build
# → http://localhost:8000/docs (Swagger UI)
# → http://localhost:8000/health
```

collector 일괄 적재를 컨테이너 안에서 한 번 돌려보려면:

```bash
docker compose run --rm api python scripts/run_collectors.py
```
