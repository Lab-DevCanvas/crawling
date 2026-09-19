# 저장소 밖 참조 검사용 "위반" 픽스처

> 이 파일은 실제 문서가 아니다 — `tests/unit/test_external_refs.py`가 검사기가 저장소 밖 참조
> 패턴을 잡아내는지 확인하려고 참조하는 가짜 문서다. 그래서 이 파일만은 검사기의 예외 목록
> (`scripts/checks/external_refs.py`의 `SELF_EXEMPT`)에 들어가 있다.
>
> 한 줄에 한 패턴씩만 둔다 — 검사기는 한 줄에서 패턴 하나만 보고하므로, 줄을 합치면 뒤쪽
> 패턴이 검증되지 않는다.

이 기능은 REQ-FOO-001에서 정의됐다.

자세한 내용은 팀 요구사항정의서 참고.

배포 절차는 팀 공용 v3.xlsx 시트에 있다.

PM 인터뷰 #8에서 확정된 사항이다.

PM 결정으로 임계값을 0.75로 잡았다.

seed가 요구한 대로 evidence 필드를 둔다.

GraphNode의 워크플로와 동일한 관례를 따른다.

접속 문자열은 팀 노션에서 복사한다.

실행 전에 Project/crawling으로 이동한다.

이 수정은 서브에이전트가 찾아냈다.

이번 라운드 범위 밖이다.

각 하위 작업마다 검수를 통과해야 한다.

완료조건은 실측 검증이다.

이 필드는 0단계에서 이미 만들어졌다.

아래 줄들은 위반이 아니다 — 저장소 안의 사실만 가리킨다.

크롤링은 백그라운드로 실행된다.

필드 추가 절차는 10단계다.

`docs/layer-responsibilities.md`의 하드 규칙을 따른다.

허용값의 유일 진실은 `src/core/services/refinement/categorization.py`의 `CATEGORY_CHOICES`다.

변경 이력은 `logs/architecture.md`에 있다.
