"""올린 카드 그림을 **인증 없이** 내놓는 자리.

역할/범위: Instagram에 올린 게시물이 가리키는 그림 파일 하나를 돌려준다. 그리는 일은 여기에
없다(`src/infra/marketing/cards.py`).

## 왜 인증이 없는가

Instagram 게시 API는 파일 업로드를 받지 않는다 — **공개 주소를 주면 Meta가 직접 가져간다.**
Meta는 우리 토큰을 들고 오지 않으므로, 인증을 걸면 그림을 가져가지 못하고 게시가 거절된다.

## 왜 이 폴더만, 이 확장자만인가

인증 없는 입구를 하나 더 여는 일이다. 그래서 폴더 **안쪽만** 내놓고, 이름에 경로로 읽힐 글자가
섞이면 받지 않는다 — 받으면 그 자리가 기계의 아무 파일이나 읽는 입구가 된다. 이미 올라간
게시물의 그림은 Instagram에서도 공개이므로, 같은 그림이 이쪽에서도 공개인 것은 새로 생기는
노출이 아니다.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Final

from fastapi import APIRouter

from src.api.responses.card_image import CardImageResponse
from src.shared.errors.base import NotFoundError

router = APIRouter(prefix="/marketing/cards", tags=["marketing"])

#: 카드 파일 이름으로 받을 모양. 점·빗금·물결이 섞인 이름은 받지 않는다.
NAME: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,80}\.png$")

#: 선언이 폴더를 소유한다 — 코드에 경로를 적지 않는다.
DECLARATION: Final = Path(__file__).resolve().parents[3] / "marketing" / "cards.toml"


def _directory() -> Path:
    document = tomllib.loads(DECLARATION.read_text(encoding="utf-8"))
    return Path(str(document["output"]["directory"]))


# `status_code`를 적는 이유: FastAPI는 응답 클래스의 `__init__`에서 `status_code` 인자를 찾아
# 기본값을 읽는다. 그 인자가 없는 좁은 클래스에서는 **스펙 생성 자체가 터진다**(`UnboundLocalError`)
# — 생성기가 돌지 않으면 SDK도 문서도 함께 멈춘다. 여기 적으면 그 추측이 필요 없다.
@router.get("/{name}", response_class=CardImageResponse, status_code=200)
def card(name: str) -> CardImageResponse:
    """카드 한 장. 없으면 없다고 답한다 — 만들어 주지 않는다."""
    if not NAME.match(name):
        raise NotFoundError("그런 카드가 없습니다.")
    target = _directory() / name
    # 폴더 **안쪽**인지 실제 경로로 확인한다. 이름 검사만으로는 심볼릭 링크를 막지 못한다.
    try:
        resolved = target.resolve(strict=True)
        resolved.relative_to(_directory().resolve())
    except (OSError, ValueError) as error:
        raise NotFoundError("그런 카드가 없습니다.") from error
    return CardImageResponse(resolved)
