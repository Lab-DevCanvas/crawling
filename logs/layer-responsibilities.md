# `docs/layer-responsibilities.md` 변경 이력

> 대응 문서: [`../docs/layer-responsibilities.md`](../docs/layer-responsibilities.md). 이 파일은
> 로그다 — 현재 레이어 분리 규칙은 대응 문서를 본다.

## 2026-09-18 — router 행 갱신: `AppError` 중앙 핸들러 도입에 따른 표현 수정

`docs/error-handling-and-logging.md`(같은 날짜 로그 참고)의 `AppError` 계층 + 중앙 예외 핸들러
도입으로, 라우터가 더 이상 `try/except DomainError: raise HTTPException(...)`을 직접 쓰지 않게
됐다 — 레이어별 책임표의 router 행에서 "`HTTPException`"이라는 표현이 실제 코드와 어긋나 함께
갱신했다(도메인 예외를 그대로 전파시키고 중앙 핸들러가 변환한다는 내용으로 수정). 레이어 분리
원칙 자체(서비스/리포지토리는 `fastapi` 모름)는 변경 없음 — `AppError`는 순수 파이썬 `Exception`
서브클래스라 이 원칙과 충돌하지 않는다.
