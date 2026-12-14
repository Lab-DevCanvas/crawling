"""
관계형 저장 모델과 마이그레이션의 계약 테스트 — **실제 DB 없이** 돌아간다.

역할/범위: 접속 문자열이 아직 없어도 확인할 수 있는 것을 전부 여기서 확인한다. 그래야
"접속 문자열만 넣으면 바로 동작한다"가 희망이 아니라 검증된 사실이 된다.

확인하는 것: 모델이 PostgreSQL DDL로 실제 렌더링되는가, 마이그레이션이 그 DDL을 빠짐없이
담고 있는가, 값 목록이 DB 제약으로도 새겨졌는가, 설정이 없을 때의 동작이 규칙대로인가.

실제 접속이 필요한 검증은 CI의 "관계형 저장소 스키마" 단계가 맡는다 — 마이그레이션이 진짜 DB에서
적용되는가, 적용 결과가 모델과 일치하는가, 되돌릴 수 있는가. 그 단계는 `DATABASE_URL`이 있을 때만
돌고, 검사 목록의 단일 출처는 `docs/ci-cd.md`다.
"""

import re

import pytest
from sqlalchemy import Enum as SaEnum
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

from src.core.types.opportunity import enums as opportunity_enums
from src.infra.postgres import engine as pg_engine
from src.infra.postgres.opportunity_tables import Base

_DIALECT = postgresql.dialect()
_MIGRATION = __import__(
    "importlib"
).import_module  # 아래 fixture에서 파일 경로로 직접 로드한다(패키지가 아니므로)


def _load_initial_migration():
    import importlib.util
    from pathlib import Path

    path = (
        Path(__file__).resolve().parents[2]
        / "migrations"
        / "versions"
        / "0001_opportunity_initial.py"
    )
    spec = importlib.util.spec_from_file_location("initial_migration_under_test", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


# ── 모델이 실제 PostgreSQL DDL이 되는가 ──────────────────────────────────


def test_every_table_renders_as_postgresql_ddl():
    """방언 없이 정의만 해두면 실제 적용 시점에야 문제가 드러난다 — 미리 렌더링해 본다."""
    for table in Base.metadata.sorted_tables:
        ddl = str(CreateTable(table).compile(dialect=_DIALECT))
        assert ddl.strip().startswith("CREATE TABLE"), table.name


def test_expected_tables_exist():
    """테이블 묶음이 통째로 빠지는 일을 막는다 — 자식 테이블 하나가 사라지면 그 값이 저장되지
    않는데, 모델만 보면 관계 선언이 남아 있어 알아채기 어렵다."""
    names = set(Base.metadata.tables)
    assert "opportunities" in names
    for child in (
        "opportunity_sources",
        "opportunity_organizations",
        "opportunity_categories",
        "opportunity_target_groups",
        "opportunity_regions",
        "opportunity_eligibility",
        "opportunity_benefits",
        "opportunity_documents",
        "opportunity_job_details",
        "opportunity_evidence",
    ):
        assert child in names, child


# ── 어휘가 DB 제약으로도 새겨졌는가 ──────────────────────────────────────


def test_enum_columns_carry_the_full_value_list():
    """애플리케이션을 거치지 않는 쓰기(수동 SQL, 이관 스크립트)도 허용 값 밖 문자열을 넣지
    못하게 한다. 파이썬 쪽 목록과 DB 제약이 갈리면 그 방어가 뚫린다."""
    for table in Base.metadata.sorted_tables:
        for column in table.columns:
            if not isinstance(column.type, SaEnum):
                continue
            python_enum = column.type.enum_class
            assert python_enum is not None, f"{table.name}.{column.name}"
            expected = [member.value for member in python_enum]
            assert list(column.type.enums) == expected, f"{table.name}.{column.name}"


def test_stored_enum_values_are_values_not_member_names():
    """`values_callable`을 빠뜨리면 SQLAlchemy가 멤버 **이름**을 저장한다. 지금은 이름과 값이
    같아 결과가 같지만, 그 규칙이 깨지는 날 조용히 다른 문자열이 저장된다."""
    for table in Base.metadata.sorted_tables:
        for column in table.columns:
            if isinstance(column.type, SaEnum) and column.type.enum_class is not None:
                assert column.type.values_callable is not None, f"{table.name}.{column.name}"


# ── 계산값이 칼럼으로 새지 않았는가 ──────────────────────────────────────


def test_no_stored_status_column():
    """모집 상태는 기간에서 계산한다. 칼럼으로 두면 어제 모집중이던 공고가 오늘도 모집중이다.

    이름 규약(`_status` 접미사)만 보면 `cached_state` 같은 다른 이름으로 같은 값을 저장하는 것을
    놓친다. 그래서 **값 목록으로도** 본다 — 계산 결과가 될 수 있는 어휘를 담는 칼럼이 있으면
    이름이 무엇이든 실패한다.
    """
    table = Base.metadata.tables["opportunities"]
    columns = set(table.columns.keys())
    assert "status" not in columns
    # 품질 게이트 판정은 계산값이 아니라 저장값이므로 대상이 아니다.
    assert {c for c in columns if c.endswith("_status")} == {"publish_status"}

    # 값이 겹치는 것만으로는 판정할 수 없다 — 기간 종류와 모집 상태는 "상시 모집" 철자를
    # 일부러 같게 두었다(그래야 상태를 계산할 때 문자열을 변환하지 않는다). 그래서 어휘가
    # 무엇인지로 본다.
    for column in table.columns:
        if isinstance(column.type, SaEnum):
            assert column.type.enum_class is not opportunity_enums.OpportunityStatus, (
                f"{column.name}: 계산으로 얻는 모집 상태를 담는 칼럼이다 — "
                "저장하지 않고 compute_status()로 구한다"
            )


# ── 마이그레이션이 모델을 빠짐없이 담았는가 ──────────────────────────────


def test_initial_migration_creates_every_table_and_enum():
    """모델에 테이블을 더하고 마이그레이션을 빠뜨리면, 접속 문자열을 넣은 날에야 드러난다."""
    migration = _load_initial_migration()
    ddl = " ".join(migration._UPGRADE_STATEMENTS)

    for table in Base.metadata.sorted_tables:
        assert re.search(rf"CREATE TABLE {re.escape(table.name)}\b", ddl), table.name

    enum_names = {
        column.type.name
        for table in Base.metadata.sorted_tables
        for column in table.columns
        if isinstance(column.type, SaEnum) and column.type.name
    }
    for name in enum_names:
        assert f"CREATE TYPE {name} AS ENUM" in ddl, name


def test_initial_migration_enum_values_match_the_python_enums():
    """ENUM에 값을 더하고 마이그레이션을 고치지 않으면 여기서 실패한다.

    이 축은 **Alembic의 자동 생성이 원래 잡지 못한다** — 기존 타입에 값이 추가된 것을 차이로
    보지 않기 때문이다. 그래서 접속 문자열이 생긴 뒤에도 자동으로 해소되지 않고, 값을 쓰는
    순간 실행 시점에 거부당한다. 기계가 미리 잡아야 하는 이유가 여기 있다.
    """
    migration = _load_initial_migration()
    ddl = " ".join(migration._UPGRADE_STATEMENTS)

    for table in Base.metadata.sorted_tables:
        for column in table.columns:
            if not isinstance(column.type, SaEnum) or not column.type.name:
                continue
            match = re.search(
                rf"CREATE TYPE {re.escape(column.type.name)} AS ENUM \(([^)]*)\)", ddl
            )
            assert match, f"{column.type.name}: 마이그레이션에 타입 생성문이 없다"
            in_migration = {value.strip().strip("'") for value in match.group(1).split(",")}
            in_python = set(column.type.enums)
            assert in_migration == in_python, (
                f"{column.type.name}: 마이그레이션과 어휘가 다르다. "
                f"마이그레이션에만 {sorted(in_migration - in_python)}, "
                f"어휘에만 {sorted(in_python - in_migration)} — "
                "값을 더했다면 새 리비전에 ALTER TYPE ... ADD VALUE를 넣을 것"
            )


def test_initial_migration_indexes_match_the_model():
    migration = _load_initial_migration()
    ddl = " ".join(migration._UPGRADE_STATEMENTS)

    for table in Base.metadata.sorted_tables:
        for index in table.indexes:
            rendered = " ".join(str(CreateIndex(index).compile(dialect=_DIALECT)).split())
            assert rendered in ddl, index.name


def test_downgrade_removes_everything_upgrade_created():
    """되돌릴 수 없는 마이그레이션은 되돌릴 수 없다는 사실을 적용해 본 뒤에 알게 된다."""
    migration = _load_initial_migration()
    drop_ddl = " ".join(migration._DOWNGRADE_STATEMENTS)

    for table in Base.metadata.sorted_tables:
        assert f"DROP TABLE IF EXISTS {table.name}" in drop_ddl, table.name


def test_migration_holds_frozen_ddl_not_live_metadata():
    """마이그레이션이 실행 시점에 모델을 읽어 테이블을 만들면, 모델이 바뀔 때 과거 마이그레이션의
    결과까지 바뀐다 — 그러면 "언제 무엇이 만들어졌는가"를 되짚을 수 없다."""
    from pathlib import Path

    source = (
        Path(__file__).resolve().parents[2]
        / "migrations"
        / "versions"
        / "0001_opportunity_initial.py"
    ).read_text(encoding="utf-8")

    # 산문으로 모델 파일을 **가리키는** 것은 괜찮다(DDL이 어디서 왔는지 밝히는 설명이다).
    # 금지되는 것은 실행 시점에 그 모델을 **불러오는** 것이라, 주석이 아니라 실제 import를 본다.
    import ast

    imported = {
        node.module or ""
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.ImportFrom)
    } | {
        alias.name
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    assert not [m for m in imported if "opportunity_tables" in m or "src." in m], imported
    assert "create_all" not in source


# ── 접속 문자열이 없을 때의 동작 ─────────────────────────────────────────


def test_is_configured_is_false_without_a_url(monkeypatch):
    """값이 없으면 이 경로 전체가 꺼진 것으로 본다 — 테스트와 CI가 건너뛰는 기준이다."""
    monkeypatch.setenv("DATABASE_URL", "")
    pg_engine.get_settings.cache_clear()
    pg_engine.reset_engine_cache()

    assert pg_engine.is_configured() is False


def test_get_engine_fails_loudly_without_a_url(monkeypatch):
    """꺼져 있는 것과, 설정이 없는데 쓰려 하는 것은 다르다. 후자가 조용히 넘어가면 아무것도
    저장되지 않았는데 성공한 것처럼 보인다."""
    monkeypatch.setenv("DATABASE_URL", "")
    pg_engine.get_settings.cache_clear()
    pg_engine.reset_engine_cache()

    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        pg_engine.get_engine()


@pytest.mark.parametrize("scheme", ["postgresql", "postgres"])
def test_both_url_schemes_resolve_to_the_psycopg_driver(monkeypatch, scheme):
    """`postgres://` 표기도 흔히 쓰인다. 드라이버를 명시하지 않으면 SQLAlchemy가 설치돼 있지
    않은 다른 드라이버를 찾다가 실패한다."""
    monkeypatch.setenv("DATABASE_URL", f"{scheme}://u:p@localhost:5432/db")
    pg_engine.get_settings.cache_clear()
    pg_engine.reset_engine_cache()

    assert pg_engine.get_engine().url.drivername == "postgresql+psycopg"

    pg_engine.get_settings.cache_clear()
    pg_engine.reset_engine_cache()


def test_enums_module_is_the_only_source_of_values():
    """저장 모델이 값 목록을 따로 적지 않고 어휘 모듈을 참조하는지 확인한다."""
    from pathlib import Path

    source = (
        Path(__file__).resolve().parents[2] / "src" / "infra" / "postgres" / "opportunity_tables.py"
    ).read_text(encoding="utf-8")

    for member in opportunity_enums.OpportunityType:
        assert f'"{member.value}"' not in source, (
            f"{member.value} — 값 목록을 저장 모델에 다시 적지 않는다(어휘 모듈이 단일 출처)"
        )


def test_the_pool_does_not_hold_a_connection_past_the_poolers_patience():
    """커넥션을 **얼마나 오래 붙잡는가.**

    이 값이 없으면(SQLAlchemy 기본 -1) 영원히 붙잡는다. 그런데 사이에 있는 연결 풀러는 제
    기준으로 먼저 끊는다 — pgbouncer의 `server_idle_timeout`은 기본 600초다. 끊긴 커넥션은
    우리 풀에 살아 있는 것처럼 남고, 그것을 집은 사용자 요청이 오류를 받는다. 2026-12-10
    오후에 실제로 그렇게 났다.

    `pool_pre_ping`만으로는 모자란다: 그것은 꺼낼 때 한 번 보는 것이어서, 꺼낸 **뒤에**
    끊기면 막지 못한다. 둘 다 있어야 하고, 재활용 간격이 풀러의 기준보다 커지면 이 설정은
    아무 일도 하지 않는다.
    """
    from src.infra.postgres import engine as pg_engine

    #: pgbouncer `server_idle_timeout`의 기본값.
    pooler_patience = 600

    assert 0 < pg_engine._POOL_RECYCLE_SECONDS < pooler_patience, (
        "재활용 간격이 풀러가 끊는 시간보다 짧아야 한다"
    )
