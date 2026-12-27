"""제품 분석 선언과 그 검사기 — 선언 밖의 이름과 사람이 쓴 글이 나가지 않는지.

선언이 느슨하면 아무것도 실패하지 않은 채 외부 서비스에 쌓이고, 쌓인 것은 지워 달라고 해야
지워진다. 그래서 거절되는 쪽을 하나씩 고정한다.
"""

from __future__ import annotations

from dataclasses import fields
from pathlib import Path

import pytest

from scripts.checks import product_events as checker
from src.core.types.account.models import EligibilityFacts
from src.core.types.ai_search import SearchProfile
from src.shared.config import CRAWLING_ROOT
from src.shared.config.product_events import (
    DEFAULT_EVENTS_PATH,
    TEXT_LIMIT,
    UNMATCHED_ROUTE,
    IdentityMode,
    ProductEventDeclarationError,
    ProductEventRejectedError,
    load_product_events,
)

SHIPPED = DEFAULT_EVENTS_PATH.read_text(encoding="utf-8")


def _written(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "product_events.toml"
    path.write_text(text, encoding="utf-8")
    return path


def _with(old: str, new: str) -> str:
    assert old in SHIPPED, "선언의 모양이 바뀌었다 — 이 시험이 아무것도 바꾸지 않는다"
    return SHIPPED.replace(old, new, 1)


def test_the_shipped_declaration_identifies_signed_in_people():
    assert load_product_events().identity is IdentityMode.ACCOUNT


def test_only_known_visitors_can_carry_what_people_write():
    """사람이 쓴 글은 익명 이벤트에서, 본문과 특성은 로그인하지 않은 이벤트에서 빠져야 한다."""
    catalog = load_product_events()
    # 화면만 보내는 속성은 서버의 익명 이벤트에 실릴 수 없으므로 서버 것만 본다.
    ours = [one for one in catalog.events.values() if one.owner == "backend"]
    everything = {name: 1 for one in ours for name in one.properties}

    def kept(**who):
        return set(catalog.allowed(everything, **who))

    signed_in = kept(signed_in=True, known=True)
    device = kept(signed_in=False, known=True)
    anonymous = kept(signed_in=False, known=False)
    assert signed_in == set(everything)
    assert signed_in - device == {"request_body", "response_body", "traits"}
    assert device - anonymous == {"trace_id", "user_agent", "search_text"}


@pytest.mark.parametrize(
    ("old", "new", "reason"),
    [
        ('mode = "account"', 'mode = "everyone"', "mode를 모른다"),
        ('axis = "feature_usage"', 'axis = "curiosity"', "축이"),
        ('owner = "backend"', 'owner = "someone"', "owner를 모른다"),
        ('properties = ["route", ', 'properties = ["nowhere", ', "[properties]에 없다"),
        ('properties = ["route", ', 'properties = ["method", ', "같은 값이 둘"),
        ('kind = "route"', 'kind = "essay"', "kind를 모른다"),
        ('values = ["recommend", "compare", "plan"]', "values = []", "비어 있다"),
        ('description = "공개 API가', 'note = "공개 API가', "description이 없다"),
        ("[identity]", "[identity", "읽을 수 없다"),
        ("[axes]", "[axis]", "[axes] 표가 없거나"),
    ],
)
def test_a_wrong_declaration_is_refused(tmp_path, old, new, reason):
    with pytest.raises(ProductEventDeclarationError) as caught:
        load_product_events(_written(tmp_path, _with(old, new)))
    assert reason in caught.value.detail


PROFILE_FIELDS = [
    field.name for kind in (SearchProfile, EligibilityFacts) for field in fields(kind)
]


@pytest.mark.parametrize("name", [*PROFILE_FIELDS, "query_text", "message", "answer", "user_email"])
def test_a_property_that_names_private_content_is_refused(tmp_path, name):
    """프로필 필드는 **코드의 정의에서** 가져온다 — 필드가 늘면 금지 목록도 늘어야 한다."""
    with pytest.raises(ProductEventDeclarationError, match="익명으로 내보내지 않기로 한"):
        load_product_events(
            _written(tmp_path, SHIPPED + f'\n[properties.{name}]\nkind = "count"\n')
        )


@pytest.mark.parametrize(
    ("event", "properties"),
    [
        ("made.up", {}),
        ("search.empty", {"result_count": 1}),
        ("search.submitted", {"status": "서울 사는 스물셋인데 받을 지원금"}),
        ("search.submitted", {"result_count": "많이"}),
        ("search.submitted", {"result_count": True}),
        ("search.submitted", {"result_count": -1}),
        ("api.request", {"route": "/activities?q=청년"}),
        ("api.request", {"route": "서울 청년 지원금"}),
        ("api.request", {"trace_id": "서울 청년"}),
        ("api.request", {"request_body": 3}),
        ("search.submitted", {"search_text": "가" * (TEXT_LIMIT + 1)}),
        ("profile.saved", {"traits": {"age_band": {"깊은": "값"}}}),
    ],
)
def test_an_event_outside_the_declaration_is_rejected(event, properties):
    with pytest.raises(ProductEventRejectedError) as caught:
        load_product_events().check(event, properties)
    for value in properties.values():
        if isinstance(value, str):
            assert value not in caught.value.detail, "거절 사유가 본문을 로그로 옮긴다"


def test_declared_events_pass():
    catalog = load_product_events()
    catalog.check("api.request", {"route": "/activities/{activity_id}", "status_code": 200})
    catalog.check("api.request", {"route": UNMATCHED_ROUTE})
    catalog.check("search.submitted", {"status": "ok", "mode": "plan", "result_count": 0})


def test_the_server_does_not_send_what_the_frontend_owns(tmp_path):
    text = SHIPPED + (
        '\n[events."detail.left"]\naxis = "where_they_leave"\nowner = "frontend"\n'
        'properties = []\ndescription = "상세 화면을 떠났다"\n'
    )
    with pytest.raises(ProductEventRejectedError, match="서버가 보내는 이벤트가 아니다"):
        load_product_events(_written(tmp_path, text)).check("detail.left", {})


# --- 검사기 ---


@pytest.fixture
def repo(tmp_path):
    """검사기가 읽는 것만 갖춘 작은 저장소. 이벤트 하나짜리 선언과 그것을 보내는 코드가 있다."""
    (tmp_path / "pipelines").mkdir()
    (tmp_path / "src").mkdir()
    (tmp_path / "scripts").mkdir()
    (tmp_path / "docs").mkdir()
    (tmp_path / checker.DOCUMENT).write_text("| `a.b` | 무엇 |\n", encoding="utf-8")
    profile = Path("src/core/services/account/profile.py")
    (tmp_path / profile).parent.mkdir(parents=True)
    # 금지 목록만 옮긴다. 파일을 통째로 옮기면 거기서 보내는 이벤트가 이 작은 선언에 없어 걸린다.
    source = (CRAWLING_ROOT / profile).read_text(encoding="utf-8")
    fragments = source[source.index("FORBIDDEN_INPUT_FRAGMENTS") :].split("\n)\n")[0] + "\n)\n"
    (tmp_path / profile).write_text(fragments, encoding="utf-8")
    declare(tmp_path)
    return tmp_path


def declare(repo: Path, *, owner: str = "backend", prop: str = "result_count") -> None:
    (repo / "pipelines" / "product_events.toml").write_text(
        '[identity]\nmode = "none"\n[axes]\nusage = "쓰임"\n[forbidden]\nwords = ["query"]\n'
        f'[properties.{prop}]\nkind = "count"\n[events."a.b"]\naxis = "usage"\n'
        f'owner = "{owner}"\nproperties = ["{prop}"]\ndescription = "무엇"\n',
        encoding="utf-8",
    )


def send(repo: Path, line: str) -> list[str]:
    (repo / "src" / "sender.py").write_text(line + "\n", encoding="utf-8")
    return checker.check_repo(repo)


def test_the_repository_keeps_its_own_declaration():
    assert checker.check_repo(Path(CRAWLING_ROOT)) == []


def test_a_declared_call_is_clean(repo):
    assert send(repo, 'x.track("a.b", {"result_count": 1})') == []


@pytest.mark.parametrize(
    ("line", "reason"),
    [
        ('x.track("a.c", {})', "선언에 없는 이벤트"),
        ('x.track("a.b", {"query": q})', "선언되지 않은 속성"),
        ("x.track(name, {})", "글자 그대로"),
        ('x.track("a.b", payload)', "글자 그대로"),
        ('x.track("a.b", {**payload})', "글자 그대로"),
        ('x.track("a.b", properties={"result_count": 1})', "글자 그대로"),
    ],
)
def test_a_call_outside_the_declaration_is_a_violation(repo, line, reason):
    assert any(reason in one for one in send(repo, line))


def test_a_declared_event_nobody_sends_is_a_violation(repo):
    assert any("보내는 코드가 없다" in one for one in send(repo, "pass"))


def test_a_frontend_event_sent_by_the_server_is_a_violation(repo):
    declare(repo, owner="frontend")
    assert any("서버가 보내는 이벤트가 아니다" in one for one in send(repo, 'x.track("a.b", {})'))


@pytest.mark.parametrize("text", ["", "본문에서 `a.b`를 말한다\n", "| 비율 | `a.b` ÷ 2 |\n"])
def test_an_event_missing_from_the_document_table_is_a_violation(repo, text):
    (repo / checker.DOCUMENT).write_text(text, encoding="utf-8")
    found = send(repo, 'x.track("a.b", {"result_count": 1})')
    assert any("이벤트 표에 `a.b`이 없다" in one for one in found)


def test_names_the_profile_refuses_are_refused_here_too(repo):
    declare(repo, prop="phone_count")
    found = send(repo, 'x.track("a.b", {"phone_count": 1})')
    assert any("phone" in one for one in found)


def test_an_unreadable_input_is_a_violation_not_a_pass(repo):
    (repo / "pipelines" / "product_events.toml").unlink()
    assert checker.check_repo(repo)
    declare(repo)
    (repo / "src/core/services/account/profile.py").unlink()
    assert checker.check_repo(repo)
