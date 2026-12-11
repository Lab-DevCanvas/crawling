# cron/ — 배포 서버(GCP VM) OS cron 스케줄링

> 버전: 2.1 · 최종 갱신: 2026-12-10
> 역할/범위: **수집 예약은 이 자리를 떠났다** — 오케스트레이터가 넘겨받았고(`dags/collect_sources.py`),
> 배포는 더 이상 수집 줄을 심지 않으며 이미 심긴 줄은 치운다. 이 문서는 그 예약을 **되돌릴 때**
> 읽는 자리로 남는다. 아래는 그때 쓰는 절차, 그 스케줄의
> 근거, 그리고 수집을 **어떤 프로세스 경계에서** 돌리는지와 그 근거를 다룬다. 배포처(GCP Compute Engine VM)와 배포 절차 전체는
> [`../docs/deployment-gcp.md`](../docs/deployment-gcp.md), 실행되는 배치가 내부적으로 무엇을 어떤
> 순서로 하고 실패하면 어떻게 되는지는 [`../docs/collector-integration.md`](../docs/collector-integration.md)
> §3-1을 본다 — 이 문서는 "그 서버 안에서 크론을 어떻게 등록하는지"만 다룬다.

스케줄러를 배포 서버 자신의 OS cron으로 쓰는 이유는 `../docs/deployment-gcp.md` "왜 이 조합인가"를
본다. 검토했다가 택하지 않은 다른 방식은 [`../logs/deployment-gcp.md`](../logs/deployment-gcp.md)에
있다.

## 설치 방법

`cron/crontab.example`이 스케줄의 단일 출처다. 그 파일의 crontab 줄을 그대로 서버(VM)의 crontab에
등록한다:

```bash
crontab -e
# cron/crontab.example의 마지막 줄을 붙여넣고 <USER>를 실제 로그인 계정명으로 바꾼다.
```

- **VM(Debian 12 기본 이미지)의 타임존은 UTC다** — Asia/Seoul로 바꾸지 않았다. `crontab.example`의
  시각은 그래서 UTC 기준이며, 주석에 대응하는 KST 시각을 함께 적어 두었다. 오전 실행이 그날 오전에
  올라온 공고를, 오후 실행이 정오 이후 추가된 공고를 보완 수집한다. VM 타임존을 한국 시간으로
  바꾸려면 `sudo timedatectl set-timezone Asia/Seoul`을 실행한 뒤 crontab 표현식도 KST 기준으로
  다시 계산해야 한다.
- `sudo`가 붙는 이유: VM에 apt로 설치한 `docker.io`는 배포 계정이 `docker` 그룹에 없어 `sudo` 없이는
  `docker` 명령이 permission denied로 실패한다(`scripts/gcp_deploy.sh`가 실제로 등록하는 줄 그대로다).
- cron이 직접 부르는 것은 파이썬이 아니라 [`collect_all.sh`](./collect_all.sh)다. 그 스크립트가
  소스마다 별도 컨테이너를 메모리 상한과 함께 순차로 띄운다 — 아래 "왜 소스마다 별도 컨테이너인가"
  참고. API 서버와 **같은 이미지**를 커맨드만 바꿔 재사용하므로 이미지는 여전히 한 벌이다.
- 로그는 컨테이너 안이 아니라 VM의 홈 디렉터리에 남긴다 — 컨테이너가 재시작돼도 로그가 사라지지
  않게 하기 위해서다(`.gitignore`가 `cron/*.log`를 제외하므로 로컬 로그가 커밋되지 않는다).

## 왜 소스마다 별도 컨테이너인가 — 사고 이력

2026-09-19 KST 12:00(UTC 03:00) 수집이 시작되고 약 2분 뒤 VM이 통째로 응답 불능이 됐다. 시리얼
콘솔에는 containerd 연결이 끊기고(`dial unix:///run/containerd/containerd.sock: timeout`),
이어서 journald가 watchdog 타임아웃으로 죽는 기록이 남았다. 로그 줄의 기록 시각과 내용의 시각이
약 90초 어긋나 있었다 — 프로세스가 CPU 스케줄조차 제대로 받지 못하는 자원 고갈 상태였다는 뜻이다.
API 포트(8000)는 물론 SSH(22)와 ICMP까지 응답이 끊겨, 외부에서는 VM이 켜져 있는데도 아무것도
닿지 않는 상태로 하루 넘게 방치됐다.

당시 구성은 이랬다.

| 조건 | 당시 값 |
|---|---|
| 머신 | e2-micro — RAM 1GB, 스왑 없음 |
| 수집 실행 | `docker exec taco-api python scripts/run_collectors.py` — 전체 소스를 한 프로세스에서 |
| 컨테이너 메모리 상한 | 없음 |
| 재시작 정책 | `--restart unless-stopped` |

마지막 두 줄이 핵심이다. 상한이 없으니 수집 프로세스가 VM의 물리 메모리를 전부 쓸 수 있었고,
그 결과 죽은 것이 애플리케이션이 아니라 **도커 자신**이었다. 재시작 정책은 컨테이너가 죽었을 때
도커가 되살리는 장치인데, 되살릴 도커가 먼저 죽으면 아무 일도 일어나지 않는다.

그래서 두 가지를 바꿨다.

1. **메모리 상한을 건다.** API 컨테이너 300MB(`scripts/gcp_deploy.sh`의 `API_MEMORY_LIMIT`),
   수집 컨테이너 400MB(`collect_all.sh`의 `COLLECTOR_MEMORY_LIMIT`). 총 1GB에서 호스트가 쓰는
   약 250MB를 뺀 범위 안이다. 목적은 컨테이너를 죽이는 것이 아니라 **호스트를 살리는 것**이다 —
   상한 안에서 죽으면 재시작 정책이 작동하지만, 호스트가 죽으면 그마저 작동하지 않는다.
2. **소스마다 프로세스를 분리한다.** `run_all()`은 원래도 소스를 순차 실행했으므로 문제는
   동시 실행이 아니라 **누적**이었다 — 한 프로세스에서 이어 돌리면 앞 소스가 파싱에 쓴 메모리가
   파이썬 프로세스에 남아 다음 소스의 사용량 위에 얹힌다. 소스마다 컨테이너가 끝나면 그 메모리가
   전부 OS로 반환되므로, 프로세스 최고 사용량이 "전체 소스의 누적"이 아니라 "가장 무거운 소스
   하나"로 내려간다.

부수 효과로 수집과 API가 서로 격리된다. `docker exec`는 API 컨테이너의 cgroup 안에서 돌기 때문에
상한에 부딪히면 커널이 그 cgroup에서 가장 큰 프로세스(=uvicorn)를 죽일 수 있었다. 별도 컨테이너로
분리한 지금은 수집이 터져도 그 컨테이너만 죽고 API는 계속 뜬다.

**그때는 스왑 추가와 머신 상향(e2-small)을 택하지 않았다** — 비용이 들거나 Always Free 한도를
벗어나기
때문이다. 위 두 조치는 비용 없이 "서버 전체 정지"를 "수집 한 건 실패"로 바꾸는 것이 목적이고,
메모리 자체를 늘리는 것이 아니다. 상한이 실제 사용량보다 낮아 수집이 반복해 죽는다면 그때는
상한 조정이 아니라 메모리를 늘리는 결정이 필요하다 — 판단에 필요한 실측은
`sudo docker stats --no-stream`으로 본다.

**그 뒤 기계는 실제로 e2-small로 올라갔다** — 평가 작업대가 별도 컨테이너로 들어오면서 1GB로는
합이 맞지 않았기 때문이고, 이 절의 판단과는 다른 이유다. 지금 사양의 소유 문서는
[`../docs/deployment-gcp.md`](../docs/deployment-gcp.md)다.

## 같은 날 다시 돌려도 중복 저장되지 않는다

cron이 하루에 여러 번 같은 소스를 "오늘자 데이터만" 다시 조회해도, 내용이 그대로면 새 문서가 추가로
쌓이지 않는다. 이는 스케줄러가 무엇이든 무관하게 저장 계층이 보장하는 동작이다 — `common_activities`는
`(source, source_native_id)` upsert로, `raw_<source>`는 `source_native_id` + 원문 해시 비교로 같은
문서를 갱신할 뿐이며, MongoDB 유니크 인덱스가 애플리케이션 로직과 이중으로 막는다. 정확한 키와
버전 보존 동작은 [`../docs/mongodb-schema.md`](../docs/mongodb-schema.md) "중복 방지 키" 절이
소유한다.

`tests/unit/test_raw_repository.py::test_upsert_one_is_idempotent`와
`tests/api/test_activities.py::test_upsert_is_idempotent_on_source_and_native_id`가 이 동작을 회귀
테스트로 고정한다.
