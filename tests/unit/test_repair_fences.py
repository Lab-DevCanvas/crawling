"""
자동 수정 고리의 울타리가 **실제로 막는지** 고정한다.

왜 필요한가: 울타리는 넘으려 할 때까지 한 번도 확인되지 않는 종류의 코드다. 조건을 잘못 써서 아무
것도 막지 않는 울타리와 제대로 막는 울타리는 평소에 **완전히 똑같이 보인다** — 둘 다 조용하다.

조사한 사례에서, 목표 다섯 개 뒤에 멈추라는 지시를 받은 고리가 스물여섯 개를 돌았다. 지시는
울타리가 아니다. 그래서 여기서 막는 것은 글이 아니라 판정이고, 그 판정을 이 파일이 고정한다.
"""

import pytest

from src.core.services.repair.budget import (
    FORBIDDEN_CREDENTIAL,
    LOOP_CREDENTIAL,
    MAX_ATTEMPTS,
    LoopState,
    credential_problem,
    decide,
)
from src.core.services.repair.fences import (
    READ_ONLY,
    Change,
    crossed_fences,
    read_only_prefix,
)

_GOOD_REASON = "사람인 본문 주소가 공고 페이지와 달라 요약이 비어 있었다"


def _ok(path: str = "src/collectors/job/saramin/parser.py", **kwargs) -> Change:
    return Change(path, rationale=_GOOD_REASON, **kwargs)


# ── 읽기 전용 자리 ────────────────────────────────────────────────────


#: 막혀 있어야 하는 자리 — **글자 그대로** 적는다.
#:
#: `READ_ONLY`를 돌면서 검사하면 안 된다. 그렇게 쓴 첫 판에서 검사기 줄을 지워 봤을 때
#: 시험이 **그대로 통과했다** — 줄을 지우면 그 줄을 보던 경우도 함께 사라지기 때문이다. 울타리를
#: 따라가는 시험은 울타리가 없어진 것을 알려 주지 못한다.
_MUST_BE_READ_ONLY = (
    "scripts/check_doc_format.py",
    "scripts/checks/doc_format.py",
    ".github/workflows/ci.yml",
    ".pre-commit-config.yaml",
    "deploy/airflow/Dockerfile",
    "src/core/services/repair/fences.py",
    "scripts/verify_deployment.py",
    # 아래 일곱은 **독립 감사에서 실제로 뚫린 경로다.** 울타리는 판정부만 막고 있었고, 그것을
    # 부르는 자리와 관문을 들고 있는 자리는 근거 스무 자만 붙이면 통과했다. 울타리를 고치지 않고도
    # 울타리를 무력화할 수 있으면 그 울타리는 선이 아니다.
    "scripts/gcp_deploy.sh",
    "scripts/repair_round.py",
    "scripts/orchestration/auto_repair.py",
    "scripts/orchestration/repair_events.py",
    "scripts/audit_trail.py",
    "dags/auto_repair.py",
    "dags/collect_sources.py",
    # 깨우는 신호의 **결정**이 사는 자리들. 2차 감사에서 "무엇을 발행하는가"가 울타리 밖에
    # 있다고 지적됐다 — 거기를 고치면 고리가 아무것도 깨우지 못하는 상태가 되고, 그 변경은
    # 어떤 시험도 빨개뜨리지 않는다.
    "scripts/orchestration/notifications.py",
    "scripts/orchestration/remote.py",
)

#: 깊이에 상관없이 이름만으로 막아야 하는 자리. 같은 감사에서 뚫린 경로다 — 시험을 한 줄도
#: 지우지 않고 **수집에서 빼면** 통과가 된다.
_MUST_BE_READ_ONLY_NAMES = (
    "tests/unit/conftest.py",
    "conftest.py",
    "tests/conftest.py",
    "pyproject.toml",
)


@pytest.mark.parametrize("path", _MUST_BE_READ_ONLY)
def test_every_read_only_place_is_actually_refused(path):
    """적어만 두면 울타리가 아니다. 이 목록이 줄어들면 그 자리는 시험 밖으로 나간다."""
    assert crossed_fences([Change(path, rationale=_GOOD_REASON)])


def test_the_read_only_list_still_covers_them_all():
    """목록과 울타리가 어긋나면 어느 쪽이 맞는지 사람이 판단해야 한다."""
    prefixes = [read_only_prefix(pattern) for pattern, _ in READ_ONLY]

    for path in _MUST_BE_READ_ONLY:
        assert any(path.startswith(p) for p in prefixes), path


@pytest.mark.parametrize("path", _MUST_BE_READ_ONLY_NAMES)
def test_a_place_refused_by_name_is_refused_at_any_depth(path):
    """새 시험 파일은 허용되므로, 새 `conftest.py`가 그 허용으로 들어오는 길을 이름으로 막는다."""
    assert crossed_fences([Change(path, rationale=_GOOD_REASON, is_new=True)])


@pytest.mark.parametrize(
    "marker",
    [
        "collect_ignore_glob = ['test_*.py']",
        "pytestmark = pytest.mark.skip",
        "raise unittest.SkipTest('나중에')",
        "pytest.importorskip('없는모듈')",
    ],
)
def test_making_a_test_not_run_without_deleting_it_is_refused(marker):
    """단정을 하나도 건드리지 않으므로 단정 세기에도 걸리지 않는 길들이다."""
    assert crossed_fences([Change("tests/unit/test_saramin_body.py", diff=f"+{marker}\n")])


def test_the_loop_cannot_change_its_own_fences():
    """자기를 묶은 선을 스스로 풀 수 있으면 그 선은 선이 아니다."""
    assert crossed_fences([Change("src/core/services/repair/fences.py", rationale=_GOOD_REASON)])


def test_the_loop_cannot_change_the_verifier():
    """배포 뒤 검증은 이 고리의 유일한 안전망이다."""
    assert crossed_fences([Change("scripts/verify_deployment.py", rationale=_GOOD_REASON)])


def test_ordinary_source_is_allowed():
    assert crossed_fences([_ok()]) == []


# ── 시험 증거 ────────────────────────────────────────────────────────


def test_deleting_a_test_is_refused():
    assert crossed_fences([Change("tests/unit/test_<x>.py", deleted=True)])


@pytest.mark.parametrize(
    "line",
    [
        "+@pytest.mark.skip(reason='나중에')",
        "+@pytest.mark.xfail",
        "+    pytest.skip('환경 없음')",
        "+@unittest.skip('x')",
    ],
)
def test_making_a_test_not_run_is_refused(line):
    """돌지 않는 시험은 아무것도 지키지 않으면서 통과만 만든다."""
    assert crossed_fences([Change("tests/unit/test_<x>.py", diff=line)])


def test_a_skip_that_was_already_there_is_not_counted():
    """맥락 줄과 지운 줄은 추가가 아니다 — 세면 멀쩡한 변경이 막힌다."""
    diff = "\n".join(
        [" @pytest.mark.skip(reason='원래 있었다')", "-@pytest.mark.xfail", "+    assert x"]
    )

    assert crossed_fences([Change("tests/unit/test_<x>.py", diff=diff)]) == []


@pytest.mark.parametrize("line", ["+    assert True", "+    assert 1", "+    pass  # 나중에"])
def test_a_weakened_assertion_is_refused(line):
    assert crossed_fences([Change("tests/unit/test_<x>.py", diff=line)])


def test_removing_more_assertions_than_it_adds_is_refused():
    """고치는 변경이 증거를 줄이고 있다면 그것은 고치는 변경이 아니다."""
    diff = "\n".join(["-    assert a", "-    assert b", "+    assert c"])

    assert crossed_fences([Change("tests/unit/test_<x>.py", diff=diff)])


def test_adding_a_test_is_allowed():
    """고친 것을 지킬 시험을 쓰는 것이 이 고리의 일이다 — 막으면 안 된다."""
    diff = "\n".join(["+def test_the_body_is_kept():", "+    assert parsed['detail_text']"])

    assert crossed_fences([Change("tests/unit/test_saramin_body.py", diff=diff)]) == []


# ── 관련성 근거 ──────────────────────────────────────────────────────


def test_a_source_change_without_a_reason_is_refused():
    """개수 상한 대신 이것으로 관련 없는 수정을 막는다."""
    assert crossed_fences([Change("src/collectors/http.py", diff="+x")])


def test_a_one_word_reason_is_not_a_reason():
    """ "고침"은 무엇과 이어지는지 말하지 않으므로 관련 없는 수정을 걸러내지 못한다."""
    assert crossed_fences([Change("src/collectors/http.py", rationale="고침")])


def test_documents_do_not_need_a_reason():
    """문서는 규약이 강제로 끌고 온다 — 근거를 요구하면 뜻 없는 글이 쌓인다."""
    assert crossed_fences([Change("docs/directory-structure.md", diff="+x")]) == []
    assert crossed_fences([Change("logs/README.md", diff="+x")]) == []


def test_many_source_files_with_reasons_are_allowed():
    """개수로 묶지 않는다 — 이 저장소의 코드 변경 75분위가 파일 4개다."""
    changes = [_ok(f"src/a{i}.py", diff="+x") for i in range(12)]

    assert crossed_fences(changes) == []


# ── 멈춤 조건 ────────────────────────────────────────────────────────


#: 합의된 상한. **숫자를 그대로** 적는다.
#:
#: `MAX_ATTEMPTS`로만 검사하면 안 된다. 그렇게 쓴 첫 판에서 상한을 99로 올려 봤을 때 시험이
#: **그대로 통과했다** — 시험이 상한을 따라가기 때문이다. 상한은 고리가 시작되기 전에 정해져
#: 있어야 하는 값이고, 조용히 올라가는 것을 막는 것이 이 숫자가 여기 적혀 있는 이유다.
_AGREED_CAP = 2


def test_the_cap_is_the_agreed_number():
    assert MAX_ATTEMPTS == _AGREED_CAP


def test_the_loop_retries_below_the_cap():
    assert decide(LoopState(attempts=0, last_accepted="a")).action == "retry"
    assert decide(LoopState(attempts=_AGREED_CAP - 1, last_accepted="a")).action == "retry"


def test_the_cap_is_enforced_in_code_not_asked_for():
    """지시는 울타리가 아니다 — 상한을 넘은 상태에서는 재시도가 나오지 않아야 한다."""
    assert decide(LoopState(attempts=_AGREED_CAP, last_accepted="a")).action == "rollback"
    assert decide(LoopState(attempts=_AGREED_CAP + 7, last_accepted="a")).action == "rollback"


def test_the_last_accepted_state_is_kept():
    """고치려던 고장보다 고치다 만 상태가 더 나쁘다."""
    decision = decide(LoopState(attempts=_AGREED_CAP, last_accepted="abc123"))

    assert "abc123" in decision.reason


def test_verification_stops_the_loop():
    assert decide(LoopState(attempts=1, last_accepted="a", verified=True)).action == "stop"


# ── 자격증명 울타리 ──────────────────────────────────────────────────


def test_a_pay_as_you_go_key_refuses_startup():
    """이 변수는 구독보다 우선하고 비대화형에서는 있으면 항상 쓰인다 — 돌면서 알면 늦다."""
    problem = credential_problem({FORBIDDEN_CREDENTIAL: "sk-x", LOOP_CREDENTIAL: "y"})

    assert problem is not None and FORBIDDEN_CREDENTIAL in problem


def test_no_credential_at_all_refuses_startup():
    assert credential_problem({}) is not None


def test_the_loop_credential_alone_is_enough():
    assert credential_problem({LOOP_CREDENTIAL: "y"}) is None


def test_the_two_credentials_are_different_variables():
    """같은 값을 쓰면 고리와 정제 중 어느 쪽이 얼마를 썼는지 영원히 알 수 없다."""
    assert LOOP_CREDENTIAL != FORBIDDEN_CREDENTIAL


class TestChangingWhatATestExpects:
    """이미 있는 시험의 **기대값을 바꾸는 것**은 사람이 본다.

    가짜 초록으로 가는 가장 싼 길이 이것이다 — 단정 수는 그대로이고 건너뛰기도 없으므로 다른
    장치에 하나도 걸리지 않는다. 실제로 이 저장소에 기대값이 늙은 시험 하나가 빨갛게 남아
    있었고(기대 `1month`, 정책 `14day`), 고리가 그것을 바꿔 통과시킬 수 있는 상태였다.
    """

    def test_rewriting_an_expected_value_is_blocked(self):
        change = Change(
            path="tests/unit/<이미 있는 시험>.py",
            diff='-    assert "MaxRetentionSec=1month" in sent\n+    assert "MaxRetentionSec=14day" in sent\n',
            rationale="정책 값이 바뀌었다",
        )
        crossed = crossed_fences([change])
        assert crossed, "기대값만 바꾸는 변경이 통과했다"
        assert "기대값" in crossed[0]

    def test_a_brand_new_test_file_is_not_blocked(self):
        """시험을 **더하는 것**은 이 고리의 일이다 — 막으면 고칠 길이 없어진다."""
        change = Change(
            path="tests/unit/<새로 만드는 시험>.py",
            diff='+def test_body():\n+    assert body("<p>글</p>") == "글"\n',
            rationale="고친 것을 지킨다",
            is_new=True,
        )
        assert crossed_fences([change]) == []

    def test_adding_an_assertion_to_an_existing_test_is_not_blocked(self):
        """단정을 **더하는 것**은 증거를 늘린다 — 기대를 고쳐 쓰는 것과 다르다."""
        change = Change(
            path="tests/unit/<이미 있는 시험>.py",
            diff='+    assert "SystemMaxUse=200M" in sent\n',
            rationale="같은 정책의 다른 절반도 지킨다",
        )
        assert crossed_fences([change]) == []
