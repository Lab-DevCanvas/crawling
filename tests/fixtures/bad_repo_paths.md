# 저장소 안 경로 실재 검사용 "위반" 픽스처

> 이 파일은 실제 문서가 아니다 — `tests/unit/test_repo_paths.py`가 검사기가 실재하지 않는
> 저장소 안 경로 인용을 잡아내는지 확인하려고 참조하는 가짜 문서다. 그래서 이 파일만은 검사기의
> 예외 목록(`scripts/checks/repo_paths.py`의 `SELF_EXEMPT`)에 들어가 있다.

아래 셋은 위반이다 — 저장소 안을 가리키는 표기인데 그 경로가 없다.

정규화는 src/core/services/normalize.py가 한다.

이 동작은 tests/unit/test_run_collectors.py가 고정한다.

버전 고정 근거는 docs/migration.md 참고.

정제 배치는 core/services/refinement_runner.py가 돈다(최상위 폴더를 뗀 표기인데 그런 파일이 없다).

아래 줄들은 위반이 아니다 — 실재하는 경로이거나, 경로가 아닌 표기다.

예외 베이스는 `errors/base.py`다 — 최상위 폴더를 뗐지만 끝이 같은 파일이 저장소에 있다.

응답 타입은 `application/json`이고, 콘솔 로그는 `res/results_2026-01-01.json`에 남는다.

실패 격리는 `src/core/services/collection/crawl_runner.py`의 `run_all()`에 있다.

레이어 규칙은 [`layer-responsibilities.md`](../../docs/layer-responsibilities.md)가 소유한다.

수집기 단독 실행은 `src/collectors/<category>/<site>/__main__.py`가 진입점이다.

로컬 저장 경로는 `res/results_YYYY-MM-DD.json`이다.

목차 링크는 `[제목](./파일명.md)` 형태로 적는다.

SDK 코어 파일은 `src/client.ts`다(경로는 `sdk/` 기준).

repository를 `src/api/repositories/`에 두지 않는 이유는 배치 스크립트도 같은 클래스를 쓰기 때문이다.
