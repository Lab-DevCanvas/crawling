"""
`OrchestratorPort`의 Airflow 구현 — 회차를 깨우는 유일한 지점.

## 왜 내부 주소인가

작업대와 오케스트레이터는 **같은 사설망의 다른 기계**다. 내부 주소로 부르면 그 호출이 공개망을
지나지 않고, 바깥에서 그 경로를 두드릴 수 없다. 바깥 주소는 고정이 아니라고 적혀 있고
(`docs/deployment-gcp.md`), 고정이 아닌 값을 설정에 박으면 기계를 다시 만드는 날 조용히
엉뚱한 곳을 가리킨다.

## 왜 토큰을 매번 받는가

Airflow 3의 API는 JWT를 받는다. 토큰을 들고 있다가 쓰면 만료를 다루는 코드가 생기고, 그 코드가
틀리면 **회차를 깨우려는 순간에만** 드러난다 — 회차는 사람이 누를 때만 돌아 그 순간이 드물다.
깨우는 일이 하루에 몇 번이므로 매번 받는 값이 싸다.

## 실패를 삼키지 않는다

깨우지 못했으면 올린다. 조용히 성공을 돌려주면 사람은 돌렸다고 믿는데 아무 회차도 돌지 않고,
그 상태에서 지표 탭은 옛 회차를 보여 준다 — 가장 오래 들키지 않는 실패다.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import UTC, datetime
from urllib import error, request

from src.core.services.evaluation.runs import OrchestratorUnavailable

#: 한 호출의 제한 시간(초). 깨우는 일은 회차를 **시작**만 하므로 짧아야 한다 — 길게 두면
#: 오케스트레이터가 느릴 때 화면의 요청이 함께 묶인다.
TIMEOUT_SECONDS = 15


class AirflowOrchestrator:
    def __init__(self, base_url: str, username: str, password: str) -> None:
        if not base_url.strip() or not username.strip() or not password:
            # 조립에서 거절한다. 빈 값으로 만들어 두면 깨우려는 순간에 401이 나고, 그 401은
            # "자격증명이 틀렸다"로 읽혀 **없다는 사실**이 가려진다.
            raise OrchestratorUnavailable(
                "오케스트레이터 주소나 자격증명이 없습니다 — 회차를 깨울 수 없습니다"
            )
        self._base = base_url.rstrip("/")
        self._username = username
        self._password = password

    def trigger(self, dag_id: str, conf: dict[str, object]) -> str:
        token = self._token()
        # 회차 식별자를 **우리가 정한다.** Airflow가 정하게 두면 같은 순간에 두 번 누른 요청이
        # 둘 다 성공하고, 그 둘이 같은 질문에 공급자를 두 번 부른다. 초 단위 이름이면 그
        # 중복이 409로 거절된다.
        run_id = f"workbench__{datetime.now(UTC).strftime('%Y%m%dT%H%M%S')}"
        payload = {"dag_run_id": run_id, "conf": conf, "logical_date": None}
        self._call(
            f"/api/v2/dags/{dag_id}/dagRuns",
            payload,
            token=token,
            what=f"'{dag_id}' 회차를 깨우지",
        )
        return run_id

    def _token(self) -> str:
        body = self._call(
            "/auth/token",
            {"username": self._username, "password": self._password},
            token=None,
            what="오케스트레이터 토큰을 받지",
        )
        token = str(body.get("access_token", ""))
        if not token:
            raise OrchestratorUnavailable(
                "오케스트레이터가 토큰을 돌려주지 않았습니다 — 자격증명을 확인해야 합니다"
            )
        return token

    def _call(
        self,
        path: str,
        payload: Mapping[str, object],
        *,
        token: str | None,
        what: str,
    ) -> dict[str, object]:
        headers = {"content-type": "application/json", "accept": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        http = request.Request(
            f"{self._base}{path}",
            data=json.dumps(dict(payload)).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with request.urlopen(http, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
                raw = response.read().decode("utf-8") or "{}"
        except error.HTTPError as exc:
            # 응답 본문을 싣는다. 싣지 않으면 "400"만 남고, 어느 값이 거절됐는지 알 수 없다.
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            raise OrchestratorUnavailable(f"{what} 못했습니다(응답 {exc.code}): {detail}") from exc
        except (error.URLError, TimeoutError, OSError) as exc:
            # 주소를 본문에 싣지 않는다 — 내부 주소가 화면에 나가면 그 사실이 바깥에 남는다.
            raise OrchestratorUnavailable(
                f"{what} 못했습니다 — 오케스트레이터에 닿지 못했습니다({type(exc).__name__})"
            ) from exc
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
