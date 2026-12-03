import uuid

from sqlalchemy import func, select

from app.models import Message
from tests.conftest import FakeChatModel


async def count_messages(session_factory, conversation_id) -> int:
    async with session_factory() as session:
        query = select(func.count(Message.id)).where(
            Message.conversation_id == conversation_id
        )
        return (await session.execute(query)).scalar_one()


async def test_anonymous_gets_401(client, user_a):
    _, conversation_a, _ = user_a

    response = await client.post(
        "/chat/answer",
        json={"conversation_id": str(conversation_a.id), "message": "안녕"},
    )

    assert response.status_code == 401


async def test_owner_gets_answer(client, user_a, session_factory):
    _, conversation_a, headers_a = user_a

    response = await client.post(
        "/chat/answer",
        json={"conversation_id": str(conversation_a.id), "message": "안녕"},
        headers=headers_a,
    )

    assert response.status_code == 200
    assert response.json() == {
        "result": {"message": "fake-ai-answer", "is_enough": False}
    }
    # 픽스처 메시지 1개 + 사용자 메시지 + AI 답변
    assert await count_messages(session_factory, conversation_a.id) == 3


async def test_other_user_cannot_write_and_no_llm_call(
    client, user_a, user_b, session_factory
):
    _, conversation_a, _ = user_a
    _, _, headers_b = user_b

    response = await client.post(
        "/chat/answer",
        json={"conversation_id": str(conversation_a.id), "message": "안녕"},
        headers=headers_b,
    )

    assert response.status_code == 404
    assert FakeChatModel.calls == 0
    assert await count_messages(session_factory, conversation_a.id) == 1


async def test_other_user_cannot_attach_image(client, user_a, user_b, session_factory):
    _, conversation_a, _ = user_a
    _, _, headers_b = user_b

    response = await client.post(
        "/chat/answer",
        json={
            "conversation_id": str(conversation_a.id),
            "image_url": "http://test/storage/a/b.png",
            "is_image": True,
        },
        headers=headers_b,
    )

    assert response.status_code == 404
    assert await count_messages(session_factory, conversation_a.id) == 1


async def test_missing_conversation_gets_404(client, user_a):
    _, _, headers_a = user_a

    response = await client.post(
        "/chat/answer",
        json={"conversation_id": str(uuid.uuid4()), "message": "안녕"},
        headers=headers_a,
    )

    assert response.status_code == 404
    assert FakeChatModel.calls == 0
