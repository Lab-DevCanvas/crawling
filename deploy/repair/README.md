# 자동 수정 고리를 돌릴 기계 준비

> 버전: 1.1 · 최종 갱신: 2026-12-13

이 폴더는 고리의 **회차가 도는 이미지**를 들고 있다. 설계와 손잡이는
`docs/auto-repair-loop-plan.md` §7과 `docs/airflow-operations.md`의 환경값 표에 있다.

## 사람이 한 번 해 두는 것

기동 검사(`scripts/repair_round.py`의 `environment_problem`)는 **없는 것을 알려 줄 뿐**
만들어 주지 않는다. 아래는 자격증명이 필요해 고리가 할 수 없는 일이다.

```sh
# 1. 작업 복사본 — 배포가 쓰는 디렉터리와 **다른 자리**여야 한다.
#    같으면 고리가 고치는 중인 파일로 배포가 돈다.
git clone <저장소> /opt/taco/repair-workspace

# 2. 회차가 돌 이미지 — **저장소 뿌리에서** 만든다(개발 의존성 파일을 읽는다)
sudo docker build -f deploy/repair/Dockerfile -t taco-repair-loop .

# 3. 사람의 계정으로 하는 일
gh auth login
cd /opt/taco/repair-workspace
gh auth setup-git --local   # **복사본에** 자격증명 도우미를 심는다 — 전역에 심으면 컨테이너가
                            # 보지 못한다(그 집은 호스트의 집이 아니다)
git config user.email <고리가 커밋할 메일>
git config user.name  <고리가 커밋할 이름>

# 4. 고리의 자격증명 파일. `claude setup-token`이 준 값을 여기 적는다.
#    **배포용 `.env`를 그대로 가리키지 않는다** — 그 파일에는 종량 과금 키
#    (`ANTHROPIC_API_KEY`)가 있을 수 있고, 그 키가 섞이면 기동 자체가 거부된다.
#    고리는 구독 토큰으로만 돈다(그렇게 쓰기로 정한 값이다).
printf 'CLAUDE_CODE_OAUTH_TOKEN=%s\n' "<붙여넣기>" | sudo tee /opt/taco/repair.env >/dev/null
sudo chmod 600 /opt/taco/repair.env
```

## 컨테이너를 어떻게 부르는가

작업 복사본은 **호스트의 것**이고 컨테이너에 걸어 준다. 그때 **호스트 사용자로 돌린다**:

```sh
sudo docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v /opt/taco/repair-workspace:/workspace -w /workspace \
  taco-repair-loop python -X utf8 scripts/repair_round.py round --input ... --workspace .
```

`--user`를 빼면 git이 그 복사본을 거절한다("dubious ownership") — 뿌리 사용자로 도는 프로세스가
남의 것인 저장소를 만지는 것을 막는 git의 보호다. 실제로 그 상태에서 돌려 보니 **기준선
되돌리기가 실패하고 시험 몇 개가 함께 빨개졌으며**, 그 빨강은 고리에게 "고치기 전부터 빨갰다"로
읽혀 회차가 거절됐다 — 환경 문제가 판정 문제로 둔갑하는 모양이 또 나온 자리다.

`safe.directory`를 이미지에 박아 그 보호를 끄는 쪽을 쓰지 않는 이유: 보호를 끄는 것보다 **맞는
사용자로 도는 것**이 고치려는 문제에 더 가깝다. `HOME`을 함께 주는 이유는 그 사용자의 집이
이미지 안에 없어서다.

## 왜 이 이미지로 돌리는가

고리가 재는 초록은 **배포될 자리의 초록**이어야 뜻이 있다. 그래서 저장소 이미지를 밑으로 삼아
해석기 판과 의존성을 배포되는 것과 같게 두고, 거기에 커밋과 병합에 필요한 `git`·`gh`만 더한다.
한 자리에 모아야 하는 이유는 `Dockerfile` 머리말의 표에 적어 두었다 — 셋 중 어느 자리에도 넷이
다 있지 않았고, 모르고 돌리면 회차가 중반에 죽거나 **환경 문제가 판정 문제로 둔갑한다**.
