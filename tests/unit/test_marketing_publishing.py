"""게시 어댑터와 월 상한이 **약속한 대로 구는지** 고정한다.

이 세 모듈(`publishers.py`·`limits.py`·`scripts/orchestration/marketing.py`)은 시험이 하나도
없었고, 그 공백에서 실제 결함 둘이 오래 살아 있었다 — 배선이 명령을 두 번 조립해 원격 기계가
설정되면 모든 회차가 죽는 상태, 그리고 선언에만 있고 세는 쪽이 없던 월 비용 상한.

여기서 보는 것은 **모듈이 자기 머리말에 적어 둔 약속**이다:
- 키가 없으면 실패가 아니라 **건너뜀**이다(매일 네 건의 거짓 실패가 채널을 덮지 않게).
- 실패 사유에 **응답 본문을 싣지 않는다**(토큰이 섞여 돌아와 알림으로 나갈 수 있다).
- 상한을 **넘기면 올리지 않는다**(건당 돈이 나가는 플랫폼이 있다).
"""

from __future__ import annotations

import io
import json
import sys
import urllib.error
from datetime import date
from email.message import Message
from types import SimpleNamespace

import pytest

from src.core.services.marketing.limits import cap_of, cap_reason, month_key
from src.infra.marketing import publishers as PUBLISHERS
from src.infra.marketing.publishers import (
    InstagramPublisher,
    LinkedInPublisher,
    ThreadsPublisher,
    XPublisher,
)

#
# 이 셋이 고정하는 사실 하나: 이 빌더는 **진입점 argv만** 돌려준다. 도커 명령 전체를 돌려주던
# 동안 배선이 그것을 다시 썰어야 했고, 기계 이름이 설정되면 원격 셸 한 줄이 되어 썰 수 없었다.


def test_the_month_key_is_the_counting_bucket() -> None:
    assert month_key(date(2026, 12, 2)) == "2026-12"
    assert month_key(date(2026, 1, 31)) == "2026-01"


@pytest.mark.parametrize(
    ("declared", "expected"),
    [
        ({"monthly_post_cap": 30}, 30),
        ({"monthly_post_cap": "30"}, 30),
        ({}, 0),
        ({"monthly_post_cap": "많이"}, 0),
        ({"monthly_post_cap": -5}, 0),
    ],
)
def test_a_missing_cap_means_no_cap(declared: dict, expected: int) -> None:
    """없는 것과 '0편까지'는 전혀 다른 뜻이다 — 후자로 읽으면 그 플랫폼이 통째로 멈춘다."""
    assert cap_of(declared) == expected


def test_the_cap_blocks_only_once_it_is_full() -> None:
    assert cap_reason("x", posted=29, cap=30) == ""
    assert cap_reason("x", posted=0, cap=0) == ""

    blocked = cap_reason("x", posted=30, cap=30)
    assert blocked.startswith("건너뜀"), "상한은 실패가 아니라 기다리면 풀리는 것이다"
    assert "30" in blocked, "사람이 상한을 올릴지 기다릴지 고를 수 있어야 한다"


# --- 게시 어댑터 ----------------------------------------------------------------


@pytest.mark.parametrize(
    "publisher",
    [
        ThreadsPublisher(access_token="", user_id=""),
        LinkedInPublisher(access_token="", author_urn=""),
        XPublisher(api_key="", api_secret="", access_token="", access_secret=""),
    ],
)
def test_a_missing_key_is_a_skip_not_a_failure(publisher: object) -> None:
    result = publisher.publish("글")  # type: ignore[attr-defined]

    assert not result.posted
    assert result.skipped, "거짓 실패가 매일 쌓이면 그 채널을 아무도 보지 않게 된다"


def test_instagram_always_skips_because_text_alone_cannot_be_posted() -> None:
    result = InstagramPublisher(access_token="t", account_id="1").publish("글")

    assert result.skipped and not result.posted


def test_a_platform_refusal_never_carries_the_response_body(monkeypatch) -> None:
    """본문에 토큰이 섞여 돌아올 수 있고, 그 사유는 그대로 알림 채널로 나간다."""
    secret = "EAAG-this-looks-like-a-token"

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise urllib.error.HTTPError(
            url="https://graph.threads.net/", code=400, msg=secret, hdrs=None, fp=None
        )

    monkeypatch.setattr("urllib.request.urlopen", refuse)
    result = ThreadsPublisher(access_token="t", user_id="1").publish("글")

    assert not result.posted and not result.skipped, "거절은 손댈 곳이 있는 실패다"
    assert secret not in result.reason
    assert "400" in result.reason


def test_an_unreachable_platform_is_a_failure_with_a_readable_reason(monkeypatch) -> None:
    def unreachable(*_args: object, **_kwargs: object) -> None:
        raise urllib.error.URLError("no route")

    monkeypatch.setattr("urllib.request.urlopen", unreachable)
    result = LinkedInPublisher(access_token="t", author_urn="urn:li:person:1").publish("글")

    assert not result.posted and not result.skipped
    assert "닿지 못했다" in result.reason


# --- 키 유무가 스위치다 -----------------------------------------------------------

import importlib  # noqa: E402

READY_REPORT = importlib.import_module("scripts.report_marketing_ready")


def test_every_publisher_answers_whether_its_keys_arrived():
    """회차는 이 답으로 올릴지 정한다. 없는 구현이 있으면 그 플랫폼에서 회차가 터진다."""
    built = {
        "threads": ThreadsPublisher(access_token="", user_id=""),
        "instagram": InstagramPublisher(access_token="", account_id=""),
        "linkedin": LinkedInPublisher(access_token="", author_urn=""),
        "x": XPublisher(api_key="", api_secret="", access_token="", access_secret=""),
    }
    for name, publisher in built.items():
        assert publisher.has_credentials() is False, f"{name}: 빈 값인데 준비됐다고 답했다"


def test_a_filled_publisher_says_its_keys_arrived():
    publisher = ThreadsPublisher(access_token="t", user_id="u")

    assert publisher.has_credentials() is True


def test_the_readiness_report_asks_for_exactly_what_the_publishers_need():
    """보고가 요구하는 키와 구현이 보는 키가 다르면, **보고가 거짓말을 한다.**

    실제로 위험한 방향은 "보고는 다 들어왔다는데 회차는 건너뛴다"다 — 그때 사람은 키가 아니라
    코드를 의심하며 시간을 쓴다.
    """
    needed = {
        "threads": ("access_token", "user_id"),
        "instagram": ("access_token", "account_id"),
        "linkedin": ("access_token", "author_urn"),
        "x": ("api_key", "api_secret", "access_token", "access_secret"),
    }
    for name, fields in needed.items():
        reported = READY_REPORT.REQUIRED[name]
        assert len(reported) == len(fields), f"{name}: 보고가 요구하는 키 수가 다르다"
        for field in fields:
            assert any(key.endswith(field) for key in reported), (
                f"{name}: 구현이 보는 `{field}`를 보고가 요구하지 않는다"
            )


def test_the_readiness_report_runs_and_prints_without_values(monkeypatch, capsys):
    """보고가 **값을 찍지 않는다.** 이 출력은 CI 로그나 알림으로 흘러갈 수 있다."""
    from src.shared.config import Settings

    filled = Settings(
        _env_file=None,
        marketing_threads_access_token="SECRET-THREADS",
        marketing_threads_user_id="12345",
        marketing_google_ai_api_key="SECRET-MODEL",
    )
    monkeypatch.setattr(READY_REPORT, "load_env_file", lambda: None)
    monkeypatch.setattr(READY_REPORT, "get_settings", lambda: filled)

    code = READY_REPORT.main()
    printed = capsys.readouterr().out

    assert code == 0, "보고는 관문이 아니다 — 비어 있는 키로 실패하면 안 된다"
    assert "SECRET-THREADS" not in printed and "SECRET-MODEL" not in printed
    assert "threads: 키가 다 들어왔다" in printed
    assert "marketing_x_api_key" in printed, "비어 있는 키의 이름은 말해야 손을 쓸 수 있다"


def test_the_report_says_what_is_left_when_the_keys_are_in(monkeypatch, capsys):
    """키가 준비된 뒤에 남은 일이 하나(브레이크)라는 것을 말해야 한다."""
    from src.shared.config import Settings

    filled = Settings(
        _env_file=None,
        marketing_x_api_key="a",
        marketing_x_api_secret="b",
        marketing_x_access_token="123-c",
        marketing_x_access_secret="d",
    )
    monkeypatch.setattr(READY_REPORT, "load_env_file", lambda: None)
    monkeypatch.setattr(READY_REPORT, "get_settings", lambda: filled)

    READY_REPORT.main()
    printed = capsys.readouterr().out

    assert "MARKETING_DRY_RUN=false" in printed
    assert "걸려 있다" in printed


def test_the_report_knows_when_publishing_is_live(monkeypatch, capsys):
    from src.shared.config import Settings

    live = Settings(
        _env_file=None,
        marketing_dry_run=False,
        marketing_x_api_key="a",
        marketing_x_api_secret="b",
        marketing_x_access_token="123-c",
        marketing_x_access_secret="d",
    )
    monkeypatch.setattr(READY_REPORT, "load_env_file", lambda: None)
    monkeypatch.setattr(READY_REPORT, "get_settings", lambda: live)

    READY_REPORT.main()
    printed = capsys.readouterr().out

    assert "지금 올라가는 곳: x" in printed
    assert "풀렸다" in printed


# --------------------------------------------------------------------------------------
# 거절 사유와 게시물 주소
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (b'{"error":{"code":200,"error_subcode":5258005,"message":"EAAG-token"}}', "200/5258005"),
        (b'{"error":{"code":190,"message":"EAAG-token"}}', "다시 발급"),
        (b"not json", "400"),
        (b"[]", "400"),
    ],
)
def test_a_refusal_names_the_platform_error_number(monkeypatch, body: bytes, expected: str) -> None:
    """번호가 없으면 토큰 만료와 앱 차단이 같은 '400'으로 보여 할 일을 알 수 없다."""

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise urllib.error.HTTPError("https://graph.threads.net/", 400, "", None, io.BytesIO(body))

    monkeypatch.setattr("urllib.request.urlopen", refuse)
    result = ThreadsPublisher(access_token="t", user_id="1").publish("글")

    assert expected in result.reason
    assert "EAAG" not in result.reason


@pytest.mark.parametrize(
    ("publisher", "permalink"),
    [
        (ThreadsPublisher(access_token="t", user_id="1"), "https://www.threads.com/@a/post/Abc"),
        (InstagramPublisher(access_token="t", account_id="1"), "https://www.instagram.com/p/Abc/"),
    ],
)
def test_the_reported_address_is_the_one_the_platform_gives(monkeypatch, publisher, permalink):
    """게시 응답의 번호로 만든 주소는 열리지 않는다."""
    monkeypatch.setattr(PUBLISHERS, "_call", lambda *_a, **_k: {"id": "17900"})
    monkeypatch.setattr(
        PUBLISHERS,
        "_read",
        lambda _url: {"status": "FINISHED", "status_code": "FINISHED", "permalink": permalink},
    )
    result = publisher.publish("글", images=("https://example.com/a.png",))

    assert result.posted and result.url == permalink


@pytest.mark.parametrize(
    ("publisher", "field"),
    [
        (ThreadsPublisher(access_token="t", user_id="1"), "status"),
        (InstagramPublisher(access_token="t", account_id="1"), "status_code"),
    ],
)
@pytest.mark.parametrize(("last", "posts"), [("FINISHED", True), ("ERROR", False)])
def test_nothing_is_published_before_the_container_is_ready(
    monkeypatch, publisher, field, last, posts
):
    """준비되기 전에 게시하면 플랫폼이 "그런 미디어가 없다"고 거절한다."""
    states = iter(["IN_PROGRESS", "IN_PROGRESS", last])
    steps: list[str] = []

    def read(url: str) -> dict[str, object]:
        if "permalink" in url:
            return {"permalink": "https://example.com/p"}
        steps.append(next(states))
        return {field: steps[-1]}

    def call(url: str, **_kwargs: object) -> dict[str, object]:
        steps.append("publish" if "publish?" in url else "hold")
        return {"id": "17900"}

    monkeypatch.setattr(PUBLISHERS, "_read", read)
    monkeypatch.setattr(PUBLISHERS, "_call", call)
    monkeypatch.setattr(PUBLISHERS.time, "sleep", lambda _seconds: None)
    result = publisher.publish("글", images=("https://example.com/a.png",))

    assert result.posted is posts
    assert steps == ["hold", "IN_PROGRESS", "IN_PROGRESS", last] + ["publish"] * posts


def test_an_unreadable_address_does_not_undo_a_post(monkeypatch) -> None:
    """글은 이미 올라갔다. 실패로 바꾸면 다음 회차가 같은 글을 다시 올린다."""

    def unreadable(url: str) -> dict[str, object]:
        if "permalink" in url:
            raise TimeoutError
        return {"status": "FINISHED"}

    monkeypatch.setattr(PUBLISHERS, "_call", lambda *_a, **_k: {"id": "17900"})
    monkeypatch.setattr(PUBLISHERS, "_read", unreadable)
    result = ThreadsPublisher(access_token="t", user_id="1").publish("글")

    assert result.posted and result.url == ""


@pytest.mark.parametrize("token", ["AAAAbearer", "oauth2-user-token", ""])
def test_a_token_of_the_wrong_kind_is_not_ready(monkeypatch, token: str) -> None:
    fake = SimpleNamespace(OAuth1Session=lambda *_a, **_k: pytest.fail("불렀다"))
    monkeypatch.setitem(sys.modules, "requests_oauthlib", fake)
    result = XPublisher(api_key="k", api_secret="s", access_token=token, access_secret="a").publish(
        "글"
    )

    assert not result.posted
    assert result.skipped, "쓸 수 없는 키는 실패가 아니라 아직 준비되지 않은 것이다"


@pytest.mark.parametrize(
    ("publisher", "field"),
    [
        (ThreadsPublisher(access_token="t", user_id="1"), "status"),
        (InstagramPublisher(access_token="t", account_id="1"), "status_code"),
    ],
)
def test_several_pictures_go_up_as_one_swipeable_post(monkeypatch, publisher, field):
    """여러 장은 **한 게시물**(넘겨 보는 묶음)로 올라간다 — 장마다 따로 올리면 피드가 도배된다."""
    holds: list[str] = []

    def call(url: str, **_kwargs: object) -> dict[str, object]:
        holds.append(url)
        return {"id": f"c{len(holds)}"}

    monkeypatch.setattr(PUBLISHERS, "_call", call)
    monkeypatch.setattr(PUBLISHERS, "_read", lambda _url: {field: "FINISHED", "permalink": "p"})
    pictures = tuple(f"https://example.com/{index}.png" for index in range(3))

    result = publisher.publish("글", images=pictures)

    assert result.posted
    children = [url for url in holds if "is_carousel_item=true" in url]
    carousel = [url for url in holds if "media_type=CAROUSEL" in url]
    published = [url for url in holds if "publish?" in url]
    assert len(children) == 3 and len(carousel) == 1 and len(published) == 1
    assert "children=c1%2Cc2%2Cc3" in carousel[0]


def test_threads_links_go_under_the_post_as_a_chain_of_replies(monkeypatch):
    sent: list[str] = []

    def call(url: str, **_kwargs: object) -> dict[str, object]:
        sent.append(url)
        return {"id": f"id{len(sent)}"}

    monkeypatch.setattr(PUBLISHERS, "_call", call)
    monkeypatch.setattr(PUBLISHERS, "_read", lambda _url: {"status": "FINISHED", "permalink": "p"})

    result = ThreadsPublisher(access_token="t", user_id="1").publish(
        "본문", replies=("링크 하나", "링크 둘")
    )

    assert result.posted and result.post_id == "id2"
    replies = [url for url in sent if "reply_to_id=" in url]
    assert "reply_to_id=id2" in replies[0], "첫 댓글이 본문에 달리지 않았다"
    assert "reply_to_id=id4" in replies[1], "둘째 댓글이 첫 댓글에 이어지지 않았다"


def test_a_failed_reply_does_not_undo_the_post(monkeypatch):
    """본문은 이미 바깥에 있다. 실패로 바꾸면 다음 회차가 같은 본문을 다시 올린다."""

    def call(url: str, **_kwargs: object) -> dict[str, object]:
        if "reply_to_id=" in url:
            raise TimeoutError
        return {"id": "17900"}

    monkeypatch.setattr(PUBLISHERS, "_call", call)
    monkeypatch.setattr(PUBLISHERS, "_read", lambda _url: {"status": "FINISHED", "permalink": "p"})

    result = ThreadsPublisher(access_token="t", user_id="1").publish("본문", replies=("링크",))

    assert result.posted and "댓글" in result.reason
    assert "TimeoutError" in result.reason, "무엇이 막혔는지 사유에 남아야 한다"


def test_the_report_names_a_key_of_the_wrong_kind(monkeypatch, capsys):
    from src.shared.config import Settings

    wrong = Settings(
        _env_file=None,
        marketing_x_api_key="a",
        marketing_x_api_secret="b",
        marketing_x_access_token="SECRET-BEARER",
        marketing_x_access_secret="d",
    )
    monkeypatch.setattr(READY_REPORT, "load_env_file", lambda: None)
    monkeypatch.setattr(READY_REPORT, "get_settings", lambda: wrong)

    READY_REPORT.main()
    printed = capsys.readouterr().out

    assert "x: 아직 아니다 — 값의 모양이 틀렸다 (marketing_x_access_token" in printed
    assert "SECRET-BEARER" not in printed


@pytest.mark.parametrize(
    ("code", "subcode", "posts"), [(24, 4279009, True), (24, 1, False), (190, 4279009, False)]
)
def test_only_a_post_not_visible_yet_is_waited_for(monkeypatch, code, subcode, posts) -> None:
    answers = iter(["거절", {"status": "FINISHED"}, {"permalink": "https://t/1"}])

    def read(url: str) -> dict[str, object]:
        answer = next(answers)
        if answer == "거절":
            body = json.dumps({"error": {"code": code, "error_subcode": subcode}}).encode()
            raise urllib.error.HTTPError(url, 400, "Bad Request", Message(), io.BytesIO(body))
        return answer

    monkeypatch.setattr(PUBLISHERS, "_call", lambda *_a, **_k: {"id": "17900"})
    monkeypatch.setattr(PUBLISHERS, "_read", read)
    monkeypatch.setattr(PUBLISHERS.time, "sleep", lambda _seconds: None)

    result = ThreadsPublisher(access_token="t", user_id="1").publish("글")

    assert result.posted is posts
    if not posts:
        assert f"{code}/{subcode}" in result.reason, "거절 사유가 사라지면 할 일을 알 수 없다"
