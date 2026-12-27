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

## "비어 있지 않다"로는 모자란다

값이 **있는데 쓸 수 없는** 경우가 있다. 자리표시자(`test`)를 넣어 두면 비어 있지 않으므로 이
보고가 "준비됨"이라고 말하는데, 실제로는 제공자가 그 식별자를 모르므로 로그인이 전부 거절된다 —
그리고 거절이 503이 아니라 401로 오기 때문에 **값이 문제라는 신호가 어디에도 없다.** 실제로
그 상태로 운영 환경이 돌고 있었다.

그래서 **모양**까지 본다. 짐작으로 내용을 판정하지 않는다 — 판정하는 것은 그 값이 쓰일 자리가
문법적으로 요구하는 것뿐이다(절대 주소인가, 목록인가, 제공자가 정한 접미사를 가졌는가). 그
요구를 어기는 값은 어떤 뜻이었든 **그 자리에서 동작할 수 없다.**
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final
from urllib.parse import urlparse

from src.shared.config.settings import Settings


class FeatureState(StrEnum):
    """기능 하나의 현재 상태."""

    READY = "READY"  # 필요한 값이 다 있다
    OFF_BY_SWITCH = "OFF_BY_SWITCH"  # 값은 있으나 스위치가 꺼져 있다(의도된 꺼짐)
    MISSING_VALUES = "MISSING_VALUES"  # 스위치는 켜려 하는데 값이 비어 있거나 쓸 수 없다
    BLOCKED_BY_FEATURE = "BLOCKED_BY_FEATURE"  # 자기 설정은 다 됐지만 상위 기능이 꺼져 있다


def _is_absolute_https(value: str) -> bool:
    """`https://호스트/...` 모양인가. 제공자가 콜백 주소에 요구하는 최소 조건이다."""
    parsed = urlparse(value)
    return parsed.scheme == "https" and bool(parsed.netloc) and "." in parsed.netloc


def _is_origin_list(value: str) -> bool:
    """출처 목록인가 — JSON 배열이고 각 항목이 출처거나 `*`다.

    `*`를 허용하는 이유: 그것은 "전부 허용"이라는 **뜻이 있는 값**이고, 지금의 기본값이다.
    """
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return False
    if not isinstance(parsed, list) or not parsed:
        return False
    return all(
        item == "*" or (isinstance(item, str) and urlparse(item).scheme in {"http", "https"})
        for item in parsed
    )


def _is_google_client_id(value: str) -> bool:
    """Google이 발급하는 식별자의 모양인가.

    그 제공자가 정한 접미사를 본다 — 어떤 값이 유효한지는 제공자가 정하고, 그 접미사가 없는
    문자열은 **어떤 뜻이었든 그 자리에서 동작할 수 없다.**
    """
    return value.endswith(".apps.googleusercontent.com") and len(value) > len(
        ".apps.googleusercontent.com"
    )


def _is_sentry_dsn(value: str) -> bool:
    """`https://<공개 키>@<호스트>/<프로젝트 번호>` 모양인가."""
    parsed = urlparse(value)
    return (
        parsed.scheme in {"http", "https"}
        and bool(parsed.username and parsed.hostname)
        and parsed.path.rsplit("/", 1)[-1].isdigit()
    )


def _is_posthog_project_key(value: str) -> bool:
    """수신용 프로젝트 키인가. 관리용 개인 키(`phx_`)는 수신 주소가 받지 않는다."""
    return value.startswith("phc_") and len(value) > len("phc_")


def is_x_access_token(value: str) -> bool:
    """X의 OAuth 1.0a Access Token(`<계정 번호>-<글자>`)인가.

    Bearer Token이나 OAuth 2.0 토큰을 넣으면 X는 401만 돌려줘 어느 값이 틀렸는지 알 수 없다.
    """
    account, dash, rest = value.partition("-")
    return account.isdigit() and bool(dash and rest)


#: 모양 이름 → 판정 함수. 선언에서 이름으로 가리킨다.
SHAPE_CHECKS = {
    "absolute_https": _is_absolute_https,
    "origin_list": _is_origin_list,
    "google_client_id": _is_google_client_id,
    "sentry_dsn": _is_sentry_dsn,
    "posthog_project_key": _is_posthog_project_key,
    "x_access_token": is_x_access_token,
}

#: 사람에게 보여 줄 모양 설명.
SHAPE_REASONS = {
    "absolute_https": "`https://호스트/경로` 모양이어야 한다",
    "origin_list": '출처를 담은 JSON 배열이어야 한다(예: ["https://example.com"])',
    "google_client_id": "`.apps.googleusercontent.com`으로 끝나는 제공자 발급 식별자여야 한다",
    "sentry_dsn": "`https://공개키@호스트/프로젝트번호` 모양이어야 한다",
    "posthog_project_key": "`phc_`로 시작하는 프로젝트 키여야 한다(개인 키가 아니다)",
    "x_access_token": (
        "`계정번호-글자` 모양의 OAuth 1.0a Access Token이어야 한다. X 개발자 콘솔의 Keys and tokens에서 "
        "API Key·Secret과 Access Token·Secret 네 값을 다시 발급해 넣을 것"
    ),
}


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
    #: 참일 때 기능을 **끄는** 설정(브레이크). `switch`의 반대다.
    #:
    #: 왜 따로 두는가: 안전을 위해 기본이 참인 브레이크가 있다(`marketing_dry_run`). 그것을
    #: `switch`로 적으면 보고가 거꾸로 나오고, 브레이크가 걸린 상태를 "켜짐"이라고 말한다 —
    #: 이 모듈이 막으려던 조용한 꺼짐이 보고 안에 생긴다.
    brake: str | None = None
    #: 값이 없을 때 실제로 무엇이 일어나는가. 사람이 판단할 수 있게 적는다.
    when_absent: str = ""
    #: 값이 **쓸 수 있는 모양인지**까지 보는 필드 → 모양 이름.
    #:
    #: 비어 있지 않은 자리표시자를 준비됨으로 세지 않기 위한 것이다(머리말 참고). 여기 적지 않은
    #: 필드는 비어 있지 않은 것만 본다 — 모양을 말할 수 없는 값(비밀값 등)이 그렇다.
    shapes: tuple[tuple[str, str], ...] = field(default_factory=tuple)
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
        name="오류 추적",
        purpose="예상하지 못한 서버 오류와 배치 중단을 Sentry에 모은다.",
        # 조직 이름이 없어도 오류는 쌓이지만 알림의 링크가 빠진다. 링크가 이 기능의 절반이라
        # 함께 요구한다.
        required=("sentry_dsn", "sentry_org_slug"),
        shapes=(("sentry_dsn", "sentry_dsn"),),
        when_absent="오류가 로그와 알림에만 남는다. 같은 오류가 몇 번째인지 모아 보지 못한다.",
    ),
    Feature(
        name="제품 분석",
        purpose="API 호출과 검색 결과를 본문 없이 PostHog에 센다.",
        required=("posthog_api_key", "posthog_host"),
        shapes=(("posthog_api_key", "posthog_project_key"), ("posthog_host", "absolute_https")),
        when_absent="이벤트를 보내지 않는다. 어느 기능이 쓰이는지 수치로 보지 못한다.",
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
        shapes=(("google_oauth_client_id", "google_client_id"),),
        requires_feature="계정 로그인",
        when_absent="그 제공자만 로그인 대상에서 빠진다. 다른 제공자는 그대로다.",
    ),
    Feature(
        name="브라우저 로그인",
        purpose="이 서버가 사용자를 제공자로 보내고 돌아온 코드를 직접 교환한다.",
        # 셋이 함께 있어야 성립한다. 하나만 빠져도 시작 경로가 503으로 거절하므로 따로 세지
        # 않는다 — 따로 세면 보고가 "둘은 됐다"고 말하면서 실제로는 아무도 로그인할 수 없다.
        required=(
            "google_oauth_client_secret",
            "google_oauth_redirect_uri",
            "oauth_success_redirect",
            "cors_allow_origins",
        ),
        # 비밀값은 모양을 말할 수 없으므로 비어 있지 않은 것만 본다. 나머지 셋은 쓰일 자리가
        # 문법을 요구한다.
        shapes=(
            ("google_oauth_redirect_uri", "absolute_https"),
            ("oauth_success_redirect", "absolute_https"),
            ("cors_allow_origins", "origin_list"),
        ),
        requires_feature="Google 로그인",
        when_absent=(
            "브라우저에서 시작하는 로그인이 503으로 거절한다. 제공자 증명을 직접 들고 오는 "
            "호출자는 그대로 로그인할 수 있다."
        ),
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
        name="마케팅 글 작성",
        purpose="그날의 공고로 바깥 플랫폼에 올릴 글을 만든다.",
        # 검색이 쓰는 키와 **다른 자리**다 — 섞으면 한도가 같이 깎이고 어느 쪽이 깎았는지
        # 알 수 없다.
        required=("marketing_google_ai_api_key",),
        when_absent=("글을 한 편도 만들지 못한다. 회차는 돌지만 아무것도 올라가지 않는다."),
    ),
    Feature(
        name="마케팅 발행 — Instagram",
        purpose="만든 글을 Instagram에 올린다.",
        required=("marketing_instagram_access_token", "marketing_instagram_account_id"),
        brake="marketing_dry_run",
        requires_feature="마케팅 글 작성",
        when_absent="그 플랫폼만 건너뛰고 알린다. 나머지 플랫폼은 그대로 올린다.",
    ),
    Feature(
        name="마케팅 발행 — Threads",
        purpose="만든 글을 Threads에 올린다.",
        required=("marketing_threads_access_token", "marketing_threads_user_id"),
        brake="marketing_dry_run",
        requires_feature="마케팅 글 작성",
        when_absent="그 플랫폼만 건너뛰고 알린다.",
    ),
    Feature(
        name="마케팅 발행 — LinkedIn",
        purpose="만든 글을 LinkedIn에 올린다.",
        # LinkedIn은 글쓴이를 식별자로 받는다 — 토큰만 있으면 누구로 올릴지 정할 수 없다.
        required=("marketing_linkedin_access_token", "marketing_linkedin_author_urn"),
        brake="marketing_dry_run",
        requires_feature="마케팅 글 작성",
        when_absent="그 플랫폼만 건너뛰고 알린다.",
    ),
    Feature(
        name="마케팅 발행 — X",
        purpose="만든 글을 X에 올린다.",
        required=(
            "marketing_x_api_key",
            "marketing_x_api_secret",
            "marketing_x_access_token",
            "marketing_x_access_secret",
        ),
        shapes=(("marketing_x_access_token", "x_access_token"),),
        brake="marketing_dry_run",
        requires_feature="마케팅 글 작성",
        when_absent="그 플랫폼만 건너뛰고 알린다.",
    ),
    Feature(
        name="마케팅 기록 — Notion 일지",
        purpose="그날 무엇이 어떻게 올라갔는지 바깥 표에 하루 한 줄로 남긴다.",
        # 표의 식별자는 비밀이 아니라 선언(`marketing/journal.toml`)이므로 여기 적지 않는다 —
        # 이 자리는 **비밀값이 들어왔는가**만 본다.
        required=("notion_token",),
        # 브레이크를 적지 않는 이유: 시험 실행인 날에도 일지는 남아야 한다. 오히려 그때가
        # 사람이 글을 눈으로 확인하는 날이다.
        requires_feature="마케팅 글 작성",
        when_absent="발행은 그대로 돌고 일지만 비어 있다. 회차 보고가 그 사실을 한 줄로 말한다.",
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
    #: 비어 있는 필드.
    missing: tuple[str, ...] = ()
    #: 값은 있으나 **그 자리에서 쓸 수 없는 모양**인 필드. 빈 값과 같은 부류로 센다 — 사람이
    #: 할 일이 같다(저장소에 제대로 된 값을 넣는 것).
    unusable: tuple[str, ...] = ()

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

        if feature.brake is not None and getattr(settings, feature.brake):
            # 브레이크가 걸린 것은 **의도된 꺼짐**이다 — 스위치가 꺼진 것과 사람이 할 일이 같다
            # (풀 작정이면 그 값을 바꾼다). 그래서 같은 상태로 보고한다.
            status = FeatureStatus(feature=feature, state=FeatureState.OFF_BY_SWITCH)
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

        missing = tuple(name for name in feature.required if _is_blank(getattr(settings, name)))
        # 비어 있지 않더라도 **쓸 수 없는 모양**이면 같은 부류로 센다. 빈 값과 자리표시자는
        # 사람이 할 일이 같다(저장소에 제대로 된 값을 넣는 것)이므로 갈라 보고하지 않는다.
        unusable = tuple(
            name
            for name, shape in feature.shapes
            if name not in missing and not SHAPE_CHECKS[shape](_as_text(getattr(settings, name)))
        )
        state = FeatureState.MISSING_VALUES if (missing or unusable) else FeatureState.READY
        status = FeatureStatus(feature=feature, state=state, missing=missing, unusable=unusable)
        statuses.append(status)
        by_name[feature.name] = status
    return statuses


def _as_text(value: object) -> str:
    """설정 값을 모양 검사가 보는 문자열로 바꾼다.

    목록을 쓰는 필드(`cors_allow_origins`)는 `Settings`가 이미 파싱해 목록으로 들고 있다. 모양
    검사는 저장소에 들어가는 **표기**를 보는 것이므로 같은 표기로 되돌린다 — 그러지 않으면
    목록 검사가 파이썬 표기를 보고 언제나 실패한다.
    """
    if isinstance(value, list | tuple):
        return json.dumps(list(value))
    return str(value)


def shape_reason(field_name: str) -> str:
    """그 필드가 어떤 모양을 어겼는지 사람에게 설명한다."""
    for feature in FEATURES:
        for name, shape in feature.shapes:
            if name == field_name:
                return SHAPE_REASONS[shape]
    return ""


def shape_problem(field_name: str, value: str) -> str:
    """값이 들어 있지만 쓸 수 없는 모양이면 그 이유. 쓸 수 있거나 비어 있으면 빈 글자."""
    if _is_blank(value):
        return ""
    for feature in FEATURES:
        for name, shape in feature.shapes:
            if name == field_name and not SHAPE_CHECKS[shape](value):
                return SHAPE_REASONS[shape]
    return ""


#: 앱의 설정 필드가 **아닌데도** 이 저장소가 아는 키 — **앱 밖의 환경**이 읽는 값이다. 사유를
#: 함께 적는다: 이유 없는 예외는 영구히 남아 그 자리를 다시 검사 밖으로 만든다.
#:
#: 앱 밖의 환경은 둘이다. **배포 경로**(배포 스크립트의 스위치, Compose가 조립에 쓰는 변수)와
#: **오케스트레이터 기계**(`dags/_config.py`가 읽는 값). 뒤쪽은 이 저장소의 의존성을 쓸 수 없어
#: `Settings`를 불러올 수조차 없고, 그래서 그 환경의 "한 곳"은 `Settings`가 아니라 그 파일이다
#: (루트 `AGENTS.md`의 설정 규칙이 그 갈림을 소유한다).
#:
#: 왜 `Settings` 필드로 만들지 않는가: 그러면 아무도 읽지 않는 필드가 생기고, "이 설정이 앱의
#: 동작을 바꾼다"는 거짓이 된다. 그렇다고 모르는 키로 두면 비밀값 정합 검사가 매번 이것을
#: 고아로 신고한다 — 그 신고가 쌓이면 사람이 검사 결과를 읽지 않게 된다.
NON_APP_ENV_KEYS: Final[dict[str, str]] = {
    "RAG_POSTGRES_PASSWORD": (
        "PostgreSQL 컨테이너의 비밀번호이자 접속 문자열의 일부. 앱은 완성된 DSN을 받으므로 "
        "이 값 자체는 앱 설정이 아니다(Compose 파일이 직접 읽는다)"
    ),
    "RAG_ENV_FROM_INFISICAL": (
        "그 기계의 설정을 비밀값 저장소에서 받을지 고르는 **배포 스위치**. 배포 스크립트가 "
        "읽고, 앱은 결과(렌더된 env 파일)만 본다"
    ),
    "EXPECTED_SEARCH_VARIANT": (
        "배포 후 '무엇이 도는가'를 대조할 기대 조합 이름. 배포 스크립트가 읽는다 — 비우면 "
        "선언의 기본값을 쓴다"
    ),
    "REPAIR_PROJECT": (
        "자동 수정 고리가 배포·되돌리기를 부를 때 넘기는 GCP 프로젝트. **오케스트레이터 기계**가 "
        "읽는다(`dags/_config.py`) — 앱은 이 값을 보지 않는다. 비어 있으면 배포 명령이 프로젝트 "
        "없이 불려 그 단계에서만 끊긴다"
    ),
    "N8N_MARKETING_WEBHOOK_URL": (
        "발행 워크플로를 깨우는 주소. **오케스트레이터 기계**가 읽는다(`dags/_config.py`) — "
        "회차 컨테이너는 이 값을 보지 않으므로 앱 설정이 아니다"
    ),
    "N8N_WEBHOOK_SECRET": (
        "그 주소를 아는 것만으로 발행이 돌지 않게 하는 머리말 값. 오케스트레이터가 보내고 "
        "n8n이 맞춰 보는 값이라 양쪽 다 앱 밖이다(`scripts/wire_n8n.sh`가 n8n에 들려준다)"
    ),
    "POSTHOG_PERSONAL_API_KEY": (
        "쌓인 제품 분석 기록을 조회하고 대시보드를 고치는 운영자의 개인 키. 앱은 보내기만 하는 "
        "`POSTHOG_API_KEY`를 쓴다. **서버에 전달하지 않는다** — 모든 이용자의 기록을 읽을 수 있어 "
        "배포 틀(`.env.example`, `deploy/rag-gcp/env.keys`)에 적지 않는다"
    ),
}


def non_app_env_keys() -> set[str]:
    """앱 밖의 환경(배포 경로·오케스트레이터)이 읽는, 앱 설정이 아닌 키 이름."""
    return set(NON_APP_ENV_KEYS)


def declared_env_keys() -> set[str]:
    """선언에 등장하는 모든 설정 키를 환경변수 이름으로 돌려준다."""
    keys: set[str] = set()
    for feature in FEATURES:
        keys.update(feature.required)
        if feature.switch:
            keys.add(feature.switch)
        if feature.brake:
            keys.add(feature.brake)
    return {key.upper() for key in keys}
