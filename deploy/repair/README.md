# 자동 수정 고리를 돌릴 기계 준비

> 버전: 1.0 · 최종 갱신: 2026-12-12

이 폴더는 고리의 **회차가 도는 이미지**를 들고 있다. 설계와 손잡이는
`docs/auto-repair-loop-plan.md` §7과 `docs/airflow-operations.md`의 환경값 표에 있다.

## 사람이 한 번 해 두는 것

기동 검사(`scripts/repair_round.py`의 `environment_problem`)는 **없는 것을 알려 줄 뿐**
만들어 주지 않는다. 아래는 자격증명이 필요해 고리가 할 수 없는 일이다.

```sh
# 1. 작업 복사본 — 배포가 쓰는 디렉터리와 **다른 자리**여야 한다.
#    같으면 고리가 고치는 중인 파일로 배포가 돈다.
git clone <저장소> /opt/taco/repair-workspace

# 2. 회차가 돌 이미지
sudo docker build -t taco-repair-loop deploy/repair

# 3. 사람의 계정으로 하는 일 둘
gh auth login
claude setup-token        # 그 값은 CLAUDE_CODE_OAUTH_TOKEN으로 들어간다
```

## 왜 이 이미지로 돌리는가

고리가 재는 초록은 **배포될 자리의 초록**이어야 뜻이 있다. 그래서 저장소 이미지를 밑으로 삼아
해석기 판과 의존성을 배포되는 것과 같게 두고, 거기에 커밋과 병합에 필요한 `git`·`gh`만 더한다.
한 자리에 모아야 하는 이유는 `Dockerfile` 머리말의 표에 적어 두었다 — 셋 중 어느 자리에도 넷이
다 있지 않았고, 모르고 돌리면 회차가 중반에 죽거나 **환경 문제가 판정 문제로 둔갑한다**.
