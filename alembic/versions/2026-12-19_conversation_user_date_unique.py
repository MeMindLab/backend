"""conversation user_id date unique

Revision ID: 3b8f1c2a9d47
Revises: d20736fd9efe
Create Date: 2026-12-19 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "3b8f1c2a9d47"
down_revision: Union[str, None] = "d20736fd9efe"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 이미 (user_id, date) 중복이 있으면 실패한다. 적용 전에 중복 조회와 정리를 먼저 한다.
    op.create_unique_constraint(
        "uq_conversation_user_date", "conversations", ["user_id", "date"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_conversation_user_date", "conversations", type_="unique")
