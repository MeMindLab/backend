from sqlalchemy.orm import declarative_base
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import ConfigTemplate


class SqlaEngine:
    """엔진(커넥션 풀)과 세션 팩토리를 한 번만 만든다. 앱당 하나만 생성한다."""

    def __init__(self, config: ConfigTemplate):
        self._engine = create_async_engine(
            config.db_uri,
            echo=True,
        )
        self.session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
            bind=self._engine,
        )

    @property
    def engine(self):
        return self._engine


Base = declarative_base()
