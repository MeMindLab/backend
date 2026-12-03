import os
import sys
import uuid
from types import ModuleType, SimpleNamespace
from typing import ClassVar

import pytest_asyncio
from httpx import AsyncClient
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401 — 모든 모델을 Base.metadata에 등록
from app.auth.jwt_hanlder import create_access_token
from app.core.database import Base
from app.core.dependencies import get_db

# app/prompt/examples.py가 없는 환경(추적 해제 후 CI)에서도 앱을 import할 수 있게 대역을 둔다.
prompt_examples = ModuleType("app.prompt.examples")
prompt_examples.example = []
sys.modules.setdefault("app.prompt.examples", prompt_examples)

from app.main import app as fastapi_app  # noqa: E402
from app.models import Conversation, Image, Lemon, Message, User  # noqa: E402
from app.service.llm import OpenAIClient  # noqa: E402
from app.service.report import (  # noqa: E402
    EmotionExtractor,
    KeywordExtractor,
    SummaryExtractor,
)
from app.utils.image import ImageUtil  # noqa: E402

TEST_DB_URI = os.environ.get(
    "TEST_DB_URI", "postgresql+asyncpg://dev:dev1234@localhost:5432/memind_test"
)
# 아래 fixture가 drop_all을 실행한다. 개발·운영 DB를 가리키면 즉시 중단한다.
assert TEST_DB_URI.rsplit("/", 1)[-1].endswith("_test"), "TEST_DB_URI는 *_test DB만 허용한다"


class FakeExtractor:
    """LLM 대신 고정값을 돌려주고 호출 횟수를 센다."""

    calls = 0

    async def get_keywords(self, chat_history):
        FakeExtractor.calls += 1
        return {"keywords": ["산책", "카페"]}

    async def get_summary(self, chat_history):
        FakeExtractor.calls += 1
        return {"summary": "private-fixture-summary"}

    async def get_emotions(self, chat_history):
        FakeExtractor.calls += 1
        names = ["happy", "joyful", "comfortable", "annoyed", "lethargic", "sadness"]
        return {"emotions": {name: 1 for name in names}, "sentiment": 3}


class FakeImageUtil:
    """Supabase Storage 대신 고정 URL을 돌려준다.

    실제 ImageUtil은 생성자에서 Supabase 클라이언트를 만들며 API 키 형식을 검증하므로,
    더미 .env로는 ReportService 의존성 조립 단계에서 실패한다.
    """

    calls = 0
    uploads = 0  # Storage 업로드 호출 횟수

    async def get_image_url_by_path(self, file_path: str):
        FakeImageUtil.calls += 1
        return f"http://test/storage/{file_path}"

    async def upload_image_storage(
        self, file, filename: str, path: str, save_name: str
    ):
        FakeImageUtil.uploads += 1
        extension = filename.split(".")[-1]
        return Image(path=f"{path}/{save_name}.{extension}", extension=extension)


class FakeChatModel(FakeListChatModel):
    """채팅 LLM 대신 고정 답변을 돌려주고 호출 횟수를 센다."""

    calls: ClassVar[int] = 0

    def _call(self, *args, **kwargs):
        FakeChatModel.calls += 1
        return super()._call(*args, **kwargs)

    def get_num_tokens_from_messages(self, messages):
        # 대화 메모리가 토큰 수를 셀 때 외부 토크나이저를 받지 않도록 고정값을 준다.
        return 0


class FakeOpenAIClient:
    """OpenAIClient 대역. 채팅 모델과 이미지 생성 클라이언트를 가짜로 제공한다."""

    image_calls = 0

    def __init__(self):
        self.chat_instance = FakeChatModel(responses=["fake-ai-answer"])

    def create_openai_instance(self):
        async def generate(**kwargs):
            FakeOpenAIClient.image_calls += 1
            return SimpleNamespace(data=[SimpleNamespace(url="http://test/dalle.png")])

        return SimpleNamespace(images=SimpleNamespace(generate=generate))


@pytest_asyncio.fixture
async def session_factory():
    engine = create_async_engine(TEST_DB_URI)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest_asyncio.fixture
async def client(session_factory):
    async def override_get_db():
        # 요청마다 새 세션을 연다 (동시성 테스트에서 요청끼리 세션을 공유하지 않도록)
        async with session_factory() as session:
            yield session

    FakeExtractor.calls = 0
    FakeImageUtil.calls = 0
    FakeImageUtil.uploads = 0
    FakeChatModel.calls = 0
    FakeOpenAIClient.image_calls = 0
    fake = FakeExtractor()
    fake_image_util = FakeImageUtil()

    # 앱의 의존성을 테스트용으로 바꾼다. {원래 의존성: 대신 호출할 함수}
    fastapi_app.dependency_overrides[get_db] = override_get_db
    for extractor in (KeywordExtractor, SummaryExtractor, EmotionExtractor):
        fastapi_app.dependency_overrides[extractor] = lambda: fake
    fastapi_app.dependency_overrides[ImageUtil] = lambda: fake_image_util
    fastapi_app.dependency_overrides[OpenAIClient] = FakeOpenAIClient

    async with AsyncClient(app=fastapi_app, base_url="http://test") as ac:
        yield ac

    # 다른 테스트에 영향이 없도록 override를 모두 지운다.
    fastapi_app.dependency_overrides.clear()


async def make_user(session_factory, lemons=1):
    """사용자 1명과 그 사용자의 레몬·대화·메시지 1개, 인증 헤더를 만든다."""
    async with session_factory() as session:
        user = User(email=f"{uuid.uuid4()}@test.com", password="x")
        session.add(user)
        await session.flush()
        session.add(Lemon(user_id=user.id, lemon_count=lemons))
        conversation = Conversation(user_id=user.id)
        session.add(conversation)
        await session.flush()
        session.add(
            Message(
                conversation_id=conversation.id,
                is_from_user=True,
                message="private-fixture-message",
                index=0,
            )
        )
        await session.commit()

        # get_current_user가 payload["id"]를 읽는다. JWT payload는 JSON이라 UUID는 문자열로 넣는다.
        token = create_access_token({"id": str(user.id)})
        return user, conversation, {"Authorization": f"Bearer {token}"}


@pytest_asyncio.fixture
async def user_a(session_factory):
    return await make_user(session_factory)


@pytest_asyncio.fixture
async def user_b(session_factory):
    return await make_user(session_factory)


async def create_report(client, conversation, headers) -> str:
    """대화 소유자의 토큰으로 리포트를 만들고 report_id를 돌려준다 (가짜 추출기 사용)."""
    response = await client.post(
        "/report/create-daily",
        json={"conversation_id": str(conversation.id)},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()["report_id"]
