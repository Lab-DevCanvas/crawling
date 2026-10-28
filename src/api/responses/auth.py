"""
로그인·갱신·로그아웃 오류의 OpenAPI 문서화.

여기 적는 설명은 생성되는 FE SDK의 TSDoc으로 그대로 옮겨간다 — "어떤 상태코드가 왜 나오는가"를
이 한 자리에서만 관리하기 위함이다(`sdk/scripts/gen-sdk.mjs`).
"""

from src.api.responses.common import problem_response

#: 제공자 증명 검증 실패는 **왜 실패했는지 가리지 않는다.** 어느 검사에서 걸렸는지 알려주면
#: 무엇을 고치면 통과하는지 알려주는 것과 같다.
LOGIN_RESPONSES = {
    **problem_response(401, "제공자 증명을 신뢰할 수 없음"),
    **problem_response(
        409, "같은 계정이 동시에 만들어져 하나가 밀림 — 다시 보내면 성공한다(재시도 가능)"
    ),
    **problem_response(422, "요청하지 않은 제공자이거나 증명 형식 오류"),
    **problem_response(503, "서명 비밀값·제공자 식별자·계정 저장소 설정이 없음"),
}

REFRESH_RESPONSES = {
    **problem_response(401, "토큰이 만료·위조되었거나 세션이 끊김 — 다시 로그인해야 한다"),
    **problem_response(503, "서명 비밀값·제공자 식별자·계정 저장소 설정이 없음"),
}

#: 브라우저를 제공자로 보내는 경로. 성공은 **리다이렉트**이므로 200이 아니다.
START_RESPONSES = {
    **problem_response(422, "요청하지 않은 제공자"),
    **problem_response(503, "브라우저 로그인 설정(비밀값·콜백 주소)이 없음 — 그 길만 꺼진 상태다"),
}

#: 제공자가 돌려보낸 요청을 받는 경로. 성공하면 토큰을 **쿠키로만** 주고 리다이렉트한다 —
#: 주소나 화면에 담으면 주소창·이력·리퍼러에 남는다.
CALLBACK_RESPONSES = {
    **problem_response(401, "제공자 증명을 신뢰할 수 없음 — 코드 교환이나 토큰 검증이 실패"),
    **problem_response(409, "같은 계정이 동시에 만들어져 하나가 밀림 — 다시 시도하면 성공한다"),
    **problem_response(422, "요청하지 않은 제공자이거나 코드가 없음"),
    **problem_response(503, "브라우저 로그인 설정(비밀값·콜백 주소·복귀 주소)이 없음"),
}

LOGOUT_RESPONSES = {
    **problem_response(401, "인증이 없거나 세션이 이미 끊김"),
    **problem_response(503, "서명 비밀값·계정 저장소 설정이 없음"),
}
