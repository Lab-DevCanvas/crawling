"""
`AccountRepositoryPort`의 관계형 저장소 구현체.

역할/범위: 계정·프로필·스냅샷을 테이블에 쓰고 꺼낸다. 행과 도메인 객체 사이의 변환과 "무엇을 어떤
순서로 쓰는가"를 갖는다. 테이블 모양은 `account_tables.py`가 소유하고, 세션을 언제 열고 닫는지와
커밋 경계는 호출부가 정하므로 여기서는 모른다.

## async로 노출하되 동기 세션을 쓰는 이유

Port는 비동기 계약인데 이 저장소의 SQLAlchemy 사용은 동기다. 요청 처리 루프를 막지 않도록 동기
작업을 별도 스레드로 넘긴다(`ai_retrieval.py`가 동기 리포지터리를 감싸는 방식과 같다). 한 인스턴스는
세션 하나를 쓰므로 호출은 순서대로 이어져야 하며, 동시에 여러 호출을 겹쳐 보내지 않는다.

## 삭제의 범위

`delete_profile()`은 프로필 행만 지운다. 스냅샷은 프로필이 아니라 계정을 참조하므로 따라 지워지지
않는다 — 지워진 뒤에도 과거 판정의 근거가 읽혀야 하는 것이 스냅샷의 존재 이유다.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.core.types.account.models import (
    Account,
    EligibilityFacts,
    Preferences,
    ProfileSnapshot,
    ProviderIdentity,
    UserProfile,
)
from src.infra.postgres.account_tables import (
    AccountRow,
    ProfileSnapshotRow,
    UserProfileRow,
)
from src.shared.errors.account import ConcurrentAccountWrite


def _account_to_domain(row: AccountRow) -> Account:
    return Account(
        account_id=row.id,
        identity=ProviderIdentity(
            provider=row.provider, subject=row.provider_subject, email=row.email
        ),
        role=row.role,
        created_at=row.created_at,
        last_login_at=row.last_login_at,
        nickname=row.nickname,
    )


def _facts_to_domain(row: UserProfileRow | ProfileSnapshotRow) -> EligibilityFacts:
    return EligibilityFacts(
        age_band=row.age_band,
        residence_regions=list(row.residence_regions),
        activity_regions=list(row.activity_regions),
        education_stage=row.education_stage,
        employment_status=row.employment_status,
        income_band=row.income_band,
    )


def _apply_facts(facts: EligibilityFacts, row: UserProfileRow | ProfileSnapshotRow) -> None:
    row.age_band = facts.age_band
    # 호출부의 리스트를 행이 그대로 붙들면, 저장 뒤 호출부가 목록을 고쳤을 때 저장된 값이 조용히
    # 바뀐다. 복사해서 굳힌다.
    row.residence_regions = list(facts.residence_regions)
    row.activity_regions = list(facts.activity_regions)
    row.education_stage = facts.education_stage
    row.employment_status = facts.employment_status
    row.income_band = facts.income_band


class PostgresAccountRepository:
    """세션 하나를 받아 그 안에서만 동작한다. 커밋은 하지 않는다.

    커밋하지 않는 이유: 첫 로그인에 계정과 빈 프로필을 함께 만드는 것처럼 여러 호출이 한
    트랜잭션이어야 하는 경우가 있고, 그 경계는 호출부(`session_scope()`)만 안다.
    """

    def __init__(self, session: Session, *, prefetch_profile: bool = False) -> None:
        self._session = session
        self._prefetch_profile = prefetch_profile
        self._profiles: dict[str, UserProfileRow | None] = {}

    async def _run[T](self, work: Callable[[], T]) -> T:
        return await asyncio.to_thread(work)

    async def find_by_identity(self, identity: ProviderIdentity) -> Account | None:
        def read() -> Account | None:
            # 이메일은 조건에 넣지 않는다 — 이메일로 찾으면 가려진 주소를 쓰는 사람이 새 계정을
            # 받는다.
            row = self._session.scalars(
                select(AccountRow).where(
                    AccountRow.provider == identity.provider,
                    AccountRow.provider_subject == identity.subject,
                )
            ).one_or_none()
            return _account_to_domain(row) if row is not None else None

        return await self._run(read)

    async def find_by_id(self, account_id: str) -> Account | None:
        def read() -> Account | None:
            if self._prefetch_profile:
                # 인증된 홈 요청의 수명 안에서만 한 번 재사용한다.
                pair = self._session.execute(
                    select(AccountRow, UserProfileRow)
                    .outerjoin(UserProfileRow, UserProfileRow.account_id == AccountRow.id)
                    .where(AccountRow.id == account_id)
                ).one_or_none()
                if pair is None:
                    return None
                self._profiles[account_id] = pair[1]
                return _account_to_domain(pair[0])
            row = self._session.get(AccountRow, account_id)
            return _account_to_domain(row) if row is not None else None

        return await self._run(read)

    async def create(self, account: Account) -> None:
        def write() -> None:
            self._session.add(
                AccountRow(
                    id=account.account_id,
                    provider=account.identity.provider,
                    provider_subject=account.identity.subject,
                    email=account.identity.email,
                    nickname=account.nickname,
                    role=account.role,
                    created_at=account.created_at,
                    last_login_at=account.last_login_at,
                )
            )
            # 같은 신원이 이미 있으면 유일 제약 위반이 여기서 드러난다. 그것을 도메인이 아는
            # 결과로 바꿔 올린다 — 저장 기술 예외를 그대로 올리면 500이 되고, 도메인 계층은
            # 그 예외 타입을 알 수 없어(저장 기술을 모른다) 잡을 수도 없다.
            self._flush_or_conflict("같은 계정이 동시에 만들어졌습니다. 다시 시도해주세요.")

        await self._run(write)

    def _flush_or_conflict(self, message: str) -> None:
        try:
            self._session.flush()
        except IntegrityError as error:
            raise ConcurrentAccountWrite(message) from error

    async def update_email(self, account_id: str, email: str | None) -> None:
        def write() -> None:
            self._session.execute(
                update(AccountRow).where(AccountRow.id == account_id).values(email=email)
            )
            self._session.flush()

        await self._run(write)

    async def record_login(self, account_id: str, *, at: datetime) -> None:
        moment = at

        def write() -> None:
            # 없는 계정이면 0행 갱신으로 끝난다. 이 기록은 로그인을 막아서는 안 되므로 예외로
            # 만들지 않는다.
            self._session.execute(
                update(AccountRow).where(AccountRow.id == account_id).values(last_login_at=moment)
            )

        await self._run(write)

    async def get_profile(self, account_id: str) -> UserProfile | None:
        def read() -> UserProfile | None:
            row = (
                self._profiles.pop(account_id)
                if account_id in self._profiles
                else self._session.scalars(
                    select(UserProfileRow).where(UserProfileRow.account_id == account_id)
                ).one_or_none()
            )
            if row is None:
                return None
            return UserProfile(
                profile_id=row.id,
                account_id=row.account_id,
                eligibility_facts=_facts_to_domain(row),
                preferences=Preferences(
                    interest_categories=list(row.interest_categories),
                    interest_regions=list(row.interest_regions),
                    activity_mode=row.activity_mode,
                ),
                updated_at=row.updated_at,
            )

        return await self._run(read)

    async def save_profile(self, profile: UserProfile) -> None:
        def write() -> None:
            row = self._session.scalars(
                select(UserProfileRow).where(UserProfileRow.account_id == profile.account_id)
            ).one_or_none()
            if row is None:
                row = UserProfileRow(id=profile.profile_id, account_id=profile.account_id)
                self._session.add(row)
            # 기존 행이 있으면 그 식별자를 유지한다. 계정당 프로필은 하나라 호출부가 새 식별자를
            # 만들어 넘겨도 같은 프로필의 갱신이며, 식별자를 바꾸면 그것을 가리키던 참조가 끊긴다.
            _apply_facts(profile.eligibility_facts, row)
            row.interest_categories = list(profile.preferences.interest_categories)
            row.interest_regions = list(profile.preferences.interest_regions)
            row.activity_mode = profile.preferences.activity_mode
            row.updated_at = profile.updated_at
            self._flush_or_conflict("프로필이 동시에 저장됐습니다. 다시 시도해주세요.")

        await self._run(write)

    async def delete_profile(self, account_id: str) -> bool:
        def write() -> bool:
            result: Any = self._session.execute(
                delete(UserProfileRow).where(UserProfileRow.account_id == account_id)
            )
            return bool(result.rowcount)

        return await self._run(write)

    async def save_snapshot(self, snapshot: ProfileSnapshot) -> None:
        def write() -> None:
            # 갱신 경로가 없다 — 스냅샷은 그때의 사실을 굳힌 기록이라 같은 식별자로 다시 쓰면
            # 근거가 바뀐다. 중복 식별자는 기본키 위반으로 드러난다.
            row = ProfileSnapshotRow(
                id=snapshot.snapshot_id,
                account_id=snapshot.account_id,
                taken_at=snapshot.taken_at,
            )
            _apply_facts(snapshot.eligibility_facts, row)
            self._session.add(row)
            self._session.flush()

        await self._run(write)

    async def get_snapshot(self, snapshot_id: str) -> ProfileSnapshot | None:
        def read() -> ProfileSnapshot | None:
            row = self._session.get(ProfileSnapshotRow, snapshot_id)
            if row is None:
                return None
            return ProfileSnapshot(
                snapshot_id=row.id,
                account_id=row.account_id,
                eligibility_facts=_facts_to_domain(row),
                taken_at=row.taken_at,
            )

        return await self._run(read)

    async def set_nickname(
        self, account_id: str, nickname: str, *, only_if_empty: bool = False
    ) -> str:
        def write() -> str:
            query = update(AccountRow).where(AccountRow.id == account_id)
            if only_if_empty:
                query = query.where(AccountRow.nickname.is_(None))
            self._session.execute(query.values(nickname=nickname))
            self._session.flush()
            value = self._session.execute(
                select(AccountRow.nickname).where(AccountRow.id == account_id)
            ).scalar_one()
            assert value is not None
            return value

        return await self._run(write)

    async def delete_account(self, account_id: str) -> None:
        def write() -> None:
            self._session.execute(
                delete(ProfileSnapshotRow).where(ProfileSnapshotRow.account_id == account_id)
            )
            self._session.execute(
                delete(UserProfileRow).where(UserProfileRow.account_id == account_id)
            )
            self._session.execute(delete(AccountRow).where(AccountRow.id == account_id))
            self._session.flush()

        await self._run(write)
