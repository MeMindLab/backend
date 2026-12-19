import asyncio
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select, text

from app.models import Conversation, Lemon, Message
from app.models.report import Emotion, Report, ReportSummary, Tags
from app.repository.report import ReportRepository
from tests.conftest import FakeExtractor, make_user

REPORT_TABLES = (Report, ReportSummary, Tags, Emotion)


async def lemon_count(session_factory, user) -> int:
    async with session_factory() as session:
        query = select(Lemon.lemon_count).where(Lemon.user_id == user.id)
        return (await session.execute(query)).scalar_one()


async def report_rows(session_factory) -> dict:
    """리포트 생성이 만드는 네 테이블의 행 수."""
    async with session_factory() as session:
        return {
            model.__tablename__: (
                await session.execute(select(func.count()).select_from(model))
            ).scalar_one()
            for model in REPORT_TABLES
        }


def no_rows() -> dict:
    return {model.__tablename__: 0 for model in REPORT_TABLES}


async def create(client, conversation, headers):
    return await client.post(
        "/report/create-daily",
        json={"conversation_id": str(conversation.id)},
        headers=headers,
    )


async def boom(*args, **kwargs):
    raise RuntimeError("의도한 실패")


async def test_success_saves_report_and_uses_one_lemon(client, session_factory, user_a):
    user, conversation, headers = user_a

    response = await create(client, conversation, headers)

    assert response.status_code == 200
    assert await lemon_count(session_factory, user) == 0
    assert await report_rows(session_factory) == {
        model.__tablename__: 1 for model in REPORT_TABLES
    }


async def test_no_lemon_is_rejected_without_llm_call(client, session_factory):
    user, conversation, headers = await make_user(session_factory, lemons=0)

    response = await create(client, conversation, headers)

    assert response.status_code == 400
    assert response.json() == {"detail": "Insufficient lemons"}
    assert FakeExtractor.calls == 0
    assert await report_rows(session_factory) == no_rows()


async def test_llm_failure_keeps_lemon_and_saves_nothing(
    client, session_factory, user_a, monkeypatch
):
    user, conversation, headers = user_a
    monkeypatch.setattr(FakeExtractor, "get_summary", boom)

    with pytest.raises(RuntimeError):
        await create(client, conversation, headers)

    assert await lemon_count(session_factory, user) == 1
    assert await report_rows(session_factory) == no_rows()


async def test_save_failure_rolls_back_rows_and_lemon(
    client, session_factory, user_a, monkeypatch
):
    user, conversation, headers = user_a
    # 요약·태그·감정까지 저장한 뒤 마지막 리포트 행에서 실패하게 한다.
    monkeypatch.setattr(ReportRepository, "create_report", boom)

    with pytest.raises(RuntimeError):
        await create(client, conversation, headers)

    assert await lemon_count(session_factory, user) == 1
    assert await report_rows(session_factory) == no_rows()


async def test_last_lemon_is_used_once_by_concurrent_requests(
    client, session_factory, user_a, monkeypatch
):
    user, conversation1, headers = user_a
    async with session_factory() as session:
        conversation2 = Conversation(
            user_id=user.id, date=date.today() - timedelta(days=1)
        )
        session.add(conversation2)
        await session.flush()
        session.add(
            Message(
                conversation_id=conversation2.id,
                is_from_user=True,
                message="private-fixture-message-2",
                index=0,
            )
        )
        await session.commit()

    # 두 요청이 모두 잔액 확인을 통과한 뒤에야 진행하도록 LLM 단계에서 서로를 기다리게 한다.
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
        create(client, conversation1, headers),
        create(client, conversation2, headers),
    )

    assert sorted(r.status_code for r in responses) == [200, 400]
    assert await lemon_count(session_factory, user) == 0
    assert (await report_rows(session_factory))["report"] == 1


async def test_no_transaction_is_open_while_calling_llm(
    client, session_factory, user_a, monkeypatch
):
    _, conversation, headers = user_a
    seen = {}
    original = FakeExtractor.get_keywords

    async def count_open_transactions(self, chat_history):
        # LLM 응답을 기다리는 동안 DB 연결을 쥔 요청이 있는지 DB 쪽에서 본다.
        async with session_factory() as session:
            query = text(
                "select count(*) from pg_stat_activity "
                "where datname = current_database() "
                "and state = 'idle in transaction' and pid <> pg_backend_pid()"
            )
            seen["open"] = (await session.execute(query)).scalar_one()
        return await original(self, chat_history)

    monkeypatch.setattr(FakeExtractor, "get_keywords", count_open_transactions)

    response = await create(client, conversation, headers)

    assert response.status_code == 200
    assert seen["open"] == 0
