import json
import logging
import sys
from datetime import datetime, timezone

from app.core.request_context import request_id_var

# LogRecord가 기본으로 가진 속성. 이 밖의 속성은 logger.info(..., extra={...})로 넘긴 값이다.
_RECORD_ATTRS = set(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {
    "message",
    "asctime",
    "request_id",
}

# INFO로 두면 요청마다 줄이 쏟아지거나 외부 요청 URL이 남는 라이브러리 로거.
# uvicorn.access는 요청 로깅 미들웨어가 대신한다.
_QUIET_LOGGERS = ("sqlalchemy.engine", "uvicorn.access", "httpx")


_base_record_factory = logging.getLogRecordFactory()


def _record_factory(*args, **kwargs) -> logging.LogRecord:
    """모든 로그 레코드에 지금 요청의 ID를 붙인다.

    로거 Filter는 하위 로거에서 올라온 레코드에 적용되지 않고, 핸들러 Filter는 그 핸들러에서만
    동작한다. 레코드를 만드는 시점에 붙이면 어느 로거·핸들러(Sentry, pytest 캡처 포함)에서나 보인다.
    """
    record = _base_record_factory(*args, **kwargs)
    record.request_id = request_id_var.get()
    return record


class JsonFormatter(logging.Formatter):
    """로그 한 건을 JSON 한 줄로 만든다. 스택트레이스도 줄바꿈 없이 한 줄 안에 넣는다."""

    def format(self, record: logging.LogRecord) -> str:
        data = {
            "time": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(
                timespec="milliseconds"
            ),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", None),
        }
        for key, value in vars(record).items():
            if key not in _RECORD_ATTRS:
                data[key] = value
        if record.exc_info:
            data["exc_info"] = self.formatException(record.exc_info)
        # 한글을 \uXXXX로 바꾸지 않고, 직렬화할 수 없는 값(UUID 등)은 문자열로 남긴다.
        return json.dumps(data, ensure_ascii=False, default=str)


def setup_logging(level: int = logging.INFO) -> None:
    """앱 전체 로그를 stdout에 JSON 한 줄로 내보낸다. 앱을 만들 때 한 번 호출한다."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    # Supabase가 불러오는 realtime 패키지가 import 시점에 basicConfig로 붙인 핸들러를 지운다.
    logging.basicConfig(level=level, handlers=[handler], force=True)
    logging.setLogRecordFactory(_record_factory)

    for name in _QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)

    # uvicorn은 자체 핸들러로 텍스트 로그를 찍는다. 루트로 넘겨 같은 JSON 형식으로 맞춘다.
    for name in ("uvicorn", "uvicorn.error"):
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers.clear()
        uvicorn_logger.propagate = True
