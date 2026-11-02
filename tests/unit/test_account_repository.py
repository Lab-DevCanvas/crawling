"""
계정 저장소의 **스키마 계약**과, DB 서버 없이 확인할 수 있는 저장 동작.

역할/범위: 테이블 메타데이터와 마이그레이션이 도메인 어휘·결정과 어긋나지 않는지, 저장소가 Port를
만족하는지, 프로필 삭제가 계정과 스냅샷을 건드리지 않는지를 본다. PostgreSQL 고유 동작(ENUM 타입,
`CASCADE` DDL)은 실제 서버가 필요해 여기서 보지 않는다 — 접속 문자열이 있을 때 도는 CI 단계가 맡는다.

저장 동작 검사는 메모리 SQLite를 쓴다. 계정 모델의 JSON 칼럼이 방언별 변형을 가져서 같은 모델을
그대로 올릴 수 있기 때문이다.
"""

import asyncio
import importlib.util
import inspect
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import Enum as SaEnum
from sqlalchemy import UniqueConstraint, create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from src.core.ports.account_repository import AccountRepositoryPort
from src.core.types.account import enums as account_enums
from src.core.types.account.models import (
    Account,
    EligibilityFacts,
    Preferences,
    ProfileSnapshot,
    ProviderIdentity,
    UserProfile,
)
from src.infra.postgres.account_repository import PostgresAccountRepository
from src.infra.postgres.account_tables import AccountBase
from src.shared.errors.account import ConcurrentAccountWrite

_TABLES = AccountBase.metadata.tables
_NOW = datetime(2026, 10, 10, 9, 0, tzinfo=UTC)


def _load_migration():
    path = (
        Path(__file__).resolve().parents[2] / "migrations" / "versions" / "0002_account_initial.py"
    )
    spec = importlib.util.spec_from_file_location("account_migration_under_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _enum_columns():
    return [
        (table.name, column)
        for table in AccountBase.metadata.sorted_tables
        for column in table.columns
        if isinstance(column.type, SaEnum)
    ]


# ── 제약 ────────────────────────────────────────────────────────────────


def test_account_is_unique_on_provider_and_subject():
    """같은 사람이 (제공자, 불변 식별자)로 두 행을 갖지 못해야 조회가 모호해지지 않는다."""
    uniques = {
        tuple(c.name for c in constraint.columns)
        for constraint in _TABLES["accounts"].constraints
        if isinstance(constraint, UniqueConstraint)
    }
    assert ("provider", "provider_subject") in uniques


def test_email_does_not_identify_an_account():
    """이메일에 유일 제약이나 유일 인덱스가 걸리면 가려진 주소를 쓰는 사람의 계정이 충돌한다."""
    table = _TABLES["accounts"]
    for constraint in table.constraints:
        if isinstance(constraint, UniqueConstraint):
            assert "email" not in {c.name for c in constraint.columns}
    for index in table.indexes:
        if index.unique:
            assert "email" not in {c.name for c in index.columns}
    assert not table.columns["email"].unique
    assert table.columns["email"].nullable


def test_one_profile_per_account_is_enforced_by_the_database():
    uniques = {
        tuple(c.name for c in constraint.columns)
        for constraint in _TABLES["user_profiles"].constraints
        if isinstance(constraint, UniqueConstraint)
    }
    assert ("account_id",) in uniques


# ── 어휘 ────────────────────────────────────────────────────────────────


def test_every_enum_column_carries_exactly_the_domain_values():
    """값을 더할 때 `enums.py`만 고치면 칼럼의 허용 값이 따라가야 한다."""
    seen = set()
    for table_name, column in _enum_columns():
        python_enum = column.type.enum_class
        assert python_enum is not None, f"{table_name}.{column.name}"
        assert python_enum.__module__ == account_enums.__name__, f"{table_name}.{column.name}"
        assert list(column.type.enums) == [m.value for m in python_enum], (
            f"{table_name}.{column.name}"
        )
        seen.add(python_enum)
    assert seen == {
        account_enums.Role,
        account_enums.IdentityProvider,
        account_enums.AgeBand,
        account_enums.EducationStage,
        account_enums.EmploymentStatus,
        account_enums.IncomeBand,
        account_enums.ActivityMode,
    }


def test_enum_type_names_do_not_collide_with_opportunity_types():
    """기회 쪽 최초 스키마가 같은 이름의 타입(값 목록이 다르다)을 이미 만든다."""
    from src.infra.postgres.opportunity_tables import Base

    opportunity_types = {
        column.type.name
        for table in Base.metadata.sorted_tables
        for column in table.columns
        if isinstance(column.type, SaEnum)
    }
    account_types = {column.type.name for _, column in _enum_columns()}
    assert account_types.isdisjoint(opportunity_types)


# ── 테이블 구조 ─────────────────────────────────────────────────────────


def test_profile_and_account_are_separate_tables():
    assert {"accounts", "user_profiles", "profile_snapshots"} <= set(_TABLES)
    account_columns = set(_TABLES["accounts"].columns.keys())
    assert not account_columns & {
        "age_band",
        "residence_regions",
        "education_stage",
        "employment_status",
        "income_band",
        "interest_categories",
        "activity_mode",
    }
    fk_targets = {fk.column.table.name for fk in _TABLES["user_profiles"].foreign_keys}
    assert fk_targets == {"accounts"}


def test_snapshot_stores_eligibility_facts_and_never_preferences():
    snapshot_columns = set(_TABLES["profile_snapshots"].columns.keys())
    facts = set(EligibilityFacts.__dataclass_fields__)
    preferences = set(Preferences.__dataclass_fields__)

    assert snapshot_columns == {"id", "account_id", "taken_at"} | facts
    assert not snapshot_columns & preferences


def test_snapshot_references_the_account_not_the_profile():
    """프로필을 참조하면 프로필 삭제가 스냅샷을 지우거나 막는다."""
    fk_targets = {fk.column.table.name for fk in _TABLES["profile_snapshots"].foreign_keys}
    assert fk_targets == {"accounts"}


def test_region_lists_are_code_lists_not_free_columns():
    for table_name in ("user_profiles", "profile_snapshots"):
        for name in ("residence_regions", "activity_regions"):
            assert not _TABLES[table_name].columns[name].nullable


# ── 마이그레이션 ────────────────────────────────────────────────────────


def test_migration_creates_every_table_and_enum_type():
    ddl = " ".join(_load_migration()._UPGRADE_STATEMENTS)
    for table in AccountBase.metadata.sorted_tables:
        assert re.search(rf"CREATE TABLE {re.escape(table.name)}\b", ddl), table.name
    for _, column in _enum_columns():
        assert f"CREATE TYPE {column.type.name} AS ENUM" in ddl, column.type.name


def test_migration_enum_values_match_the_domain_enums():
    """`enums.py`에 값을 더하거나 빼고 새 리비전을 만들지 않으면 여기서 실패한다."""
    ddl = " ".join(_load_migration()._UPGRADE_STATEMENTS)
    for _, column in _enum_columns():
        match = re.search(rf"CREATE TYPE {re.escape(column.type.name)} AS ENUM \(([^)]*)\)", ddl)
        assert match, column.type.name
        in_migration = {value.strip().strip("'") for value in match.group(1).split(",")}
        assert in_migration == set(column.type.enums), column.type.name


def test_migration_unique_constraint_matches_the_model():
    ddl = " ".join(_load_migration()._UPGRADE_STATEMENTS)
    assert "CONSTRAINT uq_accounts_provider_subject UNIQUE (provider, provider_subject)" in ddl


def test_downgrade_drops_exactly_what_upgrade_creates():
    migration = _load_migration()
    up = " ".join(migration._UPGRADE_STATEMENTS)
    down = list(migration._DOWNGRADE_STATEMENTS)

    created_tables = set(re.findall(r"CREATE TABLE (\w+)", up))
    created_types = set(re.findall(r"CREATE TYPE (\w+)", up))
    dropped_tables = {m for s in down for m in re.findall(r"DROP TABLE IF EXISTS (\w+)", s)}
    dropped_types = {m for s in down for m in re.findall(r"DROP TYPE IF EXISTS (\w+)", s)}

    assert created_tables == dropped_tables
    assert created_types == dropped_types
    # 타입을 쓰는 테이블이 남은 채 타입을 지우면 실패한다.
    last_table_drop = max(i for i, s in enumerate(down) if "DROP TABLE" in s)
    first_type_drop = min(i for i, s in enumerate(down) if "DROP TYPE" in s)
    assert last_table_drop < first_type_drop


def test_migration_chains_after_the_opportunity_revision():
    migration = _load_migration()
    assert migration.down_revision == "0001_opportunity_initial"


# ── Port 일치 ───────────────────────────────────────────────────────────


def _as_port(session: Session) -> AccountRepositoryPort:
    """어긋나면 `mypy`가 이 줄에서 실패한다."""
    return PostgresAccountRepository(session)


def test_implementation_has_every_port_method_as_a_coroutine():
    for name, expected in inspect.getmembers(AccountRepositoryPort, predicate=inspect.isfunction):
        if name.startswith("_"):
            continue
        actual = getattr(PostgresAccountRepository, name, None)
        assert actual is not None, name
        assert inspect.iscoroutinefunction(actual), name
        assert list(inspect.signature(actual).parameters) == list(
            inspect.signature(expected).parameters
        ), name


def test_repository_does_not_commit_or_open_its_own_engine():
    source = inspect.getsource(PostgresAccountRepository)
    assert ".commit()" not in source
    assert "create_engine" not in source
    assert "get_settings" not in source


# ── 저장 동작 (메모리 SQLite) ───────────────────────────────────────────


@pytest.fixture
def session():
    from sqlalchemy.pool import StaticPool

    def _enable_foreign_keys(dbapi_connection, _record):
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

    # 스레드로 넘겨 쓰므로 같은 연결을 공유해야 메모리 DB가 유지된다.
    engine: Engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    event.listen(engine, "connect", _enable_foreign_keys)
    AccountBase.metadata.create_all(engine)
    with Session(engine) as db:
        yield db
    engine.dispose()


def _account(account_id: str = "acc-1", subject: str = "sub-1", email: str | None = None):
    return Account(
        account_id=account_id,
        identity=ProviderIdentity(
            provider=account_enums.IdentityProvider.GOOGLE, subject=subject, email=email
        ),
        role=account_enums.Role.USER,
        created_at=_NOW,
    )


def _facts():
    return EligibilityFacts(
        age_band=account_enums.AgeBand.AGE_25_29,
        residence_regions=["11", "26"],
        activity_regions=["41"],
        education_stage=account_enums.EducationStage.ENROLLED_UNDERGRADUATE,
        employment_status=account_enums.EmploymentStatus.STUDENT,
        income_band=account_enums.IncomeBand.UNDISCLOSED,
    )


def _profile(account_id: str = "acc-1"):
    return UserProfile(
        profile_id="prof-1",
        account_id=account_id,
        eligibility_facts=_facts(),
        preferences=Preferences(
            interest_categories=["AI"],
            interest_regions=["11"],
            activity_mode=account_enums.ActivityMode.HYBRID,
        ),
        updated_at=_NOW,
    )


def test_account_is_found_by_provider_and_subject_not_by_email(session):
    repo = PostgresAccountRepository(session)

    async def scenario():
        await repo.create(_account(email="a@example.com"))
        same_person_new_email = ProviderIdentity(
            provider=account_enums.IdentityProvider.GOOGLE,
            subject="sub-1",
            email="changed@example.com",
        )
        other_person_same_email = ProviderIdentity(
            provider=account_enums.IdentityProvider.GOOGLE,
            subject="sub-2",
            email="a@example.com",
        )
        return (
            await repo.find_by_identity(same_person_new_email),
            await repo.find_by_identity(other_person_same_email),
        )

    found, not_found = asyncio.run(scenario())

    assert found is not None and found.account_id == "acc-1"
    assert not_found is None


def test_creating_the_same_identity_twice_raises_a_domain_conflict(session):
    """저장 기술 예외가 그대로 올라가면 500이 된다.

    실제로 일어나는 경로는 탭 두 개에서 동시에 첫 로그인하는 것이고, 그때 사용자가 받아야 할
    답은 "서버 고장"이 아니라 "다시 시도하면 된다"다. 도메인 계층은 저장 기술을 모르므로
    `IntegrityError`를 잡을 수도 없다 — 바꿔 올리는 책임이 이 어댑터에 있다.

    프로필 저장도 **같은 헬퍼**(`_flush_or_conflict`)를 거치므로 따로 고정하지 않는다. 두 곳을
    각각 고정하면 한쪽을 지워도 다른 쪽이 통과해, 어느 쪽이 실제로 막고 있는지 알 수 없다.
    """
    repo = PostgresAccountRepository(session)

    async def scenario():
        await repo.create(_account("acc-1"))
        await repo.create(_account("acc-2"))

    with pytest.raises(ConcurrentAccountWrite):
        asyncio.run(scenario())


def test_record_login_updates_last_login_and_ignores_unknown_account(session):
    repo = PostgresAccountRepository(session)

    async def scenario():
        await repo.create(_account())
        await repo.record_login("acc-1", at=_NOW)
        await repo.record_login("missing", at=_NOW)
        return await repo.find_by_id("acc-1")

    account = asyncio.run(scenario())

    assert account is not None
    assert account.last_login_at is not None
    assert account.last_login_at.replace(tzinfo=UTC) == _NOW


def test_profile_round_trips_and_save_updates_in_place(session):
    repo = PostgresAccountRepository(session)

    async def scenario():
        await repo.create(_account())
        await repo.save_profile(_profile())
        changed = _profile()
        changed.profile_id = "prof-new-id"
        changed.eligibility_facts.residence_regions = ["28"]
        await repo.save_profile(changed)
        return await repo.get_profile("acc-1")

    profile = asyncio.run(scenario())

    assert profile is not None
    assert profile.profile_id == "prof-1"
    assert profile.eligibility_facts.residence_regions == ["28"]
    assert profile.eligibility_facts.age_band is account_enums.AgeBand.AGE_25_29
    assert profile.preferences.activity_mode is account_enums.ActivityMode.HYBRID


def test_delete_profile_reports_whether_anything_was_deleted(session):
    repo = PostgresAccountRepository(session)

    async def scenario():
        await repo.create(_account())
        await repo.save_profile(_profile())
        return (
            await repo.delete_profile("acc-1"),
            await repo.delete_profile("acc-1"),
            await repo.get_profile("acc-1"),
        )

    first, second, remaining = asyncio.run(scenario())

    assert first is True
    assert second is False
    assert remaining is None


def test_deleting_a_profile_keeps_the_account_and_its_snapshots(session):
    repo = PostgresAccountRepository(session)

    async def scenario():
        await repo.create(_account())
        await repo.save_profile(_profile())
        await repo.save_snapshot(
            ProfileSnapshot(
                snapshot_id="snap-1",
                account_id="acc-1",
                eligibility_facts=_facts(),
                taken_at=_NOW,
            )
        )
        await repo.delete_profile("acc-1")
        return await repo.find_by_id("acc-1"), await repo.get_snapshot("snap-1")

    account, snapshot = asyncio.run(scenario())

    assert account is not None
    assert snapshot is not None
    assert snapshot.eligibility_facts.residence_regions == ["11", "26"]
    assert snapshot.eligibility_facts.income_band is account_enums.IncomeBand.UNDISCLOSED


def test_snapshot_is_not_changed_by_later_edits_to_the_source_lists(session):
    repo = PostgresAccountRepository(session)
    facts = _facts()

    async def scenario():
        await repo.create(_account())
        await repo.save_snapshot(
            ProfileSnapshot(
                snapshot_id="snap-1", account_id="acc-1", eligibility_facts=facts, taken_at=_NOW
            )
        )
        facts.residence_regions.append("99")
        session.expire_all()
        return await repo.get_snapshot("snap-1")

    snapshot = asyncio.run(scenario())

    assert snapshot is not None
    assert snapshot.eligibility_facts.residence_regions == ["11", "26"]


def test_record_login_takes_the_moment_as_a_datetime():
    """계약이 타입으로 말한다 — 런타임 검사로 같은 일을 또 하지 않는다.

    예전에는 Port가 이 인자를 느슨하게 둬서 구현이 실행 시점에 타입을 확인했다. 같은 일을 두 곳에서
    하면 한 곳을 지워도 다른 곳이 막아 어느 쪽이 실제로 막는지 알 수 없다. Port를 좁혀 정적 검사가
    잡게 했고, 이 테스트는 그 선언이 느슨해지는 것을 잡는다.
    """
    import inspect

    from src.core.ports.account_repository import AccountRepositoryPort

    for owner in (AccountRepositoryPort, PostgresAccountRepository):
        annotation = inspect.signature(owner.record_login).parameters["at"].annotation
        assert annotation is datetime or annotation == "datetime", f"{owner.__name__}: {annotation}"


def test_missing_rows_come_back_as_none(session):
    repo = PostgresAccountRepository(session)

    async def scenario():
        return (
            await repo.find_by_id("nope"),
            await repo.get_profile("nope"),
            await repo.get_snapshot("nope"),
        )

    assert asyncio.run(scenario()) == (None, None, None)


def test_nickname_updates_and_account_deletion_remove_owned_rows(session):
    async def scenario():
        repo = PostgresAccountRepository(session)
        await repo.create(_account())
        await repo.create(_account("acc-2", "sub-2"))
        assert await repo.set_nickname("acc-1", "첫닉네임", only_if_empty=True) == "첫닉네임"
        assert await repo.set_nickname("acc-1", "다른닉네임", only_if_empty=True) == "첫닉네임"
        assert await repo.set_nickname("acc-1", "수정한닉네임") == "수정한닉네임"
        assert (await repo.find_by_id("acc-1")).nickname == "수정한닉네임"
        await repo.save_profile(_profile())
        await repo.save_snapshot(ProfileSnapshot("snapshot", "acc-1", _facts(), _NOW))
        await repo.delete_account("acc-1")
        assert await repo.find_by_id("acc-1") is None
        assert await repo.get_profile("acc-1") is None
        assert await repo.get_snapshot("snapshot") is None
        assert await repo.find_by_id("acc-2") is not None

    asyncio.run(scenario())
