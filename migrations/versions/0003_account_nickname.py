"""계정 표시용 닉네임 칼럼. 기존 계정은 첫 조회 때 생성한다."""

import sqlalchemy as sa
from alembic import op

revision = "0003_account_nickname"
down_revision = "0002_account_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("accounts", sa.Column("nickname", sa.String(40), nullable=True))


def downgrade() -> None:
    op.drop_column("accounts", "nickname")
