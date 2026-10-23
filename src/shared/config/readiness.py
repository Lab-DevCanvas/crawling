"""기능별로 **무엇이 있어야 켜지는가**를 한 곳에 선언한다.

역할/범위: `Settings`는 값을 읽는 단일 진입점이지만 "이 값이 없으면 무엇이 꺼지는가"를 말하지
않는다. 모든 필드에 기본값이 있어서, 값을 넣지 않으면 예외가 아니라 **그 기능만 조용히
꺼진다** — 그리고 어디가 꺼졌는지 한눈에 볼 방법이 없다.

실제로 그 일이 일어났다. AI 검색에 필요한 설정이 비밀값 저장소와 배포 서버에 들어가지 않아,
배포는 성공했는데 그 경로만 꺼진 상태로 돌았다. 누구의 실수도 아니다 — "선택 항목"이라는 표시는
기본값을 쓴다는 뜻이고, 그 기본값이 "꺼짐"인 것이 문제다.

## 왜 `Settings`에 섞지 않는가

`Settings`는 값을 읽는 일만 한다. 거기에 "기능 묶음"을 넣으면 설정 한 줄을 더할 때마다 기능
정의까지 건드리게 되고, 반대로 기능을 재편할 때 설정 파일이 흔들린다. 둘은 바뀌는 이유가 다르다.

## 값의 단일 출처는 비밀값 저장소다

여기서 선언하는 것은 **키 이름과 그 키가 무엇을 켜는가**이고, 값은 갖지 않는다. 선언된 키가
저장소에 실제로 있는지는 `scripts/checks/infisical_parity.py`가 본다 — 그쪽이 값의 정합을,
이쪽이 의미의 정합을 맡는다.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from src.shared.config.settings import Settings


class FeatureState(StrEnum):
    """기능 하나의 현재 상태."""

    READY = "READY"  # 필요한 값이 다 있다
    OFF_BY_SWITCH = "OFF_BY_SWITCH"  # 값은 있으나 스위치가 꺼져 있다(의도된 꺼짐)
    MISSING_VALUES = "MISSING_VALUES"  # 스위치는 켜려 하는데 값이 비어 있다
    BLOCKED_BY_FEATURE = "BLOCKED_BY_FEATURE"  # 자기 설정은 다 됐지만 상위 기능이 꺼져 있다


@dataclass(frozen=True)
class Feature:
    """기능 하나를 켜는 데 필요한 것.

    `switch`는 "켤 의향"을 나타내는 불리언 설정이고(없을 수 있다), `required`는 그 기능이
    실제로 동작하려면 비어 있지 않아야 하는 값들이다. 둘을 나눈 이유: 스위치가 꺼진 것은
    **의도된 상태**이고 값이 빈 것은 **빠뜨린 상태**라, 보고할 때 섞으면 안 된다.
    """

    name: str
    purpose: str
    required: tuple[str, ...]
    switch: str | None = None
    #: 값이 없을 때 실제로 무엇이 일어나는가. 사람이 판단할 수 있게 적는다.
    when_absent: str = ""
    #: 이 기능이 돌기 위해 **먼저 켜져 있어야 하는** 기능의 이름.
    #:
    #: 없으면 "자기 설정이 다 됐으니 켜짐"이라고 보고하는데, 상위 기능이 거부하면 실제로는 한
    #: 번도 돌지 않는다 — 이 모듈이 막으려던 바로 그 "조용히 꺼짐"이 보고 안에 생긴다.
    requires_feature: str | None = None


#: 이 저장소가 가진 기능과 그것을 켜는 조건.
#:
#: 필드 이름은 `Settings`의 것과 같아야 한다 — 어긋나면 테스트가 잡는다. 기능을 더하면 여기에
#: 한 줄을 더하고, 그러면 준비 상태 보고에 자동으로 나타난다.
FEATURES: tuple[Feature, ...] = (
    Feature(
        name="문서 저장소",
        purpose="수집 결과와 원문을 담는다. 이것이 없으면 아무것도 저장되지 않는다.",
        required=("mongodb_uri", "mongodb_db_name"),
        when_absent="수집·조회 전체가 멈춘다. 기본값은 로컬 주소라 운영에서는 반드시 주입해야 한다.",
    ),
    Feature(
        name="관계형 저장소 쓰기",
        purpose="정제가 끝난 기회를 구조화해 담는다.",
        required=("database_url",),
        when_absent=(
            "정제가 구조화 결과를 쓰지 않고, **계정·프로필 경로 전체가 503으로 거부한다**"
            "(인가를 켜면 운영자용 엔드포인트도 함께). 수집과 원문 보존은 그대로다."
        ),
    ),
    Feature(
        name="데이터 정제 배치",
        purpose="원문을 읽어 구조화·분류·자격조건을 채운다.",
        required=("anthropic_api_key",),
        when_absent="정제가 아예 돌지 않는다. 수집과 조회는 그대로 동작한다.",
    ),
    Feature(
        name="AI 검색",
        purpose="자연어 질의를 해석해 근거와 함께 답한다.",
        switch="ai_search_enabled",
        required=("google_ai_studio_api_key",),
        when_absent="검색 엔드포인트가 503으로 거부한다. 다른 조회 경로는 그대로다.",
    ),
    Feature(
        name="벡터 검색",
        purpose="의미 기반으로 후보를 찾는다.",
        switch="ai_vector_enabled",
        required=("ai_postgres_dsn",),
        requires_feature="AI 검색",
        when_absent="키워드 검색만 쓴다. AI 검색 자체는 동작한다.",
    ),
    Feature(
        name="검색 결과 재정렬",
        purpose="후보 순서를 모델로 다시 매긴다.",
        switch="ai_rerank_enabled",
        required=("google_cloud_project",),
        requires_feature="AI 검색",
        when_absent="재정렬 없이 검색 점수 순서를 쓴다.",
    ),
    Feature(
        name="수집 변경 색인 전달",
        purpose="수집 변경을 검색 색인으로 흘려보낸다.",
        switch="ai_index_events_enabled",
        required=(),
        when_absent="색인이 수집 변경을 따라가지 않아 검색 결과가 낡는다.",
    ),
    Feature(
        name="실패 알림",
        purpose="수집·색인 회차의 실패와 배포 검증 실패를 사람에게 보낸다.",
        required=("failure_webhook_url",),
        when_absent=(
            "실패가 화면과 종료 코드에만 남는다. 아무도 보지 않으면 실패가 쌓인 채로 지나간다."
        ),
    ),
    Feature(
        name="계정 로그인",
        purpose="외부 제공자로 로그인해 계정을 만들고 토큰을 발급한다.",
        # 계정·프로필은 관계형 저장소에 산다. 둘 중 하나만 있어도 그 경로는 503이므로 함께 본다 —
        # 하나만 선언하면 보고가 "켜짐"이라고 말하면서 실제로는 전부 거부되는 상태가 생긴다.
        required=("jwt_secret", "database_url"),
        when_absent="로그인·갱신·프로필 경로가 503으로 거부한다. 나머지 조회는 그대로 동작한다.",
    ),
    Feature(
        name="Google 로그인",
        purpose="Google 계정으로 로그인받는다.",
        required=("google_oauth_client_id",),
        requires_feature="계정 로그인",
        when_absent="그 제공자만 로그인 대상에서 빠진다. 다른 제공자는 그대로다.",
    ),
    Feature(
        name="Apple 로그인",
        purpose="Apple 계정으로 로그인받는다.",
        required=("apple_oauth_client_id",),
        requires_feature="계정 로그인",
        when_absent="그 제공자만 로그인 대상에서 빠진다.",
    ),
    Feature(
        name="운영자 엔드포인트 보호",
        purpose="운영자용 엔드포인트를 역할로 막는다.",
        switch="auth_enforcement_enabled",
        # 역할은 관계형 저장소의 계정 레코드에 산다. 그 값이 없는 채로 스위치를 켜면 역할을
        # 확인할 방법이 없어 운영자 요청이 전부 503이 된다 — 선언에서 빠뜨렸을 때는 보고가
        # "켜짐"이라고 말하면서 실제로는 아무 요청도 통과하지 않는 상태가 된다.
        required=("database_url",),
        requires_feature="계정 로그인",
        when_absent=(
            "운영자용 엔드포인트가 누구에게나 열려 있다. 개발 단계의 의도된 상태이지만, "
            "실제 사용자를 받기 전에 켜야 한다."
        ),
    ),
    Feature(
        name="공공데이터 계열 수집",
        purpose="정부 공개 API에서 정책·복지 정보를 받는다.",
        required=("data_go_kr_service_key_decoding",),
        when_absent="그 소스만 수집 대상에서 빠진다. 다른 소스는 그대로 돈다.",
    ),
    Feature(
        name="청년정책 수집",
        purpose="청년정책 공개 API에서 정보를 받는다.",
        required=("youthcenter_api_key",),
        when_absent="그 소스만 수집 대상에서 빠진다.",
    ),
)


@dataclass(frozen=True)
class FeatureStatus:
    """기능 하나의 판정 결과."""

    feature: Feature
    state: FeatureState
    missing: tuple[str, ...] = ()

    @property
    def ready(self) -> bool:
        return self.state is FeatureState.READY


def _is_blank(value: object) -> bool:
    """값이 "비어 있다"고 볼 것인가.

    빈 문자열만 본다 — 숫자 0이나 `False`는 **의미 있는 값**이다. 그것을 비었다고 보면
    "0으로 설정함"과 "설정하지 않음"을 구분할 수 없다.
    """
    return isinstance(value, str) and not value.strip()


def describe(settings: Settings) -> list[FeatureStatus]:
    """모든 기능의 현재 상태. 네트워크를 타지 않는 순수 판정이다."""
    statuses: list[FeatureStatus] = []
    by_name: dict[str, FeatureStatus] = {}
    for feature in FEATURES:
        # 상위 기능이 돌지 않으면 이 기능도 돌지 않는다. 값만 보고 "켜짐"이라고 하면, 실제로는
        # 한 번도 실행되지 않는 기능을 켜졌다고 보고하게 된다 — 선언 순서상 상위 기능이 먼저
        # 나오므로 이미 판정된 결과를 본다.
        required_feature = feature.requires_feature
        if required_feature is not None and not by_name[required_feature].ready:
            status = FeatureStatus(feature=feature, state=FeatureState.BLOCKED_BY_FEATURE)
            statuses.append(status)
            by_name[feature.name] = status
            continue

        if feature.switch is not None and not getattr(settings, feature.switch):
            # 스위치가 꺼져 있으면 값은 보지 않는다. 끌 작정인 기능의 빈 값까지 함께 보고하면
            # "꺼짐(스위치)"인데 채워야 할 값이 있다는 뜻으로 읽혀 혼동을 준다.
            status = FeatureStatus(feature=feature, state=FeatureState.OFF_BY_SWITCH)
            statuses.append(status)
            by_name[feature.name] = status
            continue

        missing = tuple(field for field in feature.required if _is_blank(getattr(settings, field)))
        state = FeatureState.MISSING_VALUES if missing else FeatureState.READY
        status = FeatureStatus(feature=feature, state=state, missing=missing)
        statuses.append(status)
        by_name[feature.name] = status
    return statuses


def declared_env_keys() -> set[str]:
    """선언에 등장하는 모든 설정 키를 환경변수 이름으로 돌려준다."""
    keys: set[str] = set()
    for feature in FEATURES:
        keys.update(feature.required)
        if feature.switch:
            keys.add(feature.switch)
    return {key.upper() for key in keys}
