from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest_asyncio
from fastapi import Depends
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from app.core import database
from app.core.dependencies import get_db
from app.main import create_app
from tests.conftest import TEST_DB_URI

REQUESTS = 3


@pytest_asyncio.fixture
async def lifecycle(monkeypatch):
    """엔진 생성·dispose와 세션 close를 세면서, 진짜 get_db를 쓰는 앱을 새로 만든다."""
    seen = SimpleNamespace(engines=[], disposed=[], sessions=[], closed=[])
    original_dispose = AsyncEngine.dispose
    original_close = AsyncSession.close

    def counting_create_engine(*args, **kwargs):
        # 설정의 DB 주소 대신 테스트 DB에 연결한다.
        engine = create_async_engine(TEST_DB_URI)
        seen.engines.append(engine)
        return engine

    async def counting_dispose(self, *args, **kwargs):
        seen.disposed.append(self)
        await original_dispose(self, *args, **kwargs)

    async def counting_close(self):
        seen.closed.append(self)
        await original_close(self)

    monkeypatch.setattr(database, "create_async_engine", counting_create_engine)
    monkeypatch.setattr(AsyncEngine, "dispose", counting_dispose)
    monkeypatch.setattr(AsyncSession, "close", counting_close)

    app = create_app()

    @app.get("/_probe")
    async def probe(session: AsyncSession = Depends(get_db)):
        seen.sessions.append(session)
        await session.execute(text("select 1"))
        return {"ok": True}

    seen.app = app
    yield seen

    for engine in seen.engines:
        await original_dispose(engine)


@asynccontextmanager
async def running(app):
    """httpx는 lifespan을 실행하지 않으므로 앱의 시작·종료 구간을 직접 연다."""
    async with app.router.lifespan_context(app):
        async with AsyncClient(app=app, base_url="http://test") as client:
            yield client


async def test_engine_is_created_once_per_app(lifecycle):
    async with running(lifecycle.app) as client:
        for _ in range(REQUESTS):
            response = await client.get("/_probe")
            assert response.status_code == 200

    assert len(lifecycle.engines) == 1


async def test_each_request_gets_its_own_session_on_shared_engine(lifecycle):
    async with running(lifecycle.app) as client:
        for _ in range(REQUESTS):
            await client.get("/_probe")

    assert len({id(session) for session in lifecycle.sessions}) == REQUESTS
    assert len(lifecycle.closed) == REQUESTS
    assert {id(session.bind) for session in lifecycle.sessions} == {
        id(lifecycle.engines[0])
    }


async def test_engine_is_disposed_on_shutdown(lifecycle):
    async with running(lifecycle.app) as client:
        await client.get("/_probe")
        assert lifecycle.disposed == []

    assert lifecycle.disposed == [lifecycle.engines[0]]
