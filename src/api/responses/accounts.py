"""계정·프로필 오류의 OpenAPI 문서화."""

from src.api.responses.common import problem_response

#: 인증은 기능 스위치와 무관하게 항상 요구된다 — 이 엔드포인트들은 "누구의 프로필인가"가
#: 없으면 동작할 수 없다(docs/accounts-and-auth.md).
ACCOUNT_RESPONSES = {
    **problem_response(401, "인증이 없거나 세션이 끊김"),
    **problem_response(404, "세션은 살아 있으나 계정 레코드가 없음"),
    **problem_response(503, "서명 비밀값·계정 저장소 설정이 없음"),
}

PROFILE_RESPONSES = {
    **problem_response(401, "인증이 없거나 세션이 끊김"),
    **problem_response(503, "서명 비밀값·계정 저장소 설정이 없음"),
}

#: 받지 않기로 한 값(주민등록번호·계좌·증빙서류 등)이 섞여 오면 저장 전에 거절한다.
PROFILE_WRITE_RESPONSES = {
    **PROFILE_RESPONSES,
    **problem_response(400, "받지 않는 값이 입력에 섞여 있음"),
    **problem_response(
        409, "프로필이 동시에 저장되어 하나가 밀림 — 다시 보내면 성공한다(재시도 가능)"
    ),
    **problem_response(422, "허용 값 밖이거나 모양이 맞지 않음"),
}

WORKSPACE_WRITE_RESPONSES = {
    **PROFILE_RESPONSES,
    **problem_response(409, "작업공간 revision 충돌 — 최신 데이터를 조회하고 변경을 적용해야 함"),
    **problem_response(422, "작업공간 형식 또는 크기 제한 위반"),
}


FIT_STATS_RESPONSES = {**PROFILE_RESPONSES, **problem_response(403, "운영자 권한이 필요합니다.")}
