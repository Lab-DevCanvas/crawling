"""
BaseCollector — 모든 수집 모듈(정부정책 OpenAPI / 공모전 크롤링)이 공유하는 공통 인터페이스.

목적: 호출부(main.py, 스케줄러 등)는 서브클래스의 `run()`만 호출하면 되고, 재시도 정책과 결과
저장 방식은 여기서 한 번만 구현한다. 각 사이트의 도메인 로직(HTTP 호출, 파싱)은 서브클래스가
`fetch_today()`/`fetch_all()`에만 캡슐화한다.

사용법(신규 모듈 작성 시):
    from src.collectors.base import BaseCollector

    class MySiteCollector(BaseCollector):
        source = "mysite"                      # 로그 라벨 및 res/ 하위 경로 계산에 사용

        def fetch_today(self) -> list[dict]:
            ...  # 오늘자 데이터만 조회

        def fetch_all(self) -> list[dict]:
            ...  # 전체 데이터 조회(가능한 경우) — 불가능하면 fetch_today와 동일하게 두고 docstring에 명시

단독 실행은 각 collector 패키지의 `__main__.py`가 담당한다(저장소 전체 공통 규약 —
`python -m src.collectors.<category>.<site>`). 그 파일은 소스명만 넘기고 실행 본문은
`src/collectors/cli.py`의 `run_source_cli()`가 공통으로 갖는다:

    # src/collectors/<category>/mysite/__main__.py
    from src.collectors.cli import run_source_cli

    if __name__ == "__main__":
        raise SystemExit(run_source_cli("mysite"))

상세 조회가 있는 수집기: `fetches_detail = True`로 선언하고(모든 수집기가 명시적으로 선언한다 —
빠뜨리면 `tests/unit/test_detail_atomicity.py`가 실패한다) `self.details.enrich(...)`로 상세를 합친다.
상세를 받지 못한 항목은 반환 목록에서 빠지고 실패로 기록된다.

상세가 **항목을 완성하지 않고 값만 덧붙이는** 경우(목록만으로도 항목이 성립한다)에는
`detail_completes_item = False`로 함께 선언하고 `self.details.enrich_optional(...)`을 쓴다 —
항목은 남고 덧붙일 값만 빈다. 두 종류를 가르는 근거는 `src/collectors/outcome.py` 머리글이 소유한다. 상세 요청은
`collector_http.get_detail()`로 보내고, 파서는 실패를 삼키지 말고 예외로 올린다
(`src/collectors/outcome.py`).

재시도: run()이 실패 시 self.retry_count회, self.retry_delay초 간격으로 자동 재시도한다. 두 값은
`Settings.collector_run_retry_count`/`collector_run_retry_delay_seconds`(환경변수
`COLLECTOR_RUN_RETRY_COUNT`/`COLLECTOR_RUN_RETRY_DELAY_SECONDS`, 기본 3회/180초)에서 읽으므로 운영 중
코드 수정 없이 조정할 수 있다. 서브클래스가 같은 이름의 클래스 속성을 정의하면 그 값이 우선한다.
단 다시 해도 같은 실패(`SourceConfigError`, 401/403)는 재시도하지 않는다 — 대기만 늘고 호출이 다시
나간다. 항목별 실패와 한도 소진은 예외가 아니라 결과(`self.outcome`)로 남으므로 재시도를 부르지 않고,
그래서 한도를 다시 쓰는 일도 없다.
재시도를 모두 소진하면 마지막 예외를 그대로 raise한다(swallow하지 않음 —
docs/error-handling-and-logging.md §1 원칙 유지, 호출부가 최종 처리).

HTTP 요청 자체의 헤더·타임아웃·요청 단위 재시도·요청 간격은 여기가 아니라
`src/collectors/http.py`가 단일 출처로 관리한다. 서브클래스는 `httpx`를 직접 부르지 말고
`src/collectors/http.py`의 `get()`/`post()`를 쓴다.

저장: run()이 fetch → transform 뒤 `store_collector_result()`(src/core/services/collection/crawl_runner.py)를 통해
MongoDB(raw_<source> + common_activities)에 적재하는 것이 유일한 정식 저장 경로다. 그 외에 로컬
디버깅용으로 `res/results_YYYY-MM-DD.json`(`{"date", "count", "items"}` 형태, 같은 디렉터리에 여러
collector가 있으면 `result_namespace`로 `res/<namespace>/...`에 분리 저장 가능)을 남길 수 있는
`save()`가 있지만, 설정값 `Settings.collector_save_local_json`(환경변수 `COLLECTOR_SAVE_LOCAL_JSON`)이
참(`1`/`true`)일 때만 run()이 호출한다(기본값은 끔). 환경변수를 직접 읽지 않고 `get_settings()`를
거치는 이유는 docs/secrets-and-config.md 참고. 배포 서버(GCP VM)는 이 값을 설정하지 않으므로 로컬
파일을 남기지 않는다 — MongoDB에 이미 저장되는 것과 별개로 컨테이너 쓰기 가능 레이어에 원본을
무한정 중복 적재하는 것을 막기 위함이다. 로컬 개발 중 원본 응답을 직접 눈으로 확인하고 싶을 때만
`COLLECTOR_SAVE_LOCAL_JSON=1`로 켠다.
저장 직전 transform()을 거치며, 기본은 identity(원본 그대로)다. 데이터 정제가 필요해지면 서브클래스가
transform()만 override하면 된다 — 저장 경로/포맷 코드는 건드릴 필요 없음.

⚠️ 정합성 유지 규칙: 이 파일의 동작(재시도 횟수 산정 방식, run()의 반환값, save()의 파일 포맷 등)을
변경하면, 위 사용법 설명과 클래스 하단의 각 메서드 docstring도 함께 갱신할 것. docstring이 실제 동작과
어긋나면 다음에 이 코드를 읽는 agent/사람이 잘못된 전제로 서브클래스를 작성하게 된다.
"""

import inspect
import json
import os
import time
from abc import ABC, abstractmethod
from datetime import date, datetime

import httpx

from src.collectors.constants import KST
from src.collectors.http import describe_error
from src.collectors.outcome import CollectionOutcome, CollectorContext, DetailTracker
from src.shared.config import get_settings
from src.shared.errors.collection import SourceConfigError

#: 다시 시도해도 같은 상태 코드(인증·권한). 나머지 4xx는 원천이 간헐적으로 내는 경우가 있어
#: (온통청년의 400) 수집 전체 재시도 대상으로 남긴다.
_NON_RETRYABLE_STATUS = frozenset({401, 403})


def _is_retryable(error: Exception) -> bool:
    if isinstance(error, SourceConfigError):
        return False
    return not (
        isinstance(error, httpx.HTTPStatusError)
        and error.response.status_code in _NON_RETRYABLE_STATUS
    )


class BaseCollector(ABC):
    """수집 모듈 공통 베이스. 서브클래스는 `source`와 `fetch_today`/`fetch_all`만 구현하면 된다."""

    source: str = "unknown"  # 서브클래스가 반드시 override (로그 라벨 + res/ 경로 계산에 사용)
    result_namespace: str | None = None  # 같은 디렉터리의 collector끼리 결과 파일을 분리할 때 사용
    #: 항목마다 상세를 따로 조회하는가. 서브클래스가 반드시 선언한다.
    fetches_detail: bool = False
    #: 그 상세가 **항목을 완성하는가.** 참이면 상세를 못 받은 항목은 그 회차에서 빠진다.
    #: 거짓이면 항목은 남고 덧붙일 값만 빈다 — 두 종류의 차이는 `outcome.py` 머리글이 소유한다.
    detail_completes_item: bool = True
    #: 수집 전에 저장소에서 읽은 값(`prepare()`)이 필요한가.
    uses_collection_context: bool = False
    #: 마지막 `run()`의 결과. 실행 전에는 `None`.
    outcome: CollectionOutcome | None = None

    def prepare(self, context: CollectorContext) -> None:
        """수집 전에 저장소에서 읽은 값을 받는다. 필요한 수집기만 override한다."""
        return None

    @property
    def details(self) -> DetailTracker:
        """이번 수집 시도의 상세 추적기."""
        tracker = self.__dict__.get("_tracker")
        if tracker is None:
            tracker = self.__dict__["_tracker"] = DetailTracker(self.source)
        return tracker

    @property
    def retry_count(self) -> int:
        """수집 전체가 실패했을 때 다시 시도할 횟수(설정값). 서브클래스가 클래스 속성으로 같은 이름을
        정의하면 그 값이 우선한다 — 테스트에서 대기 없이 돌릴 때 쓰는 통로다."""
        return get_settings().collector_run_retry_count

    @property
    def retry_delay(self) -> int:
        """위 재시도 사이 대기 시간(초, 설정값). `retry_count`와 같은 방식으로 override 가능."""
        return get_settings().collector_run_retry_delay_seconds

    @abstractmethod
    def fetch_today(self) -> list[dict]:
        """오늘(KST 기준) 수집분만 조회해 반환한다. 매일 실행되는 기본 경로."""
        raise NotImplementedError

    @abstractmethod
    def fetch_all(self) -> list[dict]:
        """가능한 전체 데이터를 조회해 반환한다(백필/초기 적재용). 사이트가 전체 조회를 지원하지
        않으면 fetch_today()와 동일하게 두고, 그 사실을 서브클래스 docstring에 명시한다."""
        raise NotImplementedError

    def transform(self, items: list[dict]) -> list[dict]:
        """저장 직전 데이터 정제 훅. 기본은 identity(원본 그대로). 정제 로직이 필요해지면 서브클래스가
        override — 저장 경로/포맷(save())은 그대로 재사용된다."""
        return items

    def _module_dir(self) -> str:
        """서브클래스가 정의된 .py 파일이 위치한 디렉터리(= res/를 만들 기준 경로)."""
        return os.path.dirname(os.path.abspath(inspect.getfile(self.__class__)))

    def save(self, items: list[dict], today: date) -> str:
        """결과 JSON을 저장하고 경로를 반환한다.

        기본 경로는 `<모듈 디렉터리>/res/results_YYYY-MM-DD.json`이고, `result_namespace`가 있으면
        `<모듈 디렉터리>/res/<namespace>/results_YYYY-MM-DD.json`을 사용한다.
        """
        res_dir = os.path.join(self._module_dir(), "res")
        if self.result_namespace:
            res_dir = os.path.join(res_dir, self.result_namespace)
        os.makedirs(res_dir, exist_ok=True)
        output_path = os.path.join(res_dir, f"results_{today}.json")
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(
                {"date": str(today), "count": len(items), "items": items},
                f,
                ensure_ascii=False,
                indent=2,
            )
        return output_path

    def run(self, mode: str = "today") -> list[dict]:
        """fetch → transform → (선택적으로 로컬 저장)을 재시도 정책과 함께 실행한다.

        mode="today"(기본) → fetch_today() 호출, mode="all" → fetch_all() 호출.
        재시도를 모두 소진하면 마지막 예외를 raise한다(호출부가 잡아서 처리).
        정식 MongoDB 저장은 여기가 아니라 호출부(`src/core/services/collection/crawl_runner.py`의
        `store_collector_result()`)의 몫이다 — run()은 반환된 items를 넘겨줄 뿐이다.
        """
        if mode not in ("today", "all"):
            raise ValueError(f"mode는 'today' 또는 'all'이어야 함: {mode!r}")
        fetch_fn = self.fetch_today if mode == "today" else self.fetch_all

        last_error: Exception | None = None
        for attempt in range(self.retry_count + 1):
            try:
                # 시도마다 새로 센다. 앞 시도의 실패가 남으면 성공한 재시도가 실패로 기록된다.
                self.__dict__["_tracker"] = DetailTracker(self.source)
                items = self.transform(fetch_fn())
                self.outcome = self._build_outcome(items)
                if get_settings().collector_save_local_json.lower() in ("1", "true"):
                    today = datetime.now(KST).date()
                    saved_path = self.save(items, today)
                    print(f"[{self.source}] {len(items)}건 수집, 로컬 저장 완료: {saved_path}")
                else:
                    print(f"[{self.source}] {len(items)}건 수집 완료")
                return items
            except Exception as e:
                last_error = e
                if not _is_retryable(e):
                    print(f"[{self.source}] 재시도하지 않는 오류: {describe_error(e)}")
                    raise
                if attempt < self.retry_count:
                    print(
                        f"[{self.source}] 오류: {describe_error(e)} — "
                        f"{self.retry_delay}초 후 재시도 ({attempt + 1}/{self.retry_count})"
                    )
                    time.sleep(self.retry_delay)

        print(f"[{self.source}] {self.retry_count}회 재시도 모두 실패")
        assert last_error is not None  # retry_count+1 >= 1이라 루프가 최소 1회는 돌아 항상 채워짐
        raise last_error

    def _build_outcome(self, items: list[dict]) -> CollectionOutcome:
        tracker = self.details
        return CollectionOutcome(
            items=items,
            failed=list(tracker.failed),
            deferred=tracker.deferred,
            # 상세가 없는 수집기는 받은 항목이 곧 대상이다.
            targets=tracker.targets if self.fetches_detail else len(items),
            quota_exhausted=tracker.quota_exhausted,
            notes=list(tracker.notes),
        )
