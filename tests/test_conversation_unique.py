import asyncio
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.models import Conversation, Message
from app.repository.chat import ConversationRepository


async def conversation_count(session_factory, user) -> int:
    async with session_factory() as session:
        query = (
            select(func.count())
            .select_from(Conversation)
            .where(Conversation.user_id == user.id)
        )
        return (await session.execute(query)).scalar_one()


async def start(client, headers, diary_date: date):
    return await client.post(
        "/chat/start", json={"date": diary_date.isoformat()}, headers=headers
    )


async def test_db_rejects_second_conversation_on_same_day(session_factory, user_a):
    user, conversation, _ = user_a

    async with session_factory() as session:
        session.add(Conversation(user_id=user.id, date=conversation.date))
        with pytest.raises(IntegrityError) as exc_info:
            await session.commit()

    assert "uq_conversation_user_date" in str(exc_info.value)
    assert await conversation_count(session_factory, user) == 1


async def test_same_user_other_day_and_other_user_same_day_are_allowed(
    session_factory, user_a, user_b
):
    user, conversation, _ = user_a
    other_user, _, _ = user_b

    async with session_factory() as session:
        session.add(
            Conversation(user_id=user.id, date=conversation.date - timedelta(days=1))
        )
        await session.commit()

    assert await conversation_count(session_factory, user) == 2
    assert await conversation_count(session_factory, other_user) == 1


def test_date_default_is_computed_per_row():
    default = Conversation.__table__.c.date.default

    assert default.is_callable
    assert not default.is_scalar


async def test_start_returns_existing_conversation_for_same_day(client, user_a):
    _, conversation, headers = user_a

    response = await start(client, headers, conversation.date)

    assert response.status_code == 200, response.text
    assert response.json()["conversation_id"] == str(conversation.id)


async def test_concurrent_start_creates_one_conversation(
    client, session_factory, user_a, monkeypatch
):
    user, conversation, headers = user_a
    diary_date = conversation.date - timedelta(days=1)

    arrived = 0
    both_arrived = asyncio.Event()
    original = ConversationRepository.create_conversation

    async def wait_for_the_other(self, user_id, date_object):
        nonlocal arrived
        arrived += 1
        if arrived == 2:
            both_arrived.set()
        try:
            await asyncio.wait_for(both_arrived.wait(), timeout=2)
        except asyncio.TimeoutError:
            pass
        return await original(self, user_id, date_object)

    monkeypatch.setattr(
        ConversationRepository, "create_conversation", wait_for_the_other
    )

    responses = await asyncio.gather(
        *[start(client, headers, diary_date) for _ in range(2)]
    )

    assert [r.status_code for r in responses] == [200, 200]
    ids = {r.json()["conversation_id"] for r in responses}
    assert len(ids) == 1
    assert await conversation_count(session_factory, user) == 2

    async with session_factory() as session:
        query = (
            select(func.count())
            .select_from(Message)
            .where(Message.conversation_id == ids.pop())
        )
        assert (await session.execute(query)).scalar_one() == 1
