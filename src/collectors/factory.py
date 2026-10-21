"""
`build_collectors()` — 소스명 → collector 인스턴스 맵을 만드는 유일한 지점.

역할/범위: "어떤 소스가 실제로 수집 가능한가"를 여기서만 정한다. 조립 목록이
`SOURCE_REGISTRY`(`src/collectors/registry.py`)와 따로 놀면 한쪽에만 추가해도 아무 경고 없이
어긋나므로, 이 파일은 collector 계층의 레지스트리 바로 옆에 두고 `build_collectors()`가
호출될 때마다 자신의 빌더 목록과 `SOURCE_REGISTRY`의 키 집합이 정확히 일치하는지 검사해
어긋남을 즉시 드러낸다.

collector 클래스 import는 함수 안에서 한다 — 이 모듈을 import하는 것만으로 모든 수집기 모듈
(그리고 그 무거운 파싱 의존성)이 딸려 오지 않게 하기 위함이다.

API 키가 필요한 소스는 키가 없으면 맵에서 빠진다(수집 대상에서 제외). 키 없음은 오류가 아니라
"이 환경에서는 그 소스를 돌리지 않는다"는 정상적인 운영 상태다.

건너뛴 사실은 **표준 오류로** 알린다. 표준 출력은 `scripts/run_collectors.py --list`가 소스
이름만 내보내는 통로이고, 그 출력을 수집 루프가 **그대로 소스 이름으로 읽는다.** 진단을 같은
통로에 섞으면 `[collectors]`·`SKIP`·`없음` 같은 낱말이 소스 이름이 되어 수집이 그것들을 돌리려
든다. 키가 설정된 환경에서는 드러나지 않아, 키가 빠진 환경에서만 생기는 종류다.
"""

from __future__ import annotations

import sys
from collections.abc import Callable

from src.collectors.registry import SOURCE_REGISTRY
from src.shared.config import Settings, get_settings

# 소스 하나를 만드는 함수. 설정이 부족해 이 환경에서 돌릴 수 없으면 None을 반환한다.
CollectorBuilder = Callable[[Settings], object | None]


def _builders() -> dict[str, CollectorBuilder]:
    """소스명 → 빌더 함수. 신규 collector는 여기 한 줄만 추가하면 cron과 수동 트리거 API 양쪽에
    즉시 반영된다(`docs/collector-integration.md` §5 체크리스트)."""
    from src.collectors.activity.allforyoung.allforyoung import AllforyoungCollector
    from src.collectors.activity.campuspick.campuspick_activity import CampuspickActivityCollector
    from src.collectors.activity.linkareer.linkareer_activity import LinkareerActivityCollector
    from src.collectors.contest.allcon.allcon import AllconCollector
    from src.collectors.contest.campuspick.campuspick import CampuspickCollector
    from src.collectors.contest.data_go_kr.data_go_kr import DataGoKrCollector
    from src.collectors.contest.linkareer.linkareer import LinkareerCollector
    from src.collectors.housing.applyhome.applyhome import ApplyhomeCollector
    from src.collectors.housing.lh_apply import LhApplyCollector
    from src.collectors.job.jobkorea import JobkoreaCollector
    from src.collectors.job.saramin import SaraminCollector

    return {
        # 공모전
        "linkareer": lambda _s: LinkareerCollector(),
        "allcon": lambda _s: AllconCollector(),
        "campuspick": lambda _s: CampuspickCollector(),
        "data_go_kr": lambda _s: DataGoKrCollector(),
        # 대외활동(공모전 제외) — common_activities에 category="activity"로 정규화된다.
        "linkareer_activity": lambda _s: LinkareerActivityCollector(),
        "campuspick_activity": lambda _s: CampuspickActivityCollector(),
        "allforyoung": lambda _s: AllforyoungCollector(),
        # 주택청약 — raw에는 원본의 분양/임대 구분과 유형명을 원문 그대로 보존한다.
        "applyhome": lambda _s: ApplyhomeCollector(),
        "lh_apply": lambda _s: LhApplyCollector(),
        # 채용
        "saramin": lambda _s: SaraminCollector(),
        "jobkorea": lambda _s: JobkoreaCollector(),
        # 정부정책 — API 키가 있어야 돌릴 수 있다.
        "bokjiro": _build_bokjiro,
        "youthcenter": _build_youthcenter,
    }


def _build_bokjiro(settings: Settings) -> object | None:
    key = settings.data_go_kr_service_key_decoding
    if not key:
        print("[collectors] SKIP bokjiro: DATA_GO_KR_SERVICE_KEY_DECODING 없음", file=sys.stderr)
        return None
    from src.collectors.government_policy.bokjiro.bokjiro import BokjiroCollector

    return BokjiroCollector(service_key=key)


def _build_youthcenter(settings: Settings) -> object | None:
    key = settings.youthcenter_api_key
    if not key:
        print("[collectors] SKIP youthcenter: YOUTHCENTER_API_KEY 없음", file=sys.stderr)
        return None
    from src.collectors.government_policy.youthcenter.youthcenter import YouthcenterCollector

    return YouthcenterCollector(api_key=key)


def _assert_registry_alignment(sources: set[str]) -> None:
    """빌더 목록과 `SOURCE_REGISTRY`가 어긋나면 무엇이 빠졌는지 알려주며 즉시 실패한다."""
    registered = set(SOURCE_REGISTRY)
    missing_builder = registered - sources
    missing_registry = sources - registered
    if missing_builder or missing_registry:
        raise ValueError(
            "collector 빌더 목록과 SOURCE_REGISTRY가 어긋났다 — "
            f"레지스트리에만 있는 소스: {sorted(missing_builder)}, "
            f"빌더에만 있는 소스: {sorted(missing_registry)}. "
            "src/collectors/factory.py와 src/collectors/registry.py를 함께 갱신하라."
        )


def build_collectors() -> dict[str, object]:
    """`{source: collector 인스턴스}` 맵을 만든다. 설정이 없어 돌릴 수 없는 소스는 빠진다."""
    builders = _builders()
    _assert_registry_alignment(set(builders))

    settings = get_settings()
    collectors: dict[str, object] = {}
    for source, builder in builders.items():
        collector = builder(settings)
        if collector is not None:
            collectors[source] = collector
    return collectors
