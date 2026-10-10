"""
인증·인가의 API 쪽 표면 — 토큰을 꺼내는 자리와 호출자를 판정하는 의존성.

`transport.py`가 "토큰이 요청의 어디에 실려 오는가"만 알고, `dependencies.py`가 그것을 검증해
호출자와 역할을 확정한다. 정책(세션 수명·역할 판정 규칙)은 `src/core/services/account/`가,
구현(서명 방식·저장소)은 `src/infra/`가 갖는다 — 설계 전체는 `docs/accounts-and-auth.md`.
"""
