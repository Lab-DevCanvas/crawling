"""
엑셀 파일을 돌려주는 응답 — **이름이 붙은 좁은 자리.**

역할/범위: 미디어 유형과 내려받기 머리글만 갖는다. 어떤 행을 담을지는 서비스가, 바이트로 바꾸는
일은 `src/infra/spreadsheet_openpyxl.py`가 한다.

## 왜 범용 `Response`를 쓰지 않는가

라우터 규칙은 핸들러가 응답을 직접 만드는 것을 막고, 모델이 없는 응답에는 `response_class=`를
요구한다. 그 면제 목록에 범용 `Response`를 넣으면 **아무 핸들러나 임의의 응답을 조립해도
통과한다** — 규칙이 막으려던 것이 그것이다. 이름이 붙은 좁은 클래스를 두면 면제가 "엑셀
내려받기"에만 걸린다.

## 왜 미디어 유형이 여기 있는가

브라우저는 이 유형을 보고 **열지 않고 내려받는다.** 틀리면 사람이 바이트를 화면에서 보게 된다.
라우터에 상수로 두면 그 값이 전달 계약인지 표시 계약인지 흐려지고, 두 번째 내려받기 경로가
생기는 날 복제된다.
"""

from fastapi import Response


class SpreadsheetResponse(Response):
    """엑셀 파일 하나."""

    media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

    def __init__(self, content: bytes, *, filename: str) -> None:
        # 파일 이름을 머리글에 담는다. 담지 않으면 브라우저가 **경로의 마지막 조각**을 이름으로
        # 쓰고, 그러면 사람이 받은 파일의 이름이 우리가 정한 것이 아니라 경로의 끝이 된다.
        super().__init__(
            content=content,
            media_type=self.media_type,
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
