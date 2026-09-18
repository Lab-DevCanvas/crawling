"""
`src/api/errors/` — 예외를 HTTP 에러 응답으로 바꾸는 API 전용 계층.

역할/범위: 예외를 "정의"하지 않는다. 예외 계층은 `src/shared/errors/`가 소유하고, 이 패키지는 그
예외가 이미 들고 있는 상태코드·코드·메시지를 RFC 9457 Problem Details 응답으로 조립하는 일만 한다.

| 모듈 | 책임 |
|---|---|
| `problem_details.py` | Problem Details 응답 바디·헤더 조립(FastAPI 응답 객체 생성) |
| `handlers.py` | `main.py`에 등록하는 예외 핸들러 함수 |

이 `__init__.py`는 아무것도 re-export하지 않는다 — import 경로가 항상 하나이게 하기 위함이다.
"""
