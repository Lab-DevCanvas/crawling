# 저장소 밖 참조 검사용 "위반" 픽스처

> 이 파일은 실제 문서가 아니다 — `tests/unit/test_external_refs.py`가 검사기가 저장소 밖 참조
> 패턴을 잡아내는지 확인하려고 참조하는 가짜 문서다. 그래서 이 파일만은 검사기의 예외 목록
> (`scripts/checks/external_refs.py`의 `SELF_EXEMPT`)에 들어가 있다.

이 기능은 REQ-FOO-001에서 정의됐다.

자세한 내용은 팀 요구사항정의서 v3.xlsx 참고.

PM 인터뷰 #8에서 확정된 사항이다.

아래 줄은 위반이 아니다 — 저장소 안의 사실만 가리킨다.

`docs/layer-responsibilities.md`의 하드 규칙을 따른다.
