import logging
import re
import time
import uuid

import sentry_sdk
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from app.core.request_context import request_id_var

logger = logging.getLogger("app.request")

REQUEST_ID_HEADER = "X-Request-ID"
# 클라이언트가 보낸 ID는 이 형식일 때만 그대로 쓴다 (로그 주입·과도한 길이 방지).
_VALID_REQUEST_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")
# 요청 로그를 남기지 않는 경로. 헬스체크는 10초마다 호출되어 로그가 쌓이기만 한다.
_NOT_LOGGED = {"/docs", "/redoc", "/openapi.json"}


def _is_logged(path: str) -> bool:
    return not (path == "/health" or path.startswith("/health/") or path in _NOT_LOGGED)


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """요청마다 ID를 정하고, 끝날 때 요청 로그를 한 줄 남긴다."""

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        incoming = request.headers.get(REQUEST_ID_HEADER, "")
        request_id = (
            incoming if _VALID_REQUEST_ID.fullmatch(incoming) else uuid.uuid4().hex
        )
        token = request_id_var.set(request_id)
        # Sentry 이벤트에서도 같은 ID로 로그를 찾을 수 있게 한다.
        sentry_sdk.set_tag("request_id", request_id)
        started = time.perf_counter()
        try:
            try:
                response = await call_next(request)
            except Exception:
                # 처리되지 않은 예외. 남긴 뒤 다시 던져 Sentry와 500 응답 처리에 맡긴다.
                self._log(request, 500, started, logging.ERROR, exc_info=True)
                raise
            response.headers[REQUEST_ID_HEADER] = request_id
            # 5xx는 예외 없이 응답으로 끝나도 서버 오류다. 에러율 집계·알림 대상이 되도록 ERROR로 남긴다.
            level = logging.ERROR if response.status_code >= 500 else logging.INFO
            self._log(request, response.status_code, started, level)
            return response
        finally:
            request_id_var.reset(token)

    @staticmethod
    def _log(
        request: Request,
        status: int,
        started: float,
        level: int,
        exc_info: bool = False,
    ) -> None:
        path = request.url.path  # 쿼리 문자열은 남기지 않는다.
        if not _is_logged(path):
            return
        logger.log(
            level,
            "%s %s %s",
            request.method,
            path,
            status,
            exc_info=exc_info,
            extra={
                "method": request.method,
                "path": path,
                # 엔드포인트별 집계용 라우트 템플릿 (예: /report/detail/{conversation_id}).
                # 라우팅이 끝난 뒤라 scope에 있다. 없는 경로면 None.
                "route": getattr(request.scope.get("route"), "path", None),
                "status": status,
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                # get_current_user가 인증에 성공했을 때만 채워진다.
                "user_id": getattr(request.state, "user_id", None),
            },
        )
