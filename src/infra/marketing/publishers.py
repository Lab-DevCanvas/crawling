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

## 키가 들어왔는가가 스위치다

각 구현은 `has_credentials()`로 **자기 키가 들어왔는지**를 답한다. 회차는 그 답을 보고 올릴지
정한다 — 사람이 따로 켜는 값은 없다. 비밀값 저장소에 키를 넣는 것이 켜는 일이고, 그것이 유일한
일이다.

키가 없으면 `publish()`도 건너뛰기로 답하므로 **두 겹이다.** 회차가 먼저 묻는 이유는 보고에
"키가 아직 없다"와 "올렸다"를 구별해 적기 위함이다.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Final

from src.core.ports.marketing_publisher import SKIP_PREFIX, PublishResult

#: 플랫폼이 느릴 때 회차 전체가 묶이지 않도록 끊는다.
TIMEOUT_SECONDS: Final = 20


def _skip(platform: str, what: str) -> PublishResult:
    return PublishResult(platform=platform, posted=False, reason=f"{SKIP_PREFIX} — {what}")


def _call(url: str, *, data: dict[str, Any] | None, headers: dict[str, str]) -> dict[str, Any]:
    """JSON 한 번 주고받기. 본문을 **사유에 싣지 않는다** — 토큰이 섞여 돌아올 수 있다."""
    body = None if data is None else json.dumps(data).encode("utf-8")
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
        text = response.read().decode("utf-8")
    return json.loads(text) if text.strip().startswith("{") else {}


def _failed(platform: str, error: Exception) -> PublishResult:
    """실패를 사람이 읽을 수 있는 한 줄로. 응답 본문은 싣지 않는다."""
    if isinstance(error, urllib.error.HTTPError):
        reason = f"플랫폼이 {error.code}로 거절했다"
    elif isinstance(error, urllib.error.URLError):
        reason = "플랫폼에 닿지 못했다"
    else:
        reason = f"{type(error).__name__}"
    return PublishResult(platform=platform, posted=False, reason=reason)


@dataclass(frozen=True)
class ThreadsPublisher:
    """Threads — **두 번 나눠 올린다.** 먼저 담고(container), 그 다음 올린다(publish)."""

    access_token: str
    user_id: str
    platform: str = "threads"

    def has_credentials(self) -> bool:
        return bool(self.access_token and self.user_id)

    def publish(self, text: str) -> PublishResult:
        if not (self.access_token and self.user_id):
            return _skip(self.platform, "접속 값이 아직 없다")
        base = f"https://graph.threads.net/v1.0/{self.user_id}"
        headers = {"Content-Type": "application/json"}
        try:
            holding = urllib.parse.urlencode(
                {"media_type": "TEXT", "text": text, "access_token": self.access_token}
            )
            held = _call(f"{base}/threads?{holding}", data=None, headers=headers)
            container = str(held.get("id", ""))
            if not container:
                return PublishResult(
                    platform=self.platform,
                    posted=False,
                    reason="담은 글의 식별자가 돌아오지 않았다",
                )
            publishing = urllib.parse.urlencode(
                {"creation_id": container, "access_token": self.access_token}
            )
            posted = _call(f"{base}/threads_publish?{publishing}", data=None, headers=headers)
            post_id = str(posted.get("id", ""))
            return PublishResult(
                platform=self.platform,
                posted=bool(post_id),
                url=f"https://www.threads.net/@/post/{post_id}" if post_id else "",
                reason="" if post_id else "올린 글의 식별자가 돌아오지 않았다",
            )
        except Exception as error:  # noqa: BLE001 — 어떤 실패든 회차를 멈추지 않는다
            return _failed(self.platform, error)


@dataclass(frozen=True)
class InstagramPublisher:
    """Instagram — Threads와 같은 두 걸음이지만 **글만 올릴 수 없다.**

    이 플랫폼은 사진이나 영상이 있어야 올라간다. 그래서 지금은 **항상 건너뛴다** — 이미지를
    만드는 자리를 두기 전에는 올릴 수 없고, 억지로 올리려 하면 매일 같은 실패가 쌓인다.
    이미지를 더하는 날 이 클래스가 바뀐다.
    """

    access_token: str
    account_id: str
    platform: str = "instagram"

    def has_credentials(self) -> bool:
        return bool(self.access_token and self.account_id)

    def publish(self, text: str) -> PublishResult:
        if not (self.access_token and self.account_id):
            return _skip(self.platform, "접속 값이 아직 없다")
        return _skip(self.platform, "이 플랫폼은 이미지가 있어야 올라간다. 이미지 생성이 아직 없다")


@dataclass(frozen=True)
class LinkedInPublisher:
    """LinkedIn — 한 번에 올린다. 글쓴이를 식별자로 받는다."""

    access_token: str
    author_urn: str
    platform: str = "linkedin"

    def has_credentials(self) -> bool:
        return bool(self.access_token and self.author_urn)

    def publish(self, text: str) -> PublishResult:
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
        return all((self.api_key, self.api_secret, self.access_token, self.access_secret))

    def publish(self, text: str) -> PublishResult:
        if not all((self.api_key, self.api_secret, self.access_token, self.access_secret)):
            return _skip(self.platform, "접속 값이 아직 없다")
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
                    reason=f"플랫폼이 {response.status_code}로 거절했다",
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
