"""
고리를 깨우는 기계용 이벤트 — 발행과 읽기.

사람용 알림 문구를 파싱하지 않기로 한 설계가 지켜지려면 **값이 실제로 발행되어야** 한다.
여기서 보는 것은 그 발행이 예외 하나에서 분류가 쓸 값을 전부 꺼내는가, 그리고 같은 이벤트로
두 번 깨어나지 않는가다.
"""

from __future__ import annotations

import json

from scripts.orchestration import repair_events
from src.shared.errors.base import ValidationError


def _raise_and_catch(error: BaseException) -> BaseException:
    try:
        raise error
    except BaseException as caught:  # noqa: BLE001 — 역추적을 붙이는 것이 목적이다
        return caught


class TestWhatOneEventCarries:
    def test_an_app_error_carries_the_values_the_rule_judges_by(self):
        event = repair_events.from_exception(
            _raise_and_catch(ValidationError("본문이 비었다")), trace_id="t-1"
        )
        assert event["code"]
        assert event["http_status"] == 400
        assert event["trace_id"] == "t-1"

    def test_an_exception_outside_the_hierarchy_is_published_too(self):
        """계층 밖에서 터진 것도 감지 범위다 — 화이트리스트를 두지 않는다."""
        event = repair_events.from_exception(_raise_and_catch(KeyError("rec_idx")))
        assert event["exception"] == "KeyError"
        assert event["code"] == ""
        assert event["http_status"] is None

    def test_missing_values_are_left_missing_not_guessed(self):
        """채워 넣으면 분류가 추측 위에 선다."""
        event = repair_events.from_exception(_raise_and_catch(RuntimeError("터짐")))
        assert event["details"] is None

    def test_the_frame_where_it_broke_comes_first(self):
        event = repair_events.from_exception(_raise_and_catch(RuntimeError("터짐")))
        frames = event["frames"]
        assert frames
        assert frames[0]["function"] == "_raise_and_catch"

    def test_repo_files_are_recorded_relative_to_the_root(self):
        """경로가 절대 경로로 남으면 맥락을 모으는 쪽이 저장소 안 파일을 밖으로 본다."""
        event = repair_events.from_exception(_raise_and_catch(RuntimeError("터짐")))
        assert event["frames"][0]["file"].startswith("tests/")


class TestNotWakingTwiceOnTheSameEvent:
    def test_a_published_event_is_read_once(self, tmp_path):
        ledger = tmp_path / "events.jsonl"
        marker = tmp_path / "events.read"
        repair_events.publish({"code": "A"}, ledger)
        assert len(repair_events.unread(ledger, marker)) == 1
        repair_events.mark_read(1, ledger, marker)
        assert repair_events.unread(ledger, marker) == []

    def test_an_event_published_after_the_mark_is_seen(self, tmp_path):
        ledger = tmp_path / "events.jsonl"
        marker = tmp_path / "events.read"
        repair_events.publish({"code": "A"}, ledger)
        repair_events.mark_read(1, ledger, marker)
        repair_events.publish({"code": "B"}, ledger)
        assert [event["code"] for _, event in repair_events.unread(ledger, marker)] == ["B"]

    def test_a_broken_line_does_not_block_the_queue_forever(self, tmp_path):
        """깨진 줄은 건너뛰되 **줄 수로** 센다 — 이벤트 수로 세면 그 뒤 이벤트가 매 회차 다시
        읽힌다(깨진 줄 하나가 표식을 영원히 한 칸 뒤에 묶어 둔다)."""
        ledger = tmp_path / "events.jsonl"
        marker = tmp_path / "events.read"
        ledger.write_text("{깨진 줄\n" + json.dumps({"code": "B"}) + "\n", encoding="utf-8")
        waiting = repair_events.unread(ledger, marker)
        assert [event["code"] for _, event in waiting] == ["B"]
        # 그 이벤트는 **둘째 줄**이다. 집었으면 표식이 두 줄 앞으로 가야 한다.
        assert waiting[0][0] == 2
        repair_events.mark_read(waiting[0][0], ledger, marker)
        assert repair_events.unread(ledger, marker) == []

    def test_the_events_a_round_did_not_pick_are_not_lost(self, tmp_path):
        """한 회차가 하나만 집는 설계와 겹쳐 나머지가 사라지던 자리다 — 유실은 아무것도
        실패시키지 않으므로 드러나지 않는다."""
        ledger = tmp_path / "events.jsonl"
        marker = tmp_path / "events.read"
        for code in ("A", "B", "C"):
            repair_events.publish({"code": code}, ledger)
        repair_events.mark_read(1, ledger, marker)
        assert [event["code"] for _, event in repair_events.unread(ledger, marker)] == ["B", "C"]
        repair_events.mark_read(1, ledger, marker)
        assert [event["code"] for _, event in repair_events.unread(ledger, marker)] == ["C"]

    def test_the_marker_never_runs_past_what_was_published(self, tmp_path):
        ledger = tmp_path / "events.jsonl"
        marker = tmp_path / "events.read"
        repair_events.publish({"code": "A"}, ledger)
        assert repair_events.mark_read(99, ledger, marker) == 1

    def test_no_ledger_yet_is_not_an_error(self, tmp_path):
        assert repair_events.unread(tmp_path / "none.jsonl", tmp_path / "m") == []


class TestPublishingNeverBreaksTheAlertPath:
    def test_an_unwritable_place_returns_false_instead_of_raising(self, tmp_path):
        """이 호출은 실패를 알리는 길 위에 있다 — 여기서 터지면 사람용 알림도 함께 잃는다."""
        blocked = tmp_path / "file.txt"
        blocked.write_text("나는 파일이다", encoding="utf-8")
        assert repair_events.publish({"code": "A"}, blocked / "under" / "e.jsonl") is False


class TestTheCrashPathPublishes:
    def test_the_crash_callback_publishes_a_machine_event(self, tmp_path, monkeypatch):
        """발행이 죽음 경로에 실제로 걸려 있는가 — 걸려 있지 않으면 고리는 영원히 깨어나지 않는다."""
        from scripts.orchestration import notifications

        published: list[dict[str, object]] = []
        monkeypatch.setattr(
            notifications.repair_events,
            "publish",
            lambda event, ledger=None: published.append(event) or True,
        )
        monkeypatch.setattr(notifications, "notify_incident", lambda *a, **k: None)
        monkeypatch.setattr(notifications, "notify", lambda *a, **k: None)
        monkeypatch.setattr(notifications, "log_incident", lambda *a, **k: None)
        monkeypatch.setattr(notifications, "history_lines", lambda *a, **k: [])
        import logging

        send = notifications.crash_alert(
            notifications.WebhookTarget(url=""), logging.getLogger(__name__)
        )
        send({"task": None, "exception": _raise_and_catch(RuntimeError("터짐"))})
        assert published and published[0]["exception"] == "RuntimeError"


class TestWhatWakesTheLoopFromACollectionFailure:
    """수집 실패가 고리를 **실제로** 깨우는가.

    손으로 쓴 요약 표를 넣는 시험은 이 종류의 어긋남을 영원히 잡지 못한다 — 한때 이벤트가
    요약에 없는 키(`"records"`)를 읽어 프레임이 언제나 비었고, 프레임이 없으면 고리는 터진
    자리를 모르니 매번 손대지 않기로 했다. 침묵이 초록 알림으로 바뀐 것뿐이었다. 그래서 이
    시험은 **`summarize()`가 만든 진짜 요약**을 입력으로 쓴다.
    """

    def _summary(self, output: str):
        from scripts.orchestration.containers import SourceOutcome, summarize

        return summarize(
            [
                SourceOutcome(
                    source="bokjiro", exit_code=1, collected=0, status="FAILED", output=output
                ),
                SourceOutcome(
                    source="campuspick", exit_code=0, collected=12, status="OK", output=""
                ),
            ]
        )

    def test_the_event_carries_the_frame_the_traceback_names(self):
        traceback = (
            "Traceback (most recent call last):\n"
            '  File "/repo/src/collectors/government_policy/bokjiro/bokjiro.py", line 42, in body\n'
            '    return soup.select_one(".cont").text\n'
            "AttributeError: 'NoneType' object has no attribute 'text'\n"
        )
        event = repair_events.failure_event(self._summary(traceback))
        assert event is not None
        assert event["frames"], "프레임이 비면 고리는 손대지 않기로 한다"
        first = event["frames"][0]
        # 컨테이너의 `/repo/...`가 이 저장소의 자리로 옮겨져야 고리가 그 파일을 찾는다.
        assert first["file"] == "src/collectors/government_policy/bokjiro/bokjiro.py"
        assert first["function"] == "body"

    def test_the_event_carries_the_per_source_kind(self):
        """상한에 걸려 죽은 수집은 코드를 고쳐서 낫지 않는다 — 그 구분이 값에 있어야 한다."""
        event = repair_events.failure_event(self._summary("죽었다"))
        assert event is not None
        assert event["details"]["sources"]["bokjiro"]["exit_code"] == 1
        assert "campuspick" not in event["details"]["sources"]

    def test_a_round_where_nothing_failed_wakes_nobody(self):
        from scripts.orchestration.containers import SourceOutcome, summarize

        summary = summarize(
            [SourceOutcome(source="bokjiro", exit_code=0, collected=3, status="OK")]
        )
        assert repair_events.failure_event(summary) is None


class TestAFailureWithALimit:
    """메모리·시간 상한에 걸린 수집은 예외가 없다. 남은 출력과 수집기 파일로 고칠 자리를 알린다."""

    _DUMP = (
        "[limit_watch] 메모리 310MB / 상한 400MB — 실행하던 자리:\n"
        "Current thread 0x1 (most recent call first):\n"
        '  File "/app/src/collectors/http.py", line 9 in early\n'
        "[limit_watch] 메모리 370MB / 상한 400MB — 실행하던 자리:\n"
        "Current thread 0x1 (most recent call first):\n"
        '  File "/usr/lib/python3.13/re/__init__.py", line 1 in finditer\n'
        '  File "/app/src/collectors/job/jobkorea/rsc.py", line 30 in job_queries\n'
        '  File "/app/scripts/run_collectors.py", line 200 in _run_one\n'
    )

    @staticmethod
    def _event(*rows: tuple[str, int, str]):
        from scripts.orchestration.containers import SourceOutcome, summarize

        event = repair_events.failure_event(
            summarize([SourceOutcome(source=s, exit_code=c, output=o) for s, c, o in rows])
        )
        assert event is not None
        return event

    def test_the_last_dump_gives_the_place(self):
        event = self._event(("jobkorea", 137, self._DUMP))

        assert event["frames"][0] == {
            "file": "src/collectors/job/jobkorea/rsc.py",
            "line": 30,
            "function": "job_queries",
        }
        assert event["details"]["sources"]["jobkorea"]["limit"] == "memory"
        assert "370MB" in event["details"]["sources"]["jobkorea"]["output_tail"]

    def test_no_output_still_points_at_the_collector(self):
        event = self._event(("youthcenter", 124, ""))

        assert event["details"]["sources"]["youthcenter"]["limit"] == "time"
        assert [frame["file"] for frame in event["frames"]] == [
            "src/collectors/government_policy/youthcenter/youthcenter.py"
        ]

    def test_one_deep_source_does_not_hide_another(self):
        deep = "".join(f'  File "/app/src/a{n}.py", line 1, in f\n' for n in range(50))
        event = self._event(("jobkorea", 1, deep), ("youthcenter", 124, ""))

        files = [frame["file"] for frame in event["frames"]]
        assert "src/collectors/government_policy/youthcenter/youthcenter.py" in files[:2]

    def test_secrets_in_the_output_do_not_reach_the_event(self):
        event = self._event(("youthcenter", 1, "GET /list?apiKeyNm=abcdef123456&page=1"))

        assert "abcdef123456" not in str(event)
