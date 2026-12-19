"""lemon emotion non negative check

Revision ID: 7e4a9c1d5b20
Revises: 3b8f1c2a9d47
Create Date: 2026-12-19 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "7e4a9c1d5b20"
down_revision: Union[str, None] = "3b8f1c2a9d47"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

EMOTION_SCORES = [
    "comfortable_score",
    "happy_score",
    "sad_score",
    "joyful_score",
    "annoyed_score",
    "lethargic_score",
]


def upgrade() -> None:
    # 이미 음수인 행이 있으면 실패한다. 적용 전에 위반 행 조회와 정리를 먼저 한다.
    op.create_check_constraint(
        "ck_lemon_count_non_negative", "lemons", "lemon_count >= 0"
    )
    for column in EMOTION_SCORES:
        op.create_check_constraint(
            f"ck_emotion_{column}_non_negative", "emotion", f"{column} >= 0"
        )


def downgrade() -> None:
    for column in reversed(EMOTION_SCORES):
        op.drop_constraint(
            f"ck_emotion_{column}_non_negative", "emotion", type_="check"
        )
    op.drop_constraint("ck_lemon_count_non_negative", "lemons", type_="check")
