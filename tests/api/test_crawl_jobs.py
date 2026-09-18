"""
`/crawl-jobs` 수동 크롤링 트리거 API 최소 테스트 — mongomock + TestClient로 라우터~서비스~레포지토리
전 계층을 검증한다. 실제 collector 실행(`run_source`/`run_all`)은 monkeypatch로 대체해 네트워크
호출 없이 "즉시 job id 반환 + 백그라운드 실행 + 상태/결과 조회" 계약만 확인한다.

TestClient는 ASGI 호출이 끝나기 전에 BackgroundTasks까지 실행하므로(starlette 구현), POST 응답
시점에는 아직 "pending"이지만 그 직후의 GET 요청에서는 이미 완료/실패 상태로 조회된다 — 이 순서를
그대로 테스트에 반영한다.
"""

import src.api.services.crawl_job_service as crawl_job_service_module


def test_trigger_single_source_completes_in_background(client, monkeypatch):
    monkeypatch.setattr(
        crawl_job_service_module,
        "run_source",
        lambda db, source: {"item_count": 5, "raw_count": 5, "common_count": 5},
    )

    res = client.post("/crawl-jobs", json={"source": "linkareer"})
    assert res.status_code == 202
    body = res.json()
    assert body["source"] == "linkareer"
    assert body["status"] == "pending"

    job_id = body["id"]
    followup = client.get(f"/crawl-jobs/{job_id}")
    assert followup.status_code == 200
    completed = followup.json()
    assert completed["status"] == "completed"
    assert completed["result"] == {"item_count": 5, "raw_count": 5, "common_count": 5}
    assert completed["error"] is None


def test_trigger_without_source_runs_all(client, monkeypatch):
    monkeypatch.setattr(
        crawl_job_service_module,
        "run_all",
        lambda db: {"results": {"linkareer": {"item_count": 1}}, "failures": {}},
    )

    res = client.post("/crawl-jobs", json={})
    assert res.status_code == 202
    body = res.json()
    assert body["source"] == "all"

    followup = client.get(f"/crawl-jobs/{body['id']}").json()
    assert followup["status"] == "completed"
    assert followup["result"] == {"results": {"linkareer": {"item_count": 1}}, "failures": {}}


def test_trigger_records_failure_when_collector_raises(client, monkeypatch):
    def _boom(db, source):
        raise RuntimeError("site unreachable")

    monkeypatch.setattr(crawl_job_service_module, "run_source", _boom)

    # bokjiro/youthcenter는 API 키가 있어야 build_collectors()에 등록되므로(§ 없으면 SKIP 로그를
    # 남기고 빠짐) .env/시크릿이 없는 환경(CI 등)에서 이 소스를 쓰면 create_job()이 "미등록 소스"로
    # 422를 반환해버려 테스트가 깨진다 — API 키가 필요 없는 소스(campuspick)로 고정한다.
    res = client.post("/crawl-jobs", json={"source": "campuspick"})
    job_id = res.json()["id"]

    followup = client.get(f"/crawl-jobs/{job_id}").json()
    assert followup["status"] == "failed"
    assert followup["error"] == "site unreachable"


def test_trigger_unknown_source_returns_422(client):
    res = client.post("/crawl-jobs", json={"source": "no-such-source"})
    assert res.status_code == 422


def test_trigger_duplicate_source_returns_409(client, monkeypatch):
    """TestClient는 BackgroundTasks를 요청-응답 사이클 안에서 동기 실행하므로(모듈 docstring 참고),
    run_source가 완전히 끝나기 전에 두 번째 POST를 보낼 방법이 없다 — 그래서 create_job() 자체를
    monkeypatch해 "생성 직후 아직 pending" 상태를 직접 흉내낸다(서비스 레벨 상세 검증은
    tests/unit/test_crawl_job_service.py 참고, 이 테스트는 라우터의 409 변환만 확인)."""
    import src.api.services.crawl_job_service as crawl_job_service_module
    from src.api.services.crawl_job_service import CrawlJobAlreadyRunningError

    def _reject(self, source):
        raise CrawlJobAlreadyRunningError(source or "all", "000000000000000000000000")

    monkeypatch.setattr(crawl_job_service_module.CrawlJobService, "create_job", _reject)

    res = client.post("/crawl-jobs", json={"source": "linkareer"})
    assert res.status_code == 409
    # 리뷰 지적사항: AppError 중앙화 과정에서 빠졌던 실행 가능한 안내("완료 후 다시 시도하라")를
    # 예외 자체의 detail에 복원했다(git history: commit 9069544의 원래 HTTPException.detail 문구).
    assert "완료 후 다시 시도하라" in res.json()["detail"]


def test_get_missing_job_returns_404(client):
    res = client.get("/crawl-jobs/000000000000000000000000")
    assert res.status_code == 404
