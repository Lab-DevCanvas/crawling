"""
Alembic 실행 환경 — 어떤 DB에 어떤 메타데이터를 견주는지 정한다.

접속 문자열을 `alembic.ini`에 적지 않고 설정 단일 진입점에서 읽는 이유: 비밀값을 커밋되는
파일에 두지 않기 위함이고, 이 저장소는 환경변수를 `Settings` 밖에서 읽는 것을 검사기로 막는다.

**`alembic.ini`는 ASCII만 쓴다.** Alembic이 그 파일을 `configparser`로 읽는데, 그때 쓰는 인코딩이
인터프리터의 기본값이라 기계마다 다르다 — UTF-8이 아닌 환경에서는 한국어 주석 한 줄 때문에
`alembic` 명령 자체가 뜨지 않는다(실제로 그렇게 실패했다). 그래서 설정 파일에 적고 싶은 설명은
이 파일로 옮긴다. 파이썬 소스는 항상 UTF-8로 읽히므로 같은 문제가 생기지 않는다.

`target_metadata`는 `src/infra/postgres/opportunity_tables.py`의 메타데이터다 — 이후
`alembic revision --autogenerate`가 이 메타데이터와 실제 DB를 비교해 차이를 만든다. 즉 모델이
스키마의 단일 출처이고 마이그레이션은 그 변화의 기록이다.
"""

from logging.config import fileConfig

from alembic import context

from src.infra.postgres.engine import get_engine
from src.infra.postgres.opportunity_tables import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """SQL 문만 출력한다(DB에 붙지 않는다) — 배포 전에 무엇이 실행될지 검토할 때 쓴다."""
    context.configure(
        url=get_engine().url.render_as_string(hide_password=False),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    with get_engine().connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            # 타입 변경도 차이로 잡는다 — 기본값은 무시하므로 칼럼 타입만 바뀐 변경이 조용히
            # 누락된다.
            compare_type=True,
            compare_server_default=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
