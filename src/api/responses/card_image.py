"""카드 그림 한 장을 돌려주는 응답 — **이름이 붙은 좁은 자리.**

역할/범위: 미디어 유형과 "어느 파일인가"만 갖는다. 그 그림을 그리는 일은
`src/infra/marketing/cards.py`가, 어느 이름을 받아들일지는 라우터가 정한다.

## 왜 범용 `FileResponse`를 쓰지 않는가

라우터 규칙은 핸들러가 응답을 직접 만드는 것을 막고, 모델이 없는 응답에는 `response_class=`를
요구한다. 그 면제 목록에 범용 `FileResponse`를 넣으면 **아무 핸들러나 기계의 어떤 파일이든
돌려줘도 통과한다** — 규칙이 막으려던 것이 그것이다. 이름이 붙은 좁은 클래스를 두면 면제가
"카드 그림"에만 걸린다. 엑셀 내려받기가 같은 이유로 자기 클래스를 가진 것과 같다.

## 왜 미디어 유형이 여기 있는가

이 그림을 가져가는 쪽은 사람이 아니라 **Meta**다. 유형이 틀리면 게시가 거절되고, 그 거절은
"담은 그림이 준비되지 않았다"로만 보인다 — 원인이 유형이라는 말은 어디에도 나오지 않는다.
라우터에 상수로 두면 그 값이 전달 계약인지 표시 계약인지 흐려진다.
"""

from pathlib import Path

from fastapi.responses import FileResponse


class CardImageResponse(FileResponse):
    """카드 그림 한 장(PNG)."""

    media_type = "image/png"

    def __init__(self, path: Path) -> None:
        super().__init__(path, media_type=self.media_type)
