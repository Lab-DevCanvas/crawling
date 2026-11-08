"""
정답집 덤프의 계약.

**이 수단이 파일 삭제보다 먼저 서야 한다.** 정답집이 데이터베이스로 옮겨 가면 사람이 매긴
판정이 그 클러스터 하나에만 남고, 지금 쓰는 무료 클러스터에는 자동 백업이 없다. 그래서 이
파일이 고정하는 것은 **세 컬렉션이 빠짐없이 담기는가**와 **되돌리는 수단을 두지 않았는가**다.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import mongomock
import pytest

CRAWLING_ROOT = Path(__file__).resolve().parents[2]


def _load_module():
    """`scripts/`는 패키지가 아니라 파일 경로로 직접 로드한다."""
    path = CRAWLING_ROOT / "scripts" / "dump_golden_set.py"
    spec = importlib.util.spec_from_file_location("dump_golden_set_under_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def module(monkeypatch):
    loaded = _load_module()
    # 실제 .env를 프로세스 환경에 올리면 되돌릴 수 없고 뒤의 시험으로 샌다.
    monkeypatch.setattr(loaded, "load_env_file", lambda: None)
    return loaded


@pytest.fixture
def db(module):
    database = mongomock.MongoClient()["dump_test"]
    database["evaluation_questions"].insert_one({"question_id": "q1", "text": "질문"})
    database["evaluation_candidates"].insert_one({"question_id": "q1", "item_id": "a:1"})
    database["evaluation_judgements"].insert_one(
        {"question_id": "q1", "item_id": "a:1", "value": "O", "judged_by": "kim"}
    )
    return database


def test_all_three_collections_are_dumped(module, db):
    """하나라도 빠지면 복구가 **조용히 불완전**해진다 — 그때 알아챌 방법이 없다."""
    document = module.dump(db)

    assert document["evaluation_questions"][0]["question_id"] == "q1"
    assert document["evaluation_candidates"][0]["item_id"] == "a:1"
    assert document["evaluation_judgements"][0]["judged_by"] == "kim"
    assert document["dumped_at"]


def test_the_mongo_identifier_is_left_out(module, db):
    """저장소 내부 식별자는 복구에 쓸모가 없고, 들고 있으면 다른 클러스터에 넣을 때 걸린다."""
    document = module.dump(db)

    assert "_id" not in document["evaluation_questions"][0]


def test_it_writes_a_readable_file(module, db, tmp_path, monkeypatch):
    monkeypatch.setattr(module, "get_batch_db", lambda: db)
    output = tmp_path / "golden.json"

    assert module.main(["--output", str(output)]) == 0

    written = json.loads(output.read_text(encoding="utf-8"))
    assert written["evaluation_judgements"][0]["value"] == "O"


def test_an_empty_database_still_produces_a_dump(module, tmp_path, monkeypatch):
    """아직 아무도 쓰지 않은 상태가 정상이고, 그때도 수단이 도는 것을 확인해야 한다."""
    monkeypatch.setattr(module, "get_batch_db", lambda: mongomock.MongoClient()["empty"])
    output = tmp_path / "empty.json"

    assert module.main(["--output", str(output)]) == 0
    assert json.loads(output.read_text(encoding="utf-8"))["evaluation_questions"] == []


def test_there_is_no_restore_command(module):
    """되돌리는 명령을 함께 두면 "어느 쪽이 참인가"가 둘이 된다.

    그러면 누군가 덤프를 되돌려 사람이 그 뒤에 매긴 판정을 덮는 일이 가능해진다.
    """
    assert not [name for name in dir(module) if "restore" in name or "load_dump" in name]
