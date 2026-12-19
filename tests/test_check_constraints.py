import pytest
from pydantic import ValidationError
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError

from app.models import Lemon
from app.models.report import Emotion
from app.schemas.lemon import LemonUpdate

EMOTION_SCORES = [
    "comfortable_score",
    "happy_score",
    "sad_score",
    "joyful_score",
    "annoyed_score",
    "lethargic_score",
]


async def test_db_rejects_negative_lemon_count(session_factory, user_a):
    user, _, _ = user_a

    async with session_factory() as session:
        with pytest.raises(IntegrityError) as exc_info:
            await session.execute(
                update(Lemon).where(Lemon.user_id == user.id).values(lemon_count=-1)
            )

    assert "ck_lemon_count_non_negative" in str(exc_info.value)


async def test_db_allows_zero_lemon_count(session_factory, user_a):
    user, _, _ = user_a

    async with session_factory() as session:
        await session.execute(
            update(Lemon).where(Lemon.user_id == user.id).values(lemon_count=0)
        )
        await session.commit()


@pytest.mark.parametrize("column", EMOTION_SCORES)
async def test_db_rejects_negative_emotion_score(session_factory, column):
    async with session_factory() as session:
        session.add(Emotion(total_score=0, **{column: -1}))
        with pytest.raises(IntegrityError) as exc_info:
            await session.commit()

    assert f"ck_emotion_{column}_non_negative" in str(exc_info.value)


async def test_db_allows_negative_total_score(session_factory):
    async with session_factory() as session:
        session.add(Emotion(total_score=-10))
        await session.commit()


def test_lemon_schema_rejects_negative_count():
    with pytest.raises(ValidationError):
        LemonUpdate(lemon_count=-1)

    assert LemonUpdate(lemon_count=0).lemon_count == 0
