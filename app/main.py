from contextlib import asynccontextmanager

# fastapi
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from app.core.modules import init_routers, make_middleware
from app.core.config import get_config
from app.core.database import SqlaEngine
from app.core.logging import setup_logging

# import
from sentry_sdk import capture_exception

from app.exceptions.exception import ServiceException


def create_app() -> FastAPI:
    setup_logging()
    config = get_config()
    db = SqlaEngine(config)

    @asynccontextmanager
    async def lifespan(app_: FastAPI):
        # yield 앞은 앱 시작 때, 뒤는 앱 종료 때 한 번씩 실행된다.
        app_.state.session_factory = db.session_factory
        yield
        await db.engine.dispose()

    app_ = FastAPI(
        title="MEMIND backend",
        description="FastAPI",
        version="1.0.0",
        lifespan=lifespan,
        middleware=make_middleware(config),
    )
    init_routers(app_=app_, db_engine=db.engine)
    return app_


app = create_app()


@app.exception_handler(ServiceException)
async def global_exception_handler(request: Request, exc: ServiceException):
    if exc.status_code == 500:
        capture_exception(exc)

    return JSONResponse(
        status_code=exc.status_code,
        content={"message": exc.message},
    )
