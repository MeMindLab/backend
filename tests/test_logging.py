import json
import logging
import re
import sys
import uuid

import pytest
import sentry_sdk
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from sentry_sdk.integrations.dedupe import DedupeIntegration
from sentry_sdk.integrations.logging import LoggingIntegration
from sentry_sdk.transport import Transport

from app.core.dependencies import get_db
from app.main import app as fastapi_app
from tests.test_health import db_is_down

# 일기 원문 대신 쓰는 합성 표식. 로그 어디에도 나오면 안 된다.
DIARY_MARKER = "SYNTH-DIARY-오늘 너무 힘들었다"
GENERATED_ID = re.compile(r"[0-9a-f]{32}")


def request_logs(caplog):
    """요청 로깅 미들웨어가 남긴 요청 로그만 고른다."""
    return [record for record in caplog.records if record.name == "app.request"]


def all_logged_text(caplog) -> str:
    """메시지와 extra 필드까지 포함해 캡처된 로그 전체를 문자열로 만든다."""
    return "\n".join(
        record.getMessage() + str(vars(record)) for record in caplog.records
    )


@pytest.fixture
def no_sentry_send(monkeypatch):
    """로컬 .env에 실제 DSN이 있어도 테스트 예외가 Sentry로 전송되지 않게 한다."""
    monkeypatch.setattr(sentry_sdk.get_client(), "transport", None, raising=False)


class CapturingTransport(Transport):
    """Sentry로 보내는 대신 이벤트를 목록에 모은다."""

    def __init__(self):
        super().__init__()
        self.events = []

    def capture_envelope(self, envelope):
        event = envelope.get_event()
        if event is not None:
            self.events.append(event)


@pytest.fixture
def sentry_events():
    """앱 설정과 같은 LoggingIntegration을 켠 테스트용 Sentry 클라이언트. 끝나면 원래 클라이언트로 돌린다."""
    previous = sentry_sdk.get_client()
    transport = CapturingTransport()
    sentry_sdk.init(
        dsn="https://public@sentry.invalid/1",
        transport=transport,
        integrations=[LoggingIntegration(), DedupeIntegration()],
        # 다른 테스트에 영향을 주는 자동 패치(Starlette·FastAPI 연동 등)는 켜지 않는다.
        default_integrations=False,
        auto_enabling_integrations=False,
    )
    yield transport.events
    sentry_sdk.get_global_scope().set_client(previous)


def client_with_failing_db(error: Exception) -> AsyncClient:
    """get_db가 error를 던지게 하고, 앱 예외를 테스트로 다시 던지지 않는 클라이언트를 만든다."""

    async def failing_db():
        raise error
        yield

    fastapi_app.dependency_overrides[get_db] = failing_db
    transport = ASGITransport(app=fastapi_app, raise_app_exceptions=False)
    return AsyncClient(transport=transport, base_url="http://test")


# --- 일기 원문 ---


async def test_chat_does_not_log_diary_text(client, user_a, caplog):
    _, conversation, headers = user_a
    caplog.set_level(logging.INFO)

    response = await client.post(
        "/chat/answer",
        json={"conversation_id": str(conversation.id), "message": DIARY_MARKER},
        headers=headers,
    )

    assert response.status_code == 200
    assert DIARY_MARKER not in all_logged_text(caplog)


# --- 요청 ID ---


async def test_response_has_request_id(client):
    response = await client.get("/health/live")

    assert GENERATED_ID.fullmatch(response.headers.get("X-Request-ID", ""))


async def test_valid_incoming_request_id_is_kept(client):
    response = await client.get(
        "/health/live", headers={"X-Request-ID": "app-1234_ab.c"}
    )

    assert response.headers.get("X-Request-ID") == "app-1234_ab.c"


@pytest.mark.parametrize("bad_id", ["x" * 65, "has space", "한글아이디"])
async def test_invalid_request_id_is_replaced(client, bad_id):
    response = await client.get(
        "/health/live", headers={"X-Request-ID": bad_id.encode()}
    )

    assert GENERATED_ID.fullmatch(response.headers.get("X-Request-ID", ""))


# --- 요청 로그 ---


async def test_one_access_log_per_request(client, user_a, caplog):
    user, _, headers = user_a
    caplog.set_level(logging.INFO)
    path = f"/report/detail/{uuid.uuid4()}"

    response = await client.get(path, headers=headers)

    [record] = request_logs(caplog)
    assert record.levelno == logging.INFO
    assert record.method == "GET"
    assert record.path == path
    assert record.status == response.status_code == 404
    assert record.duration_ms >= 0
    assert record.request_id == response.headers["X-Request-ID"]
    assert record.user_id == str(user.id)


async def test_access_log_has_route_template(client, user_a, caplog):
    _, _, headers = user_a
    caplog.set_level(logging.INFO)
    conversation_id = str(uuid.uuid4())

    await client.get(f"/report/detail/{conversation_id}", headers=headers)

    # 엔드포인트별로 응답시간을 묶으려면 ID가 들어간 실제 경로가 아니라 라우트 템플릿이 필요하다.
    [record] = request_logs(caplog)
    assert record.route == "/report/detail/{conversation_id}"
    assert conversation_id not in record.route


async def test_access_log_has_no_query_string(client, user_a, caplog):
    _, _, headers = user_a
    caplog.set_level(logging.INFO)

    await client.get(
        "/report/monthly-reports?year=2026&month=12&memo=SYNTH-QUERY",
        headers=headers,
    )

    [record] = request_logs(caplog)
    assert record.path == "/report/monthly-reports"
    assert "SYNTH-QUERY" not in all_logged_text(caplog)


async def test_health_is_not_access_logged(client, caplog):
    caplog.set_level(logging.INFO)

    for path in ("/health", "/health/live", "/health/ready"):
        await client.get(path)

    assert request_logs(caplog) == []


async def test_service_logs_carry_request_id(client, caplog):
    caplog.set_level(logging.INFO)
    db_is_down()

    response = await client.get("/health")

    [warning] = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert warning.request_id == response.headers["X-Request-ID"]


async def test_unhandled_error_is_logged_with_traceback(
    client, user_a, caplog, no_sentry_send
):
    _, _, headers = user_a
    caplog.set_level(logging.INFO)

    async with client_with_failing_db(RuntimeError("SYNTH-boom")) as raw_client:
        response = await raw_client.get(
            f"/report/detail/{uuid.uuid4()}", headers=headers
        )

    assert response.status_code == 500
    [record] = request_logs(caplog)
    assert record.levelno == logging.ERROR
    assert record.status == 500
    assert record.exc_info[0] is RuntimeError
    assert GENERATED_ID.fullmatch(record.request_id)


async def test_5xx_response_is_logged_as_error(client, user_a, caplog, no_sentry_send):
    _, _, headers = user_a
    caplog.set_level(logging.INFO)

    # 예외가 아니라 5xx 응답으로 끝나는 경우 (서비스가 HTTPException(5xx)를 던짐)
    error = HTTPException(status_code=503, detail="SYNTH-unavailable")
    async with client_with_failing_db(error) as raw_client:
        response = await raw_client.get(
            f"/report/detail/{uuid.uuid4()}", headers=headers
        )

    assert response.status_code == 503
    [record] = request_logs(caplog)
    assert record.levelno == logging.ERROR
    assert record.status == 503
    assert not record.exc_info  # 예외가 없으니 스택트레이스도 없다


async def test_unhandled_error_is_sent_to_sentry_once(client, user_a, sentry_events):
    _, _, headers = user_a

    # 요청 로그(LoggingIntegration)와 SentryAsgiMiddleware가 같은 예외를 각각 보내지 않아야 한다.
    async with client_with_failing_db(RuntimeError("SYNTH-boom")) as raw_client:
        await raw_client.get(f"/report/detail/{uuid.uuid4()}", headers=headers)

    errors = [
        event
        for event in sentry_events
        if event.get("exception", {}).get("values", [{}])[-1].get("type")
        == "RuntimeError"
    ]
    assert len(errors) == 1


# --- 로그 형식 ---


def test_json_formatter_writes_one_json_line():
    from app.core.logging import JsonFormatter

    record = logging.LogRecord(
        "app.request", logging.INFO, __file__, 1, "request completed", None, None
    )
    record.request_id = "abc"
    record.status = 200
    try:
        raise RuntimeError("SYNTH-boom")
    except RuntimeError:
        record.exc_info = sys.exc_info()

    line = JsonFormatter().format(record)

    assert "\n" not in line
    data = json.loads(line)
    assert data["level"] == "INFO"
    assert data["logger"] == "app.request"
    assert data["message"] == "request completed"
    assert data["request_id"] == "abc"
    assert data["status"] == 200
    assert "time" in data
    assert "RuntimeError: SYNTH-boom" in data["exc_info"]


def test_setup_logging_replaces_library_config():
    from app.core.logging import JsonFormatter

    root = logging.getLogger()

    assert any(isinstance(h.formatter, JsonFormatter) for h in root.handlers)
    # Supabase가 불러오는 realtime 패키지가 basicConfig로 붙인 형식이 남아 있으면 안 된다.
    realtime_format = "%(asctime)s:%(levelname)s - %(message)s"
    assert not any(
        h.formatter is not None and h.formatter._fmt == realtime_format
        for h in root.handlers
    )
    for name in ("sqlalchemy.engine", "uvicorn.access", "httpx"):
        assert logging.getLogger(name).level >= logging.WARNING
