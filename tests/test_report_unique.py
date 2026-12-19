import asyncio
import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.models import Conversation, Lemon, Message
from app.models.report import Report
from tests.conftest import FakeExtractor, create_report, make_user

DUPLICATE_DETAIL = {"detail": "Report already exists for this conversation"}


async def report_count(session_factory) -> int:
    async with session_factory() as session:
        return (
            await session.execute(select(func.count()).select_from(Report))
        ).scalar_one()


async def lemon_count(session_factory, user) -> int:
    async with session_factory() as session:
        query = select(Lemon.lemon_count).where(Lemon.user_id == user.id)
        return (await session.execute(query)).scalar_one()


async def add_conversation(session_factory, user) -> Conversation:
    """같은 사용자의 두 번째 대화를 만든다."""
    async with session_factory() as session:
        conversation = Conversation(
            user_id=user.id, date=date.today() - timedelta(days=1)
        )
        session.add(conversation)
        await session.flush()
        session.add(
            Message(
                conversation_id=conversation.id,
                is_from_user=True,
                message="private-fixture-message-2",
                index=0,
            )
        )
        await session.commit()
        return conversation


async def test_report_is_saved_for_a_conversation(client, session_factory, user_a):
    _, conversation, headers = user_a

    await create_report(client, conversation, headers)

    assert await report_count(session_factory) == 1


async def test_db_rejects_second_report_for_same_conversation(
    client, session_factory, user_a
):
    _, conversation, headers = user_a
    report_id = await create_report(client, conversation, headers)

    # API의 사전 확인을 거치지 않고 DB에 직접 넣어, 제약만으로 막히는지 본다.
    async with session_factory() as session:
        first = await session.get(Report, uuid.UUID(report_id))
        session.add(
            Report(
                conversation_id=conversation.id,
                emotion_id=first.emotion_id,
                report_summary_id=first.report_summary_id,
            )
        )
        with pytest.raises(IntegrityError) as exc_info:
            await session.commit()

    assert "uq_report_conversation_id" in str(exc_info.value)
    assert await report_count(session_factory) == 1


async def test_same_conversation_concurrent_requests_create_one_report(
    client, session_factory, monkeypatch
):
    # 레몬을 넉넉히 줘서 레몬이 아니라 제약이 결과를 정하게 한다.
    user, conversation, headers = await make_user(session_factory, lemons=2)

    # 두 요청이 모두 "기존 리포트 확인"을 통과한 뒤에 저장하도록 LLM 단계에서 서로를 기다리게 한다.
    arrived = 0
    both_arrived = asyncio.Event()
    original = FakeExtractor.get_keywords

    async def wait_for_the_other(self, chat_history):
        nonlocal arrived
        arrived += 1
        if arrived == 2:
            both_arrived.set()
        try:
            await asyncio.wait_for(both_arrived.wait(), timeout=2)
        except asyncio.TimeoutError:
            pass
        return await original(self, chat_history)

    monkeypatch.setattr(FakeExtractor, "get_keywords", wait_for_the_other)

    responses = await asyncio.gather(
        *[
            client.post(
                "/report/create-daily",
                json={"conversation_id": str(conversation.id)},
                headers=headers,
            )
            for _ in range(2)
        ]
    )

    assert sorted(r.status_code for r in responses) == [200, 409]
    loser = next(r for r in responses if r.status_code == 409)
    assert loser.json() == DUPLICATE_DETAIL
    assert await report_count(session_factory) == 1
    # 진 요청의 레몬 차감은 롤백된다.
    assert await lemon_count(session_factory, user) == 1


async def test_different_conversations_of_same_user_each_succeed(
    client, session_factory
):
    user, conversation1, headers = await make_user(session_factory, lemons=2)
    conversation2 = await add_conversation(session_factory, user)

    await create_report(client, conversation1, headers)
    await create_report(client, conversation2, headers)

    assert await report_count(session_factory) == 2
    assert await lemon_count(session_factory, user) == 0
