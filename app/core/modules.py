import sentry_sdk

# fastapi
from fastapi import FastAPI
from fastapi.middleware import Middleware
from fastapi.middleware.cors import CORSMiddleware
from typing import List

# sqlalchemy
from sqladmin import Admin
from sqlalchemy.ext.asyncio import AsyncEngine

# import
from app.models.admin import UserAdmin
from app.api.routers.api import router
from app.middleware.request_logging import RequestLoggingMiddleware
from sentry_sdk.integrations.asgi import SentryAsgiMiddleware
from sentry_sdk.integrations.logging import LoggingIntegration


def init_routers(app_: FastAPI, db_engine: AsyncEngine) -> None:
    app_.include_router(router)
    # admin dashboard — API와 같은 엔진을 쓴다
    admin = Admin(app_, db_engine)
    admin.add_view(UserAdmin)


origins = [
    "*",
]


def make_middleware(config) -> List[Middleware]:
    sentry_sdk.init(
        dsn=config.SENTRY_DSN,
        enable_tracing=True,
        traces_sample_rate=0.6,
        integrations=[
            LoggingIntegration(),
        ],
    )

    middleware = [
        Middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        ),
        Middleware(SentryAsgiMiddleware),
        # 목록의 뒤쪽일수록 안쪽에서 실행된다. Sentry 안쪽에 두어 요청 ID 태그가 그 요청의 이벤트에 붙는다.
        Middleware(RequestLoggingMiddleware),
    ]
    return middleware
