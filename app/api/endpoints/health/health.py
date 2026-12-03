import logging

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_db

logger = logging.getLogger(__name__)

health_module = APIRouter()


@health_module.get("/health")
async def health_check(session: AsyncSession = Depends(get_db)):
    # Docker·Fly 헬스체크가 호출한다. 인증 없이 열린 경로라 오류 원문은 응답에 넣지 않는다.
    try:
        await session.execute(text("SELECT 1"))
    except Exception:
        # 10초마다 호출되므로 ERROR로 남기면 장애 동안 Sentry 이벤트가 쏟아진다.
        logger.warning("health check: database is unreachable", exc_info=True)
        return JSONResponse(
            status_code=503,
            content={"status": "unhealthy", "checks": {"database": "error"}},
        )
    return {"status": "healthy", "checks": {"database": "ok"}}


@health_module.get("/health/live")
async def liveness_check():
    # 프로세스가 응답하는지만 본다. DB 장애 때문에 서버가 재시작되지 않도록 DB는 확인하지 않는다.
    return {"status": "alive"}


@health_module.get("/health/ready")
async def readiness_check(session: AsyncSession = Depends(get_db)):
    return await health_check(session)
