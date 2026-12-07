"""
평가 작업대 앱의 계약.

이 파일이 고정하는 것은 넷이다 — 화면이 뜨는가, 자기 스펙 경로가 **닫혀** 있는가, 접두사가
컨테이너 목록에서 오는가, 그리고 **원장에 쓰지 않는가**.

마지막 것을 구문 검사로 두지 않는 이유: 쓰기 호출은 `src/infra`에만 있고 라우터·서비스는 그
계층을 import할 수 없어, 작업대 코드를 구문으로 훑으면 쓰기 호출이 **항상 0건**이다. 그런 검사는
통과하지만 아무것도 막지 못한다. 그래서 쓰기를 **기록하는 저장소**를 꽂고 모든 경로를 눌러 본다.
"""

from __future__ import annotations

import mongomock
import pytest
from fastapi.testclient import TestClient

from src.api import workbench as workbench_app
from src.infra import db as db_module
from src.shared.config.containers import CONTAINERS

#: 작업대가 **절대 쓰지 않아야** 하는 컬렉션. 원장이 평가 도구 때문에 바뀌는 일이 원리적으로
#: 불가능해야 한다(docs/evaluation-workbench-plan.md 3절).
LEDGER_PREFIXES = ("common_activities", "raw_", "crawl_jobs", "search_")

_WORKBENCH = next(c for c in CONTAINERS if c.app == "src.api.workbench:app")
PREFIX = (_WORKBENCH.public_path or "").rstrip("/")


class _RecordingCollection:
    """쓰기를 기록하고 읽기는 그대로 넘기는 컬렉션."""

    _WRITES = (
        "insert_one",
        "insert_many",
        "update_one",
        "update_many",
        "replace_one",
        "delete_one",
        "delete_many",
        "find_one_and_update",
        "find_one_and_replace",
        "find_one_and_delete",
        "bulk_write",
        "drop",
    )

    def __init__(self, inner, name: str, log: list[str]):
        self._inner, self._name, self._log = inner, name, log

    def __getattr__(self, attr: str):
        if attr in self._WRITES:
            self._log.append(f"{self._name}.{attr}")
        return getattr(self._inner, attr)


class _RecordingDatabase:
    """컬렉션마다 기록 껍데기를 씌운 데이터베이스."""

    def __init__(self, inner, log: list[str]):
        self._inner, self._log = inner, log

    def __getitem__(self, name: str):
        return _RecordingCollection(self._inner[name], name, self._log)

    def __getattr__(self, attr: str):
        return getattr(self._inner, attr)


@pytest.fixture
def writes() -> list[str]:
    return []


@pytest.fixture
def client(writes, monkeypatch) -> TestClient:
    """작업대 앱의 TestClient — 운영 앱이 아니라 **이 앱**에 묶는다.

    공용 `client` fixture는 운영 앱(`src.api.main`)에 묶여 있어 작업대 경로를 받지 못한다.
    """
    database = mongomock.MongoClient()["workbench_test"]
    # 원장에 공고 하나를 둔다 — 기계 후보 제안이 훑을 것이 있어야 한다. **기록 껍데기를
    # 씌우기 전에** 넣는다: 껍데기를 거치면 이 준비 작업이 "원장에 쓴 호출"로 세어진다.
    database["raw_linkareer"].insert_one(
        {"source_native_id": "1", "title": "청년 전세 지원 사업", "summary": "서울 청년 주택"}
    )
    recording = _RecordingDatabase(database, writes)
    # 교체의 **열쇠는 원래 함수 객체**다. 먼저 attribute를 바꾸고 나서 그것을 열쇠로 쓰면,
    # 라우터가 import 시점에 붙잡은 원래 함수와 달라져 교체가 걸리지 않는다 — 그러면 시험이
    # 운영 저장소로 나간다(그물망이 실제로 그것을 잡았다).
    original_get_db = db_module.get_db
    monkeypatch.setattr(db_module, "get_db", lambda: recording)
    # **이 모듈이 들고 있는 이름도 바꾼다.** 이 앱은 기동할 때 `get_db()`를 자기 이름으로
    # 직접 부르는데(감사 원장), 그 호출은 위 두 줄에 걸리지 않는다 — 이름을 import 시점에
    # 붙잡았기 때문이다. 걸리지 않는 동안 감사 기록이 **실제 저장소로** 나갔고, 요청마다
    # 접속 시간제한(5초)을 기다려 이 파일 하나가 한 회차에 3분을 썼다. 더 나쁜 것은 그 쪽
    # 손잡이로 나간 쓰기는 아래 그물망(기록 껍데기)에 **보이지 않는다**는 점이다.
    monkeypatch.setattr(workbench_app, "get_db", lambda: recording)
    workbench_app.app.dependency_overrides[original_get_db] = lambda: recording
    with TestClient(workbench_app.app) as made:
        yield made
    workbench_app.app.dependency_overrides.clear()


def test_the_page_opens(client):
    response = client.get(PREFIX)

    assert response.status_code == 200
    assert "평가 작업대" in response.text


def test_the_page_knows_its_prefix_from_the_declaration(client):
    """화면이 자기 경로를 추측하면 nginx 설정이 바뀔 때 조용히 깨진다."""
    assert f'const PREFIX = "{PREFIX}"' in client.get(PREFIX).text


def test_health_answers_for_the_container_check(client):
    """배포 검증과 상시 검증이 컨테이너마다 이 경로를 두드린다."""
    body = client.get(f"{PREFIX}/health").json()

    assert body == {"status": "ok", "app": "workbench"}


def test_its_own_spec_paths_are_closed(client):
    """인증 없이 열린 앱이 자기 경로 전부를 공개하면, 그 목록이 곧 쓰기 경로의 안내가 된다."""
    for path in ("/docs", "/redoc", "/openapi.json", f"{PREFIX}/docs"):
        assert client.get(path).status_code == 404, path


def test_the_operations_spec_does_not_carry_workbench_paths():
    """작업대는 제품 표면이 아니다 — 공개 스펙과 SDK에 실리면 안 된다."""
    from src.api.main import app as operations

    assert not [route for route in operations.routes if PREFIX in getattr(route, "path", "")]


def test_nothing_the_workbench_serves_writes_to_the_ledger(client, writes):
    """원장이 평가 도구 때문에 바뀌는 일이 **원리적으로** 불가능해야 한다.

    질문을 쓰고 후보를 담고 판정까지 매기는 **흐름 전체**를 지나간다 — 읽기 경로만 눌러 보면
    쓰기가 생기는 자리를 지나치지 않는다.
    """
    for path in (
        PREFIX,
        f"{PREFIX}/health",
        f"{PREFIX}/dashboard/sources",
        f"{PREFIX}/api/overview",
    ):
        client.get(path)
    question_id = _write_question(client)
    client.post(f"{PREFIX}/api/questions/{question_id}/propose")
    client.post(
        f"{PREFIX}/api/questions/{question_id}/candidates",
        json={"item_id": "linkareer:1", "title": "x", "source": "linkareer", "by": "kim"},
    )
    client.post(
        f"{PREFIX}/api/questions/{question_id}/judgements",
        json={"item_id": "linkareer:1", "value": "O", "rationale": "맞다", "judged_by": "kim"},
    )

    offenders = [call for call in writes if call.startswith(LEDGER_PREFIXES)]
    assert not offenders, f"원장에 쓰는 호출이 있다: {offenders}"


def _write_question(client, *, author: str = "kim") -> str:
    response = client.post(
        f"{PREFIX}/api/questions",
        json={
            "text": "청년 주택 전세 지원 정책이 있어?",
            "intent": "주거 지원 질문에서 주택 정책이 빠지지 않는지 본다",
            "author": author,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["question_id"]


def test_a_question_is_written_as_a_draft_and_listed(client):
    question_id = _write_question(client)

    [row] = client.get(f"{PREFIX}/api/questions?viewer=lee").json()["questions"]
    assert (row["question_id"], row["status"], row["author"]) == (question_id, "draft", "kim")
    assert row["promotable"] is True


def test_the_author_cannot_promote_their_own_question_through_the_api(client):
    """목적은 한 사람의 편견이 정답집의 밑바닥이 되지 않게 하는 것이다."""
    question_id = _write_question(client, author="kim")

    response = client.post(f"{PREFIX}/api/questions/{question_id}/promote", json={"by": "KIM"})

    assert response.status_code == 400
    assert "작성자" in response.text


def test_someone_else_promotes_it(client):
    question_id = _write_question(client)

    response = client.post(f"{PREFIX}/api/questions/{question_id}/promote", json={"by": "lee"})

    assert response.json()["status"] == "approved"
    assert client.get(f"{PREFIX}/api/overview?viewer=lee").json()["gating_approved"] == 1


def test_a_question_without_intent_is_refused_by_the_schema(client):
    """의도가 없으면 판정이 갈릴 때 질문의 모호함인지 판단의 차이인지 가릴 수 없다."""
    response = client.post(
        f"{PREFIX}/api/questions", json={"text": "질문", "intent": "", "author": "kim"}
    )

    assert response.status_code == 422


def test_proposing_sweeps_the_raw_ledger(client):
    """색인이 아니라 원본 원장을 훑는다 — 기계가 못 찾는 것도 후보가 될 수 있어야 한다."""
    question_id = _write_question(client)

    added = client.post(f"{PREFIX}/api/questions/{question_id}/propose").json()["added"]

    detail = client.get(f"{PREFIX}/api/questions/{question_id}").json()
    assert added == 1
    assert [c["item_id"] for c in detail["candidates"]] == ["linkareer:1"]
    # 값 버튼은 선언에서 온다 — 화면이 값을 하드코딩하지 않게.
    assert detail["scale_values"] and detail["positive_values"]


def test_judging_an_unknown_item_is_refused(client):
    question_id = _write_question(client)

    response = client.post(
        f"{PREFIX}/api/questions/{question_id}/judgements",
        json={"item_id": "없음:1", "value": "O", "rationale": "이유", "judged_by": "kim"},
    )

    assert response.status_code == 400


def test_a_judgement_settles_the_candidate(client):
    question_id = _write_question(client)
    client.post(f"{PREFIX}/api/questions/{question_id}/propose")

    client.post(
        f"{PREFIX}/api/questions/{question_id}/judgements",
        json={
            "item_id": "linkareer:1",
            "value": "O",
            "rationale": "청년 전세 지원이라 맞는다",
            "judged_by": "kim",
        },
    )

    [candidate] = client.get(f"{PREFIX}/api/questions/{question_id}").json()["candidates"]
    assert candidate["state"] == "settled"
    assert candidate["judgements"][0]["judged_by"] == "kim"


def test_the_source_view_reads_the_ledger(client):
    """수집 현황은 운영 API에서 운영자 전용이다 — 작업대는 그것을 인증 없이 보여 준다."""
    response = client.get(f"{PREFIX}/dashboard/sources")

    assert response.status_code == 200
    assert "sources" in response.json()


def test_the_first_screen_opens_before_anyone_types_a_name(client):
    """이름을 적기 전에 진행도가 열린다 — 팀원이 가장 먼저 보는 화면이다.

    서버에서 실제로 500이 났다. 라우터를 지나는 시험으로 고정하는 이유: 규칙 단위 시험만으로는
    질의 매개변수의 기본값이 빈 문자열이라는 사실을 보지 못한다.
    """
    _write_question(client)

    response = client.get(f"{PREFIX}/api/overview")

    assert response.status_code == 200
    assert response.json()["promotion_queue"] == 0
    assert client.get(f"{PREFIX}/api/questions").status_code == 200


def _page() -> str:
    from src.api.presenters.workbench_page import render_page

    return render_page(prefix=PREFIX)


def test_typing_a_word_uses_the_path_that_actually_filters():
    """목록 경로는 낱말을 받지 않고 **조용히 버린다** — 그 경로로 찾으면 화면이 거짓말을 한다.

    실제로 그랬다: 낱말을 치고 찾기를 눌러도 거르지 않은 목록이 그대로 돌아왔고, 오류도 뜨지
    않았다. 판정할 항목을 찾는 유일한 수단이 작동하지 않는 상태였다.
    """
    page = _page()

    assert "/activities/search?" in page
    assert "query:" in page or 'set("query"' in page or '"query"' in page


def test_the_period_filter_sends_the_value_the_ledger_stores():
    """`always`로 보내면 **항상 0건**이고 화면은 "없다"만 보여 준다 — 비어 있는 것처럼 보인다."""
    page = _page()

    assert 'value="always_open"' in page
    assert 'value="always"' not in page


def test_table_messages_are_cells():
    """`<tr>`에 직접 넣은 글은 첫 칸에 끼어 열 정렬 밖으로 나간다 — 실패 메시지가 안 보인다."""
    page = _page()

    assert 'el("tr"' not in page
    assert "colSpan" in page


def test_the_judge_tab_reloads_when_it_is_opened():
    """상세 화면의 "판정 탭에서 매긴다"가 거짓이 되지 않으려면 그 탭이 다시 읽어야 한다."""
    page = _page()

    assert 'if (name === "judge")' in page


def test_the_question_list_does_not_turn_a_failure_into_emptiness():
    """서버가 죽은 화면이 **할 일이 없는 화면**처럼 보이면 사람은 그 차이를 알 수 없다."""
    page = _page()

    assert "질문 목록을 읽지 못했다" in page


def test_status_words_are_shown_in_korean():
    page = _page()

    assert "draft: " in page or '{ draft: "초안"' in page or "draft:" in page
    assert "초안" in page and "폐기" in page


def test_the_page_offers_retiring_and_fixing_the_intent():
    """서버에만 있고 화면에 없으면, 오타 난 초안이 목록에 영구히 남는다."""
    page = _page()

    assert "/intent" in page
    assert "/retire" in page


def test_every_category_in_the_declaration_is_offered_in_the_filter():
    """선택지를 **목록에 나온 값**으로 채우면 그날 수집된 유형만 고를 수 있다.

    실제로 그랬다: 첫 쪽이 최근 수집순이라 청년정책 하나만 선택지였고, 원장에 1,800건 넘게 있는
    공모전은 고를 길이 없었다. 쌓인 데이터를 보는 것이 이 화면의 목적인데 그 목적을 거슬렀다.
    """
    from src.core.types.opportunity.enums import LEGACY_CATEGORY_TO_TYPE

    page = _page()

    for value in LEGACY_CATEGORY_TO_TYPE:
        assert f'<option value="{value}">' in page, f"유형 '{value}'을(를) 고를 수 없다"


def test_every_offered_category_has_a_korean_name():
    """값 그대로 보이면 코드를 읽지 않는 팀원에게는 뜻이 없는 글자다."""
    from src.api.presenters.workbench_page import CATEGORY_LABELS
    from src.core.types.opportunity.enums import LEGACY_CATEGORY_TO_TYPE

    missing = set(LEGACY_CATEGORY_TO_TYPE) - set(CATEGORY_LABELS)

    assert not missing, f"한국어 이름이 없는 유형: {sorted(missing)}"
