# `docs/sdk.md` 변경 이력

> 대응 문서: [`../docs/sdk.md`](../docs/sdk.md). 이 파일은 로그다 — 현재 파이프라인 구조/설계는
> 대응 문서를 본다.

## 2026-09-01 ~ 2026-09-03 — SDK 코드젠·npm 자동배포·상시 서버 검증 파이프라인 구축

`sdk/`(TypeScript SDK 코드젠), `.github/workflows/sdk-publish.yml`(npm 자동 배포),
`.github/workflows/server-verify.yml` + `scripts/verify_deployment.py`(상시 서버 검증)를
Ouroboros interview → seed → 실행 → 서브에이전트 2회 적대적 리뷰(10개 항목 발견·수정, 이어서
재검증에서 2개 항목 추가 발견·수정) 과정을 거쳐 처음 구축했다. 실제 배포 서버(34.59.75.165)와
실제 MongoDB Atlas 대상으로 `scripts/verify_deployment.py`를 라이브 실행해 검증까지 마쳤다
(health 200, 데이터 정상 적재, 저장 레벨 중복 0건, 교차 출처 의미적 중복 후보 다수 확인 —
이 결과의 최신 실측치는 [`mongodb-schema.md`](./mongodb-schema.md) 로그 참고).

## 2026-09-04 — 파이프라인 실전 가동 상태 점검

코드/워크플로 자체는 위 라운드에서 빌드·타입체크·서브에이전트 검증까지 마쳤지만, **파이프라인이
실제로 한 번도 안 돌려진(또는 최종 성공하지 못했을) 상태**임을 점검을 통해 확인했다:

- npm 패키지가 아직 npm 레지스트리에 존재하지 않았다(`registry.npmjs.org` 조회 결과 404) — 최초
  수동 publish + Trusted Publisher 등록(사람이 해야 하는 사전조건, `docs/sdk.md` 참고)이 아직
  수행되지 않은 상태였다.
- GitHub Actions 실제 실행 결과를 이 세션에서 직접 확인하지 못했다 — 저장소가 비공개라 인증
  없는 조회(`api.github.com`, 저장소 페이지)가 모두 404였고, 당시 이 환경에는 `gh` CLI가 설치돼
  있지 않았다. 이후 사용자가 `gh` CLI를 설치·인증하는 절차를 안내받아 진행 중.

## 2026-09-04 — 최초 수동 publish 시도: 403 (2FA 필요)

사용자가 최초 수동 `npm publish`를 시도하다 `403 E403`을 만났다: npm이 계정에 2FA(또는
"Bypass 2FA" 권한의 Granular Access Token)를 요구하는 정책 때문이었다(스코프/계정과 무관한
npm 공통 정책) — 해결법(2FA 활성화 또는 Granular Access Token 발급)을 대응 문서에 추가했다.

## 2026-09-04 — FE 빠른 시작 절 추가

`docs/sdk.md`가 그동안 파이프라인 내부(코드젠·npm 자동배포·서버검증) 위주였고 FE가 바로 설치해
쓰는 방법이 없어서, npm publish가 실제로 완료된 시점에 맞춰 "FE 빠른 시작" 절을 추가했다(설치
명령·기본 사용 예시·npm 패키지 링크). 함수 목록/상태코드는 자동 생성되는 `sdk/README.md`를
유일 진실로 유지하기 위해 여기서 다시 나열하지 않고 그쪽을 가리키게 했다.

## 2026-09-04 — npm 스코프를 `@taco_tsinghua` → `@kang_the_conquoror`로 변경

사용자가 "`@taco_tsinghua`는 (조직 공용) GraphNode 쪽 스코프이니, crawling-sdk는 본인 개인 npm
계정(`kang_the_conquoror`)으로 발행하겠다"고 결정해, 패키지명을
`@kang_the_conquoror/crawling-sdk`로 전면 변경했다: `sdk/package.json`, `sdk/package-lock.json`
(`npm install`로 재생성), `.github/workflows/sdk-publish.yml` 주석, `docs/sdk.md`. 이 과정에서
`sdk/scripts/gen-sdk.mjs`가 README 템플릿에 패키지명을 하드코딩하고 있던 것을 발견해
`package.json`의 `name`을 실행 시점에 읽어 쓰도록 고쳤다(다음에 또 스코프가 바뀌어도 코드 수정
없이 README가 따라감). `npm run build`로 재생성된 `sdk/README.md`에 새 이름이 정확히 반영됨을
확인, `pytest -q`/`mypy src/`/SDK `npm run build`/`tsc --noEmit` 전부 재검증 통과.
