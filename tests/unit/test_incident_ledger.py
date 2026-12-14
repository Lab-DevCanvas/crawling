"""사고 이력 — **같은 고장이 몇 번째인가**를 말할 수 있어야 한다.

이 검사가 지키는 것: 셈이 틀리는 것보다, 셈 때문에 **알림이 막히는 것**이 나쁘다. 그래서
"쓸 수 없는 자리", "깨진 줄", "보존 기간을 넘긴 줄"에서 무엇이 되는지를 함께 본다.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

import pytest

from scripts.orchestration import incidents

CRAWLING_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def ledger(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """시험용 이력 파일. 기본 경로를 가로채 **기계의 파일을 건드리지 않는다.**

    기본값을 바꾸는 이유: 부르는 자리마다 경로를 넘기게 하면 배선이 그 경로를 들고 다녀야
    하고, 알림을 보내는 모든 자리가 그 배선이 된다.
    """
    path = tmp_path / "state" / "incidents.jsonl"
    monkeypatch.setattr(incidents, "DEFAULT_LEDGER", path)
    return path


def _at(day: str, hour: int = 9) -> dt.datetime:
    return dt.datetime.fromisoformat(f"{day}T{hour:02d}:00:00+00:00")


def test_the_first_one_says_nothing(ledger: Path):
    """처음인 고장에 '1번째'를 붙이면 모든 알림에 소음이 한 줄 는다."""
    first = incidents.record(signature="KeyError:abc", title="수집 실패", now=_at("2026-12-01"))

    assert first.nth == 1
    assert first.headline == ""
    assert ledger.is_file()


def test_the_same_fingerprint_is_counted(ledger: Path):
    for day in ("2026-12-01", "2026-12-02", "2026-12-03"):
        last = incidents.record(signature="KeyError:abc", title="수집 실패", now=_at(day))

    assert last.nth == 3
    assert last.days_seen == 3
    assert last.first_seen == "2026-12-01"
    assert "3번째" in last.headline


def test_a_different_fingerprint_is_a_different_count(ledger: Path):
    incidents.record(signature="KeyError:abc", title="가", now=_at("2026-12-01"))
    other = incidents.record(signature="TimeoutError:xyz", title="나", now=_at("2026-12-01"))

    assert other.nth == 1


def test_old_lines_stop_counting(ledger: Path):
    """보존 기간을 넘긴 고장을 계속 세면 '100번째'가 되고, 그 숫자는 아무 뜻이 없다."""
    stale = _at("2026-01-01")
    incidents.record(signature="KeyError:abc", title="오래된 것", now=stale)

    now = incidents.record(signature="KeyError:abc", title="지금 것", now=_at("2026-12-01"))

    assert now.nth == 1


def test_writing_never_rewrites_the_file(ledger: Path):
    """적는 쪽은 **덧붙이기만** 한다.

    전에는 보존 기간을 넘긴 줄이 있는 날에만 파일을 다시 썼는데, 바로 그 날이 줄을 잃는
    날이었다: 동시에 알리는 두 작업 중 하나가 읽은 뒤 다른 하나가 쓰면 먼저 쓴 줄이 통째로
    사라진다. 사라지는 것이 **실패 기록**이라, 사라졌다는 사실조차 남지 않는다.

    그래서 오래된 줄이 있어도 적는 쪽은 그것을 건드리지 않는다. 읽는 쪽이 기간으로 거르므로
    판단은 그대로다.
    """
    incidents.record(signature="KeyError:abc", title="오래된 것", now=_at("2026-01-01"))
    incidents.record(signature="KeyError:abc", title="지금 것", now=_at("2026-12-01"))

    body = ledger.read_text(encoding="utf-8")

    assert "오래된 것" in body, "적는 쪽이 파일을 다시 썼다 — 동시에 쓴 줄을 잃는 경로다"
    assert "지금 것" in body


def test_pruning_drops_what_is_too_old(ledger: Path):
    """지우는 일은 하루 한 번 한 곳에서만 한다. 그 한 곳이 실제로 지우는지 — 지우지 않으면
    이력이 조용히 늘고, 그 늘어남은 실패를 알리는 길 위에 있다.
    """
    incidents.record(signature="KeyError:abc", title="오래된 것", now=_at("2026-01-01"))
    incidents.record(signature="KeyError:abc", title="지금 것", now=_at("2026-12-01"))

    dropped = incidents.prune(ledger)

    body = ledger.read_text(encoding="utf-8")
    assert dropped == 1
    assert "오래된 것" not in body
    assert "지금 것" in body, "지울 것과 남길 것을 가르지 못했다"


def test_pruning_nothing_leaves_the_file_alone(ledger: Path):
    """버릴 것이 없으면 파일을 다시 쓰지 않는다 — 쓸 이유가 없는 쓰기는 줄을 잃을 기회만
    만든다."""
    incidents.record(signature="KeyError:abc", title="지금 것", now=_at("2026-12-01"))
    before = ledger.read_text(encoding="utf-8")

    assert incidents.prune(ledger) == 0
    assert ledger.read_text(encoding="utf-8") == before


def test_a_broken_line_does_not_stop_the_count(ledger: Path):
    """한 줄이 깨졌다고 알림 경로가 막히면, 고장 하나가 둘이 된다."""
    ledger.parent.mkdir(parents=True)
    ledger.write_text("{이건 JSON이 아니다\n", encoding="utf-8")

    outcome = incidents.record(signature="KeyError:abc", title="수집 실패", now=_at("2026-12-01"))

    assert outcome.nth == 1


def test_an_unwritable_ledger_still_answers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """쓸 수 없으면 세는 일을 포기한다 — 알림은 나가야 한다."""
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("", encoding="utf-8")
    monkeypatch.setattr(incidents, "DEFAULT_LEDGER", blocker / "incidents.jsonl")

    outcome = incidents.record(signature="KeyError:abc", title="수집 실패")

    assert outcome.nth == 1
    assert outcome.headline == ""


def _write(ledger: Path, rows: list[dict[str, str]]) -> None:
    ledger.parent.mkdir(parents=True, exist_ok=True)
    ledger.write_text(
        "".join(f"{json.dumps(row, ensure_ascii=False)}\n" for row in rows), encoding="utf-8"
    )


def test_the_digest_says_nothing_when_nothing_came_back(ledger: Path):
    """하루 한 장이 이미 '길이 살아 있다'를 말한다 — 같은 말을 두 통으로 보내지 않는다."""
    _write(ledger, [{"at": "2026-12-08T09:00:00+00:00", "signature": "a", "title": "한 번뿐"}])

    assert incidents.digest_lines(now=_at("2026-12-09")) == []


def test_the_digest_reports_what_came_back(ledger: Path):
    _write(
        ledger,
        [
            {
                "at": f"2026-12-0{day}T09:00:00+00:00",
                "signature": "a",
                "title": "사람인 실패",
                "dag": "collect_sources",
                "task": "collect",
            }
            for day in (5, 6, 7, 8)
        ],
    )

    lines = incidents.digest_lines(now=_at("2026-12-09"))

    assert lines, "나흘 연속 같은 고장을 말하지 않았다"
    assert "되돌아온 고장 1가지" in lines[0]
    assert "서로 다른 날 4일" in lines[1]
    assert "collect_sources.collect" in lines[1]


def test_many_in_one_day_also_counts_as_coming_back(ledger: Path):
    """하루에 세 번 이상이면 한 회차의 연쇄가 아니라 **계속 터지는 상태**다."""
    _write(
        ledger,
        [
            {"at": f"2026-12-08T0{hour}:00:00+00:00", "signature": "b", "title": "색인 실패"}
            for hour in (1, 2, 3)
        ],
    )

    assert incidents.digest_lines(now=_at("2026-12-09"))


def test_the_days_seen_order_wins(ledger: Path):
    """열흘 동안 매일 한 번이, 하루에 쉰 번보다 먼저 와야 한다 — 손댈 종류가 그쪽이다."""
    rows = [
        {"at": f"2026-12-08T{hour:02d}:00:00+00:00", "signature": "burst", "title": "한 회차 연쇄"}
        for hour in range(12)
    ]
    rows += [
        {"at": f"2026-12-0{day}T09:00:00+00:00", "signature": "daily", "title": "매일 하나"}
        for day in (4, 5, 6, 7)
    ]
    _write(ledger, rows)

    lines = incidents.digest_lines(now=_at("2026-12-09"))

    assert "매일 하나" in lines[1], lines


def test_the_ledger_lives_where_a_deploy_cannot_erase_it():
    """이력은 **배포를 넘어 살아야 한다.** 보존 표는 90일을 적고 있고, 되돌아온 고장을 세는
    일("같은 지문 10번째")은 그 90일이 실제로 있을 때만 뜻이 있다.

    오케스트레이터 컨테이너에서 호스트로 이어진 자리는 하나뿐이다. 홈 디렉터리에 두었을 때
    이력은 배포마다 0으로 돌아갔고, 그러면 세 번째 재발도 늘 "처음"으로 보인다 — 셈이 1이어도
    알림은 정상으로 보이므로 그 거짓은 조용하다.
    """
    deploy = (CRAWLING_ROOT / "scripts" / "gcp_deploy_airflow.sh").read_text(encoding="utf-8")

    mounted = re.findall(r"-v '?\$\w+/\w+:([^' ]+)", deploy)
    assert mounted, "배포 스크립트에서 이어진 자리를 하나도 읽지 못했다 — 이 확인이 공회전한다"

    ledger = incidents.DEFAULT_LEDGER.as_posix()
    assert any(
        ledger.startswith(place.rstrip("/") + "/") for place in mounted if place != "/repo"
    ), f"이력({ledger})이 이어지지 않은 자리에 있다 — 이어진 자리: {mounted}"


def test_the_digest_reads_before_it_throws_away(ledger: Path):
    """**순서가 이 함수의 존재 이유다.** 먼저 버리면 그날 요약이 어제까지의 줄을 못 보고
    나간다 — 되돌아온 고장이 있었는데 "없다"로 조용해지는 것이 가장 비싼 결과다.

    보존 기간 안쪽의 같은 고장 둘과 기간을 넘긴 줄 하나를 두고, 요약이 안쪽 둘을 **보고도**
    묵은 줄이 버려졌는지 본다. 순서가 뒤집히면 둘 중 하나가 깨진다.
    """
    incidents.record(signature="KeyError:abc", title="묵은 것", now=_at("2026-01-01"))
    incidents.record(signature="KeyError:abc", title="되돌아온 것", now=_at("2026-11-30"))
    incidents.record(signature="KeyError:abc", title="또 왔다", now=_at("2026-12-01"))

    lines, dropped = incidents.digest_and_prune(now=_at("2026-12-01"), ledger=ledger)

    assert dropped == 1, "묵은 줄을 버리지 않았다"
    assert lines, "되돌아온 고장을 요약이 보지 못했다 — 읽기 전에 버렸을 수 있다"
    assert "묵은 것" not in ledger.read_text(encoding="utf-8")
