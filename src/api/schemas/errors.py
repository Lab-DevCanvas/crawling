"""
공통 에러 응답 스키마 — 라우터의 `responses=`가 openapi.json에 이름 있는 스키마로 잡히게 한다.

역할/범위: FastAPI `HTTPException(detail=...)`은 기본적으로 `{"detail": "..."}` 바디를 내려주는데,
`responses=` 선언 없이는 openapi.json에 상태코드별 의미가 전혀 남지 않는다(라우터 함수 시그니처만
보고는 200 외의 상태코드를 알 수 없음 — FE SDK 코드젠이 참고할 정보가 없다는 뜻).

이 파일은 그 상태코드별 설명을 붙일 때 쓰는 이름 있는 응답 모델(`ErrorDetail`) 하나만 정의한다.
실제 "이 엔드포인트가 왜 이 상태코드를 던지는지"는 각 라우터의 `responses={...}`에 개별적으로
description으로 적는다(이 파일은 스키마 모양만 고정한다).
"""

from pydantic import BaseModel, Field


class ErrorDetail(BaseModel):
    """FastAPI `HTTPException`이 실제로 내려주는 에러 응답 바디 모양."""

    detail: str = Field(..., description="사람이 읽는 에러 메시지")
