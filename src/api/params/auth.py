"""
`/auth` 경로가 받는 질의 인자.

역할/범위: 제약을 선언만 한다. 그 값으로 무엇을 하는지는 라우터가, 판정은 서비스가 한다.

## 길이 상한을 두는 이유

제공자가 주는 인가 코드는 짧다. 상한이 없으면 아주 긴 값을 받아 그대로 외부 호출에 실어 보내게
되고, 그 호출이 **우리 제한 시간을 다 쓰고 실패한다** — 그 사이 그 작업자는 다른 요청을 받지
못한다. 거절은 여기서 즉시 끝난다.
"""

from typing import Annotated

from fastapi import Query

#: 제공자가 콜백에 실어 보내는 인가 코드.
AuthorizationCodeQuery = Annotated[str, Query(min_length=1, max_length=2048)]

#: 로그인 흐름을 시작한 브라우저와 견주는 표식.
#:
#: 제공자가 그대로 돌려준다. 서버가 심어 둔 쿠키의 값과 같아야 하며, 다르면 거절한다 —
#: 그 대조가 **다른 사람의 로그인 흐름을 내 브라우저에 밀어 넣는 것**을 막는다.
AuthorizationStateQuery = Annotated[str, Query(min_length=1, max_length=512)]
