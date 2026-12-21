"""
프로필 입력의 **정책** — 무엇을 받고, 무엇을 거절하고, 얼마나 찼는지.

역할/범위: 받은 값이 허용 범위인지 보고, 받지 않기로 한 값이 섞여 들어오는 것을 막고, 완성도를
계산하고, 판정 재현용 스냅샷을 만든다. 저장은 Port가 하고 이 모듈은 저장소를 모른다.

## 받지 않는 값을 왜 코드로 막는가

"주민등록번호를 받지 않는다"가 문서 문장으로만 있으면, 입력 화면이 하나 늘거나 필드 이름이
바뀔 때 그 문장은 그대로 남아 아무것도 막지 못한다. 거절을 코드에 두면 그 경로로는 저장될 수
없다.

막는 방식은 **구조로 한 번, 값으로 한 번**이다. 프로필 타입에 그런 필드가 애초에 없고(구조),
입력에 그 이름이 섞여 오면 거절한다(값) — 전자만 두면 저장은 막지만 그런 입력을 보냈다는
사실조차 알 수 없고, 후자만 두면 이름을 바꿔 우회된다.

## 완성도를 왜 계산하는가

자격 판정은 빈 프로필로도 돌아야 하고, 빈 항목은 "조건을 확인할 수 없다"로 판정된다. 그러면
사용자는 왜 판정이 흐릿한지 알 수 없다. 완성도는 "무엇을 더 채우면 판정이 또렷해지는가"를
보여주기 위한 값이다 — 점수가 목적이 아니다.

선호를 완성도에서 제외한다. 선호는 판정에 쓰이지 않으므로, 넣으면 "선호를 채우면 판정이
또렷해진다"는 잘못된 신호를 준다.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, fields
from datetime import datetime

from src.core.ports.account_repository import AccountRepositoryPort
from src.core.ports.product_analytics import ProductAnalyticsPort
from src.core.types.account.models import (
    EligibilityFacts,
    Preferences,
    ProfileSnapshot,
    UserProfile,
)
from src.shared.errors.account import ForbiddenProfileField

#: 입력에 섞여 와도 **절대 저장하지 않는** 이름.
#:
#: 자격 판정에 쓰이지 않으면서 보관·삭제 책임만 만드는 값들이다. 키 이름이 조금 달라도 걸리게
#: 부분 일치로 본다 — 완전 일치로만 보면 `resident_number2` 같은 이름으로 빠져나간다.
FORBIDDEN_INPUT_FRAGMENTS: tuple[str, ...] = (
    "resident",  # 주민등록번호
    "ssn",
    "national_id",
    "account_number",  # 계좌
    "bank",
    "card",
    "passport",
    "driver_license",
    "document",  # 증빙서류
    "attachment",
    "certificate",
    "birth",  # 생년월일 — 연령대만 받는다
    "phone",
    "address",  # 상세 주소 — 지역 코드만 받는다
)

#: 아직 저장되지 않은 프로필의 식별자. 비어 있다는 사실 자체가 "저장된 행이 없다"를 뜻한다.
UNSAVED_PROFILE_ID = ""

#: 완성도가 세는 자격 사실 항목 — 판정의 입력이 되는 것만.
_COUNTED_FACTS: tuple[str, ...] = tuple(field.name for field in fields(EligibilityFacts))


@dataclass
class ProfileCompleteness:
    """얼마나 찼는지와 무엇이 비었는지.

    비율만 돌려주지 않는 이유: "60%"는 무엇을 더 채워야 하는지 말해주지 않는다.
    """

    filled: int
    total: int
    missing: tuple[str, ...]

    @property
    def ratio(self) -> float:
        return self.filled / self.total if self.total else 0.0


def reject_forbidden_fields(payload: Mapping[str, object]) -> None:
    """받지 않기로 한 이름이 섞여 있으면 거절한다.

    저장 직전이 아니라 **입력을 받은 자리에서** 부른다 — 뒤로 갈수록 그 값이 로그나 추적 정보에
    남을 기회가 늘어난다.
    """
    for key in payload:
        lowered = key.lower()
        for fragment in FORBIDDEN_INPUT_FRAGMENTS:
            if fragment in lowered:
                raise ForbiddenProfileField(
                    f"`{key}`는 받지 않는 값이다 — 자격 판정에 쓰이지 않고 보관 책임만 생긴다"
                )


def completeness(facts: EligibilityFacts) -> ProfileCompleteness:
    """자격 사실이 얼마나 찼는지. 선호는 세지 않는다."""
    missing: list[str] = []
    for name in _COUNTED_FACTS:
        value = getattr(facts, name)
        # 빈 목록도 "채우지 않음"이다 — 지역을 하나도 고르지 않은 것과 같다.
        if value is None or (isinstance(value, list) and not value):
            missing.append(name)
    return ProfileCompleteness(
        filled=len(_COUNTED_FACTS) - len(missing),
        total=len(_COUNTED_FACTS),
        missing=tuple(missing),
    )


def _traits(facts: EligibilityFacts, preferences: Preferences) -> dict[str, object]:
    """제품 분석에서 사람을 나누어 볼 특성. 비운 칸도 `None`으로 적어 전에 적은 값을 지운다."""
    return {
        **{name: value or None for name, value in asdict(facts).items()},
        **{name: value or None for name, value in asdict(preferences).items()},
    }


class ProfileService:
    """프로필 조회·저장·삭제와 스냅샷 발급.

    `now`와 `new_id`를 주입받는 이유는 `login.py`와 같다 — 시간과 식별자는 테스트에서 고정해야
    하는 외부 효과다.
    """

    def __init__(
        self,
        *,
        accounts: AccountRepositoryPort,
        now: Callable[[], datetime],
        new_id: Callable[[], str],
        analytics: ProductAnalyticsPort | None = None,
    ) -> None:
        self._analytics = analytics
        self._accounts = accounts
        self._now = now
        self._new_id = new_id

    async def get(self, account_id: str) -> UserProfile:
        """없으면 빈 프로필을 돌려준다.

        `None`을 돌려주지 않는 이유: 호출부마다 "없음"을 따로 다루게 되고, 최소 프로필로도 판정이
        돌아야 한다는 요구와 어긋난다. 빈 프로필은 정상 상태다.
        """
        existing = await self._accounts.get_profile(account_id)
        if existing is not None:
            return existing
        return UserProfile(
            # 저장되지 않은 프로필에는 식별자가 **없다**. 읽을 때마다 새로 만들면 같은 사용자가
            # 조회할 때마다 다른 값을 받고, 그 값은 어느 행도 가리키지 않는다 — 그것을 키로 쓰는
            # 화면은 매 조회마다 다른 리소스를 본 것으로 다룬다.
            profile_id=UNSAVED_PROFILE_ID,
            account_id=account_id,
            eligibility_facts=EligibilityFacts(),
            preferences=Preferences(),
            updated_at=self._now(),
        )

    async def save(
        self,
        account_id: str,
        *,
        eligibility_facts: EligibilityFacts,
        preferences: Preferences,
    ) -> UserProfile:
        """프로필을 통째로 바꾼다.

        부분 수정이 아니라 통째 교체인 이유: 부분 수정은 "비운 것"과 "안 보낸 것"을 가릴 수 없고,
        그러면 사용자가 지운 값이 남는다.
        """
        current = await self._accounts.get_profile(account_id)
        profile = UserProfile(
            profile_id=current.profile_id if current else self._new_id(),
            account_id=account_id,
            eligibility_facts=eligibility_facts,
            preferences=preferences,
            updated_at=self._now(),
        )
        await self._accounts.save_profile(profile)
        if self._analytics is not None:
            self._analytics.track(
                "profile.saved",
                {
                    "filled_count": completeness(eligibility_facts).filled,
                    "traits": _traits(eligibility_facts, preferences),
                },
            )
        return profile

    async def delete(self, account_id: str) -> bool:
        """프로필만 지운다 — 계정은 남는다."""
        deleted = await self._accounts.delete_profile(account_id)
        if self._analytics is not None:
            # 특성을 전부 빈 값으로 덮는다. 이벤트만 남기면 지운 프로필이 바깥에 그대로 있다.
            self._analytics.track(
                "profile.deleted", {"traits": _traits(EligibilityFacts(), Preferences())}
            )
        return deleted

    async def take_snapshot(self, account_id: str) -> ProfileSnapshot:
        """지금 자격 사실을 굳혀 둔다.

        판정이 이 식별자를 가리키면, 프로필이 바뀐 뒤에도 그때의 근거를 되살릴 수 있다.
        """
        profile = await self.get(account_id)
        snapshot = ProfileSnapshot(
            snapshot_id=self._new_id(),
            account_id=account_id,
            eligibility_facts=profile.eligibility_facts,
            taken_at=self._now(),
        )
        await self._accounts.save_snapshot(snapshot)
        return snapshot
