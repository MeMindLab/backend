import uuid

import pytest
from sqlalchemy import func, select

from app.models import Image
from app.models.report import DrawingDiary
from app.service.llm import PromptGenerator
from tests.conftest import FakeImageUtil, FakeOpenAIClient, create_report

PNG = {"file": ("photo.png", b"fake-png-bytes", "image/png")}


async def count_rows(session_factory, model) -> int:
    async with session_factory() as session:
        return (await session.execute(select(func.count()).select_from(model))).scalar()


def upload_params(conversation_id) -> dict:
    return {"conversation_id": str(conversation_id), "is_drawing": "false"}


def update_params(conversation_id) -> dict:
    return {
        "conversation_id": str(conversation_id),
        "image_url": "http://test/dalle.png",
        "image_title": "산책",
    }


# ---------- 익명: 토큰이 없으면 401 ----------


async def test_anonymous_cannot_upload(client, user_a):
    _, conversation_a, _ = user_a

    response = await client.post(
        "/upload", params=upload_params(conversation_a.id), files=PNG
    )

    assert response.status_code == 401
    assert FakeImageUtil.uploads == 0


async def test_anonymous_cannot_update_image(client, user_a):
    _, conversation_a, _ = user_a

    response = await client.post(
        "/update-image", params=update_params(conversation_a.id)
    )

    assert response.status_code == 401


async def test_anonymous_cannot_generate_image(client):
    response = await client.post("/generate-image", json=["산책"])

    assert response.status_code == 401
    assert FakeOpenAIClient.image_calls == 0


# ---------- 소유자 A: 기존 응답 형태 그대로 200 ----------


async def test_owner_uploads_image(client, user_a, session_factory):
    user, conversation_a, headers_a = user_a

    response = await client.post(
        "/upload",
        params=upload_params(conversation_a.id),
        files=PNG,
        headers=headers_a,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["conversation_id"] == str(conversation_a.id)
    assert f"Images/{user.id}/{conversation_a.id}/" in body["image_url"]
    assert FakeImageUtil.uploads == 1
    assert await count_rows(session_factory, Image) == 1


async def test_owner_updates_image(client, user_a):
    _, conversation_a, headers_a = user_a
    await create_report(client, conversation_a, headers_a)

    response = await client.post(
        "/update-image", params=update_params(conversation_a.id), headers=headers_a
    )

    assert response.status_code == 200
    assert response.json() == {"message": "success to save"}
    detail = await client.get(f"/report/detail/{conversation_a.id}", headers=headers_a)
    assert detail.json()["drawing_diary"]["image_url"] == "http://test/dalle.png"


async def test_owner_generates_image(client, user_a, monkeypatch):
    _, _, headers_a = user_a
    # 비공개 image.yaml 없이도 돌도록 프롬프트 로딩만 바꾼다.
    monkeypatch.setattr(
        PromptGenerator,
        "generate_image_prompt",
        staticmethod(lambda keywords: keywords),
    )

    response = await client.post("/generate-image", json=["산책"], headers=headers_a)

    assert response.status_code == 200
    assert response.json() == {"image_url": "http://test/dalle.png"}
    assert FakeOpenAIClient.image_calls == 1


# ---------- 타 사용자 B: 남의 것은 없는 것과 같은 404 ----------


async def test_other_user_cannot_upload(client, user_a, user_b, session_factory):
    _, conversation_a, _ = user_a
    _, _, headers_b = user_b

    response = await client.post(
        "/upload",
        params=upload_params(conversation_a.id),
        files=PNG,
        headers=headers_b,
    )

    assert response.status_code == 404
    assert FakeImageUtil.uploads == 0
    assert await count_rows(session_factory, Image) == 0


async def test_other_user_cannot_update_image(client, user_a, user_b, session_factory):
    _, conversation_a, headers_a = user_a
    _, _, headers_b = user_b
    await create_report(client, conversation_a, headers_a)

    response = await client.post(
        "/update-image", params=update_params(conversation_a.id), headers=headers_b
    )

    assert response.status_code == 404
    assert await count_rows(session_factory, DrawingDiary) == 0


@pytest.mark.parametrize("path", ["/upload", "/update-image"])
async def test_missing_conversation_gets_404(client, user_a, path):
    _, _, headers_a = user_a
    missing = uuid.uuid4()
    kwargs = (
        {"params": upload_params(missing), "files": PNG}
        if path == "/upload"
        else {"params": update_params(missing)}
    )

    response = await client.post(path, headers=headers_a, **kwargs)

    assert response.status_code == 404
    assert FakeImageUtil.uploads == 0
