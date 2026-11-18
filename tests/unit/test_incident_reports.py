"""알림 하나로 **손을 쓸 수 있는가** — 사고 보고가 담는 것.

## 왜 이 확인이 필요한가

알림이 가는 것만으로는 부족하다. 한동안 이 저장소의 알림은 "색인 실행이 종료 코드 1로 끝났다"
또는 역추적의 마지막 여섯 줄만 실어 보냈고, 그 글로 할 수 있는 일은 "그 기계의 로그를 보러
가라"뿐이었다 — 그러면 알림이 하는 일이 깨우기밖에 없고, 사람은 알림을 보고도 미룬다.

여기서 고정하는 것은 **그 글에 무엇이 들어 있는가**다. 들어 있는지를 기계가 보지 않으면,
어느 자리에서 역추적이 비어도 모든 확인이 초록이다.
"""

from __future__ import annotations

import pytest

from scripts.orchestration.diagnostics import (
    MASK,
    MAX_FRAMES,
    command_report,
    exception_report,
    redact,
)


def _raise_chain() -> BaseException:
    """감싸기 두 겹 — 실제 코드가 터지는 모양이다(원인은 가장 깊은 쪽에 있다)."""

    def deepest() -> None:
        raise KeyError("missing-field")

    def middle() -> None:
        try:
            deepest()
        except KeyError as error:
            raise ValueError("문서 모양이 맞지 않다") from error

    def outer() -> None:
        try:
            middle()
        except ValueError as error:
            raise RuntimeError("회차를 끝내지 못했다") from error

    try:
        outer()
    except RuntimeError as error:
        return error
    raise AssertionError("예외가 올라오지 않았다")


# ---------------------------------------------------------------------------
# 예외 보고
# ---------------------------------------------------------------------------
def test_the_summary_names_the_cause_not_only_the_wrapper():
    """겉의 예외만 적으면 **고칠 곳이 사라진다** — 감싸기는 보통 원인을 가린다."""
    report = exception_report(_raise_chain())
    body = "\n".join(report.summary)

    assert "RuntimeError" in body, "겉의 예외를 적지 않았다"
    assert "KeyError" in body, "원인 예외를 적지 않았다"
    assert "missing-field" in body, "원인이 말한 글을 적지 않았다"


def test_the_summary_carries_the_path_from_start_to_the_raise():
    """요구의 알맹이 — **어디서 시작해 어떻게 거기 닿았는가.**

    마지막 몇 줄만 보내던 때에는 "어디서 터졌는가"만 알 수 있었다. 원인은 보통 경로에 있다.
    """
    report = exception_report(_raise_chain())
    (path,) = [line for line in report.summary if line.startswith("부른 경로")]

    assert "→" in path, "경로가 한 칸만 담겼다"
    assert "deepest" in path, "터진 자리가 경로에 없다"


def test_the_full_text_is_the_untouched_traceback():
    """전문은 **자르지 않는다** — 잘린 자리가 하필 원인일 수 있다."""
    report = exception_report(_raise_chain(), context=("작업: index_changes.verify",))

    assert report.full.count("Traceback") >= 3, "사슬의 역추적이 모두 들어 있지 않다"
    assert "작업: index_changes.verify" in report.full, "맥락을 첨부에 적지 않았다"
    assert report.filename.endswith(".txt"), "첨부가 글 파일이 아니다"


def test_the_signature_groups_the_same_fault_and_separates_others():
    """같은 고장이 반복될 때 사람이 **같은 것인지** 알아야 한다."""

    def boom(message: str) -> BaseException:
        try:
            raise ValueError(message)
        except ValueError as error:
            return error

    first = exception_report(boom("a")).signature
    again = exception_report(boom("b")).signature

    assert first == again, "메시지만 다른 같은 자리가 다른 고장으로 보인다"
    assert exception_report(_raise_chain()).signature != first


def test_a_very_deep_stack_keeps_both_ends():
    """가운데를 줄인다 — **시작과 끝이 둘 다** 필요해서 한쪽을 버릴 수 없다."""

    def recurse(depth: int) -> None:
        if depth == 0:
            raise RuntimeError("바닥")
        recurse(depth - 1)

    try:
        recurse(MAX_FRAMES * 3)
    except RuntimeError as error:
        report = exception_report(error)

    (path,) = [line for line in report.summary if line.startswith("부른 경로")]
    assert "줄임" in path, "줄였다는 사실을 적지 않았다"
    assert "recurse" in path


def test_the_scrubber_is_the_one_that_was_handed_in():
    """가리는 규칙을 **두 벌로 만들지 않는다** — 서버는 이미 있는 한 벌을 넘긴다."""
    marks: list[str] = []

    def record_and_mask(text: str) -> str:
        marks.append(text)
        return text.replace("sesame", "[지움]")

    try:
        raise ValueError("열려라 sesame")
    except ValueError as error:
        report = exception_report(error, scrub=record_and_mask)

    assert marks, "넘긴 가리개를 쓰지 않았다"
    assert "sesame" not in "\n".join(report.summary)
    assert "sesame" not in report.full


# ---------------------------------------------------------------------------
# 가리기
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("text", "hidden"),
    [
        ("MONGODB_PASSWORD=hunter2hunter2", "hunter2hunter2"),
        ('{"api_key": "abcd-1234-efgh"}', "abcd-1234-efgh"),
        ("mongodb://taco:s3cr3tpass@host:27017/db", "s3cr3tpass"),
        ("Authorization=Bearer abcdefghijklmn", "abcdefghijklmn"),
    ],
)
def test_the_standard_library_scrubber_hides_the_usual_shapes(text, hidden):
    masked = redact(text)

    assert hidden not in masked
    assert MASK in masked, "가렸다는 사실을 남기지 않았다"


def test_scrubbing_does_not_empty_the_message():
    """가린다는 이유로 **내용을 지우지 않는다** — 알림이 빈약해지는 쪽이 더 큰 손해다."""
    masked = redact("source=youthcenter rows=42 token=abcdefghijklmn")

    assert "youthcenter" in masked
    assert "rows=42" in masked


def test_a_short_secret_is_not_substituted_everywhere():
    """짧은 값을 글자 그대로 지우면 **평범한 낱말까지 사라진다** — 가리려다 보고를 망친다."""
    masked = redact("자리표시자 test 를 쓰는 소스", ("test",))

    assert "test" in masked


# ---------------------------------------------------------------------------
# 명령 실패 보고 — 원격 실행에는 역추적이 없다
# ---------------------------------------------------------------------------
def test_a_failed_command_report_carries_both_streams():
    """원격 실행의 유일한 증거는 두 출력이다. 버리던 것이 "종료 코드 1"만 오던 원인이었다."""
    report = command_report(
        command="sudo docker compose run --rm indexer python scripts/run_search_sync.py --once",
        exit_code=1,
        stdout="준비 완료\n{'received': 3}",
        stderr='Traceback (most recent call last):\n  File "x.py", line 2\nValueError: 모양 불일치',
        context=("추적: index_changes-abc",),
    )
    summary = "\n".join(report.summary)

    assert "종료 코드: 1" in summary
    assert "ValueError: 모양 불일치" in summary, "실패 사유를 요약에 올리지 않았다"
    assert "준비 완료" in report.full and "Traceback" in report.full, "전문이 반쪽이다"
    assert "추적: index_changes-abc" in report.full


def test_a_command_report_without_output_still_says_what_happened():
    report = command_report(command="x", exit_code=137, stdout="", stderr="")

    assert "137" in "\n".join(report.summary)
    assert report.signature
