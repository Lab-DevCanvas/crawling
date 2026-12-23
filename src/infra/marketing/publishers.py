"""네 플랫폼에 글을 올리는 구현. 여기가 **플랫폼 API를 아는 유일한 자리**다.

역할/범위: `MarketingPublisherPort`를 만족한다. 주소·인증·요청 모양이 전부 여기 있고,
도메인은 "올렸다/못 올렸다"만 받는다.

## 왜 키가 없으면 실패가 아니라 건너뜀인가

키는 사람이 플랫폼 콘솔에서 하나씩 받아 온다. 넷 중 셋은 앱 심사를 통과해야 발급되므로
한꺼번에 채워지지 않는다. 키가 없는 것을 실패로 다루면 **매일 네 건의 실패가 보고되고**, 그
보고는 한 달 안에 아무도 보지 않게 된다. 그래서 건너뜀으로 가른다.

## 왜 재시도를 여기서 하지 않나

한 번 더 부르면 **같은 글이 두 번 올라갈 수 있다.** 플랫폼이 받아 놓고 응답만 늦은 경우를
우리는 구별할 수 없다. 그래서 여기서는 한 번만 부르고, 다시 할지는 회차가 정한다.

예외는 하나다. 담은 것이 아직 보이지 않는다는 거절
(24/4279009)은 **아무것도 올리지 않았다**는 뜻이라 다시 불러도
두 번 올라가지 않는다. 그 경우만 짧게 기다려 다시 부른다
(`_until_visible`). 다른 실패는 여전히 한 번만 부른다.

## 키가 들어왔는가가 스위치다

각 구현은 `has_credentials()`로 **자기 키가 들어왔는지**를 답한다. 회차는 그 답을 보고 올릴지
정한다 — 사람이 따로 켜는 값은 없다. 비밀값 저장소에 키를 넣는 것이 켜는 일이고, 그것이 유일한
일이다.

키가 없으면 `publish()`도 건너뛰기로 답하므로 **두 겹이다.** 회차가 먼저 묻는 이유는 보고에
"키가 아직 없다"와 "올렸다"를 구별해 적기 위함이다.
"""

from __future__ import annotations

import io
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Final

from src.core.ports.marketing_publisher import SKIP_PREFIX, PublishResult
from src.shared.config.readiness import is_x_access_token
from src.shared.errors.marketing import MarketingContainerNotReadyError

#: 플랫폼이 느릴 때 회차 전체가 묶이지 않도록 끊는다.
TIMEOUT_SECONDS: Final = 20

#: Instagram이 사는 Graph API 버전. 실제로 어느 버전이 응답하는지 확인해서 적은 값이다 —
#: 다음 버전이 열리면 여기만 바꾼다. 없는 버전을 적으면 `Unknown path components`로 거절된다.
GRAPH_VERSION: Final = "v27.0"

#: 담은 것(container)이 준비되기를 기다리는 횟수. 넘기면 **실패로 끝낸다** — 무한히 기다리면
#: 회차의 시간 제한에 걸려 그 뒤의 플랫폼이 아예 돌지 못한다.
CONTAINER_WAIT_TRIES: Final = 10

#: 한 번 기다리는 길이.
CONTAINER_WAIT_SECONDS: Final = 3


def _skip(platform: str, what: str) -> PublishResult:
    return PublishResult(platform=platform, posted=False, reason=f"{SKIP_PREFIX} — {what}")


def _call(url: str, *, data: dict[str, Any] | None, headers: dict[str, str]) -> dict[str, Any]:
    """JSON 한 번 주고받기. 본문을 **사유에 싣지 않는다** — 토큰이 섞여 돌아올 수 있다."""
    body = None if data is None else json.dumps(data).encode("utf-8")
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
        text = response.read().decode("utf-8")
    return json.loads(text) if text.strip().startswith("{") else {}


def _read(url: str) -> dict[str, Any]:
    """GET 한 번. 담은 그림이 준비됐는지 묻는 데만 쓴다."""
    request = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
        text = response.read().decode("utf-8")
    return json.loads(text) if text.strip().startswith("{") else {}


#: Meta 오류 번호의 뜻과 할 일. 번호는 Graph API와 Threads API가 함께 쓴다.
_META_MEANINGS: Final[dict[int, str]] = {
    4: "앱의 호출 한도를 넘었다",
    10: "앱에 이 동작의 권한이 없다. 개발자 콘솔에서 앱의 권한을 확인할 것",
    17: "계정의 호출 한도를 넘었다",
    24: "게시할 미디어를 찾지 못했다. 담은 것이 준비되기 전이거나 만료됐다",
    100: "보낸 값을 받지 않았다. Threads는 주소가 다섯 개를 넘는 글을 이 번호(100/4279111)로 거절한다",
    190: "토큰이 만료됐거나 무효다. 다시 발급할 것",
    200: "앱의 권한이 없거나 접근이 차단됐다. 개발자 콘솔에서 앱과 계정의 상태를 확인할 것",
    368: "정책 위반으로 계정이 일시 차단됐다. 계정의 알림을 확인할 것",
}


def _refusal(status: int, body: bytes) -> str:
    """거절을 상태코드와 **오류 번호**로 설명한다.

    본문의 문장은 싣지 않는다. 토큰이 섞여 돌아올 수 있고 이 사유는 알림 채널로 나간다. 번호만
    남겨도 토큰 만료와 앱 차단처럼 할 일이 다른 거절을 구별할 수 있다.
    """
    reason = f"플랫폼이 {status}로 거절했다"
    try:
        error = json.loads(body).get("error")
    except (ValueError, AttributeError):
        error = None
    code = error.get("code") if isinstance(error, dict) else None
    if isinstance(error, dict) and isinstance(code, int):
        subcode = error.get("error_subcode")
        number = f"{code}/{subcode}" if isinstance(subcode, int) else str(code)
        meaning = _META_MEANINGS.get(code, "")
        return f"{reason}(오류 {number})" + (f" — {meaning}" if meaning else "")
    if status == 401:
        return f"{reason} — 키나 토큰이 유효하지 않다. 다시 발급할 것"
    return reason


def _not_visible_yet(body: bytes) -> bool:
    """Threads가 "담은 글이 아직 보이지 않는다"(24/4279009)고 답했는가."""
    try:
        error = json.loads(body).get("error")
    except (ValueError, AttributeError):
        return False
    return isinstance(error, dict) and (error.get("code"), error.get("error_subcode")) == (
        24,
        4279009,
    )


def _until_visible(attempt: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    """담은 것이 아직 보이지 않는다는 거절만 기다려 다시 부른다.

    이 거절은 아무것도 올리지 않았다는 뜻이다. 다시 불러도
    같은 글이 두 번 올라가지 않는다. 횟수는 CONTAINER_WAIT_TRIES를 넘지 않는다.
    다른 거절과 끝까지 보이지 않은 경우는 그대로 던진다.
    """
    for number in range(1, CONTAINER_WAIT_TRIES + 1):
        try:
            return attempt()
        except urllib.error.HTTPError as error:
            body = error.read()
            if number == CONTAINER_WAIT_TRIES or not _not_visible_yet(body):
                raise urllib.error.HTTPError(
                    error.url, error.code, error.msg, error.hdrs, io.BytesIO(body)
                ) from error
        time.sleep(CONTAINER_WAIT_SECONDS)
    raise AssertionError("재시도 루프가 값을 돌려주지 않고 끝났다")


def _container_state(url: str, access_token: str, field: str) -> str:
    """담은 것이 준비될 때까지 짧게 기다리고 마지막 상태를 돌려준다.

    준비되기 전에 게시하면 거절된다. Threads는 이때 "그런 미디어가 없다"(24/4279009)고 답한다.
    상태를 담는 필드의 이름은 플랫폼마다 다르다.
    """
    asking = urllib.parse.urlencode({"fields": field, "access_token": access_token})
    state = ""
    for attempt in range(CONTAINER_WAIT_TRIES):
        try:
            state = str(_read(f"{url}?{asking}").get(field, ""))
        except urllib.error.HTTPError as error:
            # 담은 직후에는 담은 것 자체가 아직 보이지 않을 수 있다. 그 답만 기다림으로 본다.
            body = error.read()
            if not _not_visible_yet(body):
                raise urllib.error.HTTPError(
                    error.url, error.code, error.msg, error.hdrs, io.BytesIO(body)
                ) from error
        if state in ("FINISHED", "ERROR", "EXPIRED"):
            break
        if attempt < CONTAINER_WAIT_TRIES - 1:
            time.sleep(CONTAINER_WAIT_SECONDS)
    return state


def _permalink(url: str, access_token: str) -> str:
    """올린 글의 공개 주소. 게시 응답에는 번호만 있고, 공개 주소는 그 번호로 만들 수 없다.

    읽지 못하면 빈 글자를 돌려준다. 글은 이미 올라갔으므로 실패로 바꾸면 다시 올리게 된다.
    """
    asking = urllib.parse.urlencode({"fields": "permalink", "access_token": access_token})
    try:
        return str(_read(f"{url}?{asking}").get("permalink", ""))
    except Exception:  # noqa: BLE001 — 주소를 읽지 못한 것이 게시 결과를 바꾸지 않는다
        return ""


def _failed(platform: str, error: Exception) -> PublishResult:
    """실패를 사람이 읽을 수 있는 한 줄로. 응답 본문은 싣지 않는다."""
    if isinstance(error, urllib.error.HTTPError):
        try:
            body = error.read()
        except Exception:  # noqa: BLE001 — 본문을 읽지 못해도 상태코드는 알린다
            body = b""
        reason = _refusal(error.code, body)
    elif isinstance(error, urllib.error.URLError):
        reason = "플랫폼에 닿지 못했다"
    else:
        reason = f"{type(error).__name__}"
    return PublishResult(platform=platform, posted=False, reason=reason)


#: 카드뉴스 한 벌의 최대 장수. 두 플랫폼 모두 열 장이 상한이다(Threads는 스무 장까지 받지만
#: 같은 벌을 두 곳에 올리므로 낮은 쪽에 맞춘다).
CAROUSEL_MAX: Final = 10


def _ready_or_raise(url: str, access_token: str, field: str, what: str) -> None:
    state = _container_state(url, access_token, field)
    if state != "FINISHED":
        raise MarketingContainerNotReadyError(
            f"{what}이 준비되지 않았다(상태 {state or '모름'}) — {CONTAINER_WAIT_TRIES}번까지 "
            "기다렸다. 그림 주소가 바깥에서 읽히는지 볼 것"
        )


@dataclass(frozen=True)
class ThreadsPublisher:
    """Threads — 담고(container), 준비를 기다리고, 올린다(publish). 그림이 여러 장이면 넘겨 보는
    묶음으로, 댓글이 있으면 본문 아래에 이어 붙인다."""

    access_token: str
    user_id: str
    platform: str = "threads"

    def has_credentials(self) -> bool:
        return bool(self.access_token and self.user_id)

    def _hold(self, **fields: str) -> str:
        holding = urllib.parse.urlencode({**fields, "access_token": self.access_token})
        held = _until_visible(
            lambda: _call(
                f"https://graph.threads.net/v1.0/{self.user_id}/threads?{holding}",
                data=None,
                headers={"Content-Type": "application/json"},
            )
        )
        container = str(held.get("id", ""))
        if not container:
            raise MarketingContainerNotReadyError("담은 글의 식별자가 돌아오지 않았다")
        _ready_or_raise(
            f"https://graph.threads.net/v1.0/{container}", self.access_token, "status", "담은 글"
        )
        return container

    def _release(self, container: str) -> str:
        publishing = urllib.parse.urlencode(
            {"creation_id": container, "access_token": self.access_token}
        )
        posted = _until_visible(
            lambda: _call(
                f"https://graph.threads.net/v1.0/{self.user_id}/threads_publish?{publishing}",
                data=None,
                headers={"Content-Type": "application/json"},
            )
        )
        return str(posted.get("id", ""))

    def publish(
        self, text: str, *, images: Sequence[str] = (), replies: Sequence[str] = ()
    ) -> PublishResult:
        if not (self.access_token and self.user_id):
            return _skip(self.platform, "접속 값이 아직 없다")
        pictures = list(images)[:CAROUSEL_MAX]
        try:
            if len(pictures) >= 2:
                children = [
                    self._hold(media_type="IMAGE", image_url=url, is_carousel_item="true")
                    for url in pictures
                ]
                container = self._hold(
                    media_type="CAROUSEL", children=",".join(children), text=text
                )
            elif pictures:
                container = self._hold(media_type="IMAGE", image_url=pictures[0], text=text)
            else:
                container = self._hold(media_type="TEXT", text=text)
            post_id = self._release(container)
        except MarketingContainerNotReadyError as error:
            return PublishResult(platform=self.platform, posted=False, reason=str(error))
        except Exception as error:  # noqa: BLE001 — 어떤 실패든 회차를 멈추지 않는다
            return _failed(self.platform, error)
        if not post_id:
            return PublishResult(
                platform=self.platform, posted=False, reason="올린 글의 식별자가 돌아오지 않았다"
            )

        # 본문은 이미 올라갔다. 댓글이 실패해도 결과를 실패로 바꾸지 않고 사유에만 적는다.
        trouble = ""
        parent = post_id
        for reply in replies:
            try:
                parent = (
                    self._release(self._hold(media_type="TEXT", text=reply, reply_to_id=parent))
                    or parent
                )
            except Exception as error:  # noqa: BLE001
                trouble = f"댓글을 달지 못했다 — {_failed(self.platform, error).reason}"
                break
        return PublishResult(
            platform=self.platform,
            posted=True,
            url=_permalink(f"https://graph.threads.net/v1.0/{post_id}", self.access_token),
            reason=trouble,
            post_id=post_id,
        )


@dataclass(frozen=True)
class InstagramPublisher:
    """Instagram — **그림이 있어야 올라간다.** 담고, 준비를 기다리고, 올린다. 그림이 여러 장이면
    넘겨 보는 묶음(카드뉴스)으로 올린다.

    ## 왜 그림을 주소로 받는가

    게시 API는 **파일 업로드를 받지 않는다.** 공개 주소를 주면 Meta가 직접 가져간다. 그래서 이
    구현은 그림을 그리지도, 올리지도 않는다 — 이미 공개인 주소만 받는다.

    ## 왜 사이에 기다리는 걸음이 있는가

    Meta가 그 주소에서 그림을 가져가는 동안 담은 것(container)은 아직 준비되지 않았다. 그 상태로
    게시하면 거절된다. 그래서 준비됐는지 물어 짧게 기다리되, **횟수에 상한을 둔다** — 무한히
    기다리면 회차의 시간 제한에 걸려 그 뒤의 플랫폼이 아예 돌지 못한다.
    """

    access_token: str
    account_id: str
    platform: str = "instagram"

    def has_credentials(self) -> bool:
        return bool(self.access_token and self.account_id)

    def _hold(self, **fields: str) -> str:
        root = f"https://graph.facebook.com/{GRAPH_VERSION}"
        holding = urllib.parse.urlencode({**fields, "access_token": self.access_token})
        held = _call(
            f"{root}/{self.account_id}/media?{holding}",
            data=None,
            headers={"Content-Type": "application/json"},
        )
        container = str(held.get("id", ""))
        if not container:
            raise MarketingContainerNotReadyError("담은 그림의 식별자가 돌아오지 않았다")
        _ready_or_raise(f"{root}/{container}", self.access_token, "status_code", "담은 그림")
        return container

    def publish(
        self, text: str, *, images: Sequence[str] = (), replies: Sequence[str] = ()
    ) -> PublishResult:
        del replies  # 이 플랫폼의 글에는 댓글을 붙이지 않는다(주소가 눌리지 않는다).
        if not (self.access_token and self.account_id):
            return _skip(self.platform, "접속 값이 아직 없다")
        pictures = list(images)[:CAROUSEL_MAX]
        if not pictures:
            # **건너뜀이다.** 그림을 만들지 못한 날은 올릴 수 없고, 그것은 손댈 곳이 그림 쪽에
            # 있다는 뜻이지 이 플랫폼이 실패했다는 뜻이 아니다.
            return _skip(self.platform, "올릴 그림이 없다")

        root = f"https://graph.facebook.com/{GRAPH_VERSION}"
        try:
            if len(pictures) >= 2:
                children = [self._hold(image_url=url, is_carousel_item="true") for url in pictures]
                container = self._hold(
                    media_type="CAROUSEL", children=",".join(children), caption=text
                )
            else:
                container = self._hold(image_url=pictures[0], caption=text)
            publishing = urllib.parse.urlencode(
                {"creation_id": container, "access_token": self.access_token}
            )
            posted = _call(
                f"{root}/{self.account_id}/media_publish?{publishing}",
                data=None,
                headers={"Content-Type": "application/json"},
            )
        except MarketingContainerNotReadyError as error:
            return PublishResult(platform=self.platform, posted=False, reason=str(error))
        except Exception as error:  # noqa: BLE001 — 어떤 실패든 회차를 멈추지 않는다
            return _failed(self.platform, error)
        post_id = str(posted.get("id", ""))
        return PublishResult(
            platform=self.platform,
            posted=bool(post_id),
            url=_permalink(f"{root}/{post_id}", self.access_token) if post_id else "",
            reason="" if post_id else "올린 글의 식별자가 돌아오지 않았다",
            post_id=post_id,
        )


@dataclass(frozen=True)
class LinkedInPublisher:
    """LinkedIn — 한 번에 올린다. 글쓴이를 식별자로 받는다."""

    access_token: str
    author_urn: str
    platform: str = "linkedin"

    def has_credentials(self) -> bool:
        return bool(self.access_token and self.author_urn)

    def publish(
        self, text: str, *, images: Sequence[str] = (), replies: Sequence[str] = ()
    ) -> PublishResult:
        del images, replies  # 이 플랫폼은 글 한 편만으로 올라간다.
        if not (self.access_token and self.author_urn):
            return _skip(self.platform, "접속 값이 아직 없다")
        try:
            posted = _call(
                "https://api.linkedin.com/v2/ugcPosts",
                data={
                    "author": self.author_urn,
                    "lifecycleState": "PUBLISHED",
                    "specificContent": {
                        "com.linkedin.ugc.ShareContent": {
                            "shareCommentary": {"text": text},
                            "shareMediaCategory": "NONE",
                        }
                    },
                    "visibility": {"com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC"},
                },
                headers={
                    "Authorization": f"Bearer {self.access_token}",
                    "Content-Type": "application/json",
                    "X-Restli-Protocol-Version": "2.0.0",
                },
            )
            post_id = str(posted.get("id", ""))
            return PublishResult(
                platform=self.platform,
                posted=bool(post_id),
                url=f"https://www.linkedin.com/feed/update/{post_id}" if post_id else "",
                reason="" if post_id else "올린 글의 식별자가 돌아오지 않았다",
            )
        except Exception as error:  # noqa: BLE001
            return _failed(self.platform, error)


@dataclass(frozen=True)
class XPublisher:
    """X — 네 값으로 서명해 올린다. **건당 과금**이라 회차가 월 상한을 지킨다.

    상한을 여기서 세지 않는 이유: 이 객체는 회차마다 새로 만들어져 지난 달에 몇 건을 올렸는지
    모른다. 세는 일은 그 기록을 가진 쪽이 한다.
    """

    api_key: str
    api_secret: str
    access_token: str
    access_secret: str
    platform: str = "x"

    def has_credentials(self) -> bool:
        """네 값이 다 있고 Access Token이 **쓸 수 있는 종류**인가.

        종류가 다른 토큰은 몇 번을 불러도 거절된다. 실패로 세면 매 회차가 실패로 끝나 다른
        플랫폼의 진짜 실패가 그 속에 묻히므로, 키가 아직 없는 것과 같게 다룬다. 어느 값을 다시
        받아야 하는지는 준비 상태 보고(`scripts/report_marketing_ready.py`)가 말한다.
        """
        return all((self.api_key, self.api_secret, self.access_secret)) and is_x_access_token(
            self.access_token
        )

    def publish(
        self, text: str, *, images: Sequence[str] = (), replies: Sequence[str] = ()
    ) -> PublishResult:
        del images, replies  # 이 플랫폼은 글 한 편만으로 올라간다.
        if not self.has_credentials():
            return _skip(self.platform, "쓸 수 있는 접속 값이 아직 없다")
        try:
            from requests_oauthlib import OAuth1Session
        except ImportError:
            # **건너뜀이 아니라 실패다.** 이 패키지는 `requirements.txt`에 선언되어 있으므로,
            # 없다는 것은 이미지가 잘못 만들어졌다는 뜻이다. 건너뜀으로 읽히면 회차는 0으로
            # 끝나고 보고서는 "키는 준비됐다"고 말한다 — 그 상태로 넘어간 적이 있다.
            return PublishResult(
                platform=self.platform,
                posted=False,
                reason=(
                    "서명 패키지(requests-oauthlib)가 이 이미지에 없다 — "
                    "`requirements.txt`에 있는데 설치되지 않았다. 이미지를 다시 만들 것"
                ),
            )
        try:
            session = OAuth1Session(
                self.api_key,
                client_secret=self.api_secret,
                resource_owner_key=self.access_token,
                resource_owner_secret=self.access_secret,
            )
            response = session.post(
                "https://api.twitter.com/2/tweets",
                json={"text": text},
                timeout=TIMEOUT_SECONDS,
            )
            if response.status_code >= 400:
                return PublishResult(
                    platform=self.platform,
                    posted=False,
                    reason=_refusal(response.status_code, response.content),
                )
            post_id = str((response.json().get("data") or {}).get("id", ""))
            return PublishResult(
                platform=self.platform,
                posted=bool(post_id),
                url=f"https://x.com/i/status/{post_id}" if post_id else "",
                reason="" if post_id else "올린 글의 식별자가 돌아오지 않았다",
            )
        except Exception as error:  # noqa: BLE001
            return _failed(self.platform, error)
