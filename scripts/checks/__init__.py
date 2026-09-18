"""
정적 규격 검사기 모음.

역할/범위: `docs/layer-responsibilities.md`·`docs/coding-standards.md`의 하드 규칙 중 사람이
리뷰로만 지킬 수 있던 것들을 `ast`/텍스트 분석으로 자동 검출한다. 규칙별 모듈은 아래와 같고,
각각 CLI 진입점 스크립트(`scripts/check_*.py`)가 하나씩 붙어 있다.

| 모듈 | 규칙 | CLI 진입점 |
|---|---|---|
| `router_rules.py` | 라우터 파일의 레이어 위반(인라인 모델/응답 조립/응답 문서화/HTTPException) | `scripts/check_router_schema_separation.py` |
| `external_refs.py` | 저장소 바깥 자료(티켓 코드·외부 문서) 참조 | `scripts/check_external_refs.py` |
| `layer_imports.py` | 레이어 간 import 방향 | `scripts/check_layer_imports.py` |

어떤 규칙이 CI에 연결돼 있고 어떤 규칙이 아직 보류 상태인지는 `docs/ci-cd.md`에 정리돼 있다.
"""
