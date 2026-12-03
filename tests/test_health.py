from app.core.dependencies import get_db
from app.main import app as fastapi_app

HEALTHY = {"status": "healthy", "checks": {"database": "ok"}}
UNHEALTHY = {"status": "unhealthy", "checks": {"database": "error"}}


class DownSession:
    """DB에 연결할 수 없는 세션 대역. 오류 메시지에 외부에 보이면 안 되는 값을 넣어 둔다."""

    async def execute(self, *args, **kwargs):
        raise OSError("connection refused: private-db-host:5432")


def db_is_down():
    async def down_db():
        yield DownSession()

    fastapi_app.dependency_overrides[get_db] = down_db


async def test_health_is_200_when_db_is_up(client):
    response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == HEALTHY


async def test_health_is_503_without_error_detail_when_db_is_down(client):
    db_is_down()

    response = await client.get("/health")

    assert response.status_code == 503
    assert response.json() == UNHEALTHY
    assert "private-db-host" not in response.text


async def test_live_does_not_depend_on_db(client):
    db_is_down()

    response = await client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "alive"}


async def test_ready_follows_db_state(client):
    up = await client.get("/health/ready")
    db_is_down()
    down = await client.get("/health/ready")

    assert (up.status_code, up.json()) == (200, HEALTHY)
    assert (down.status_code, down.json()) == (503, UNHEALTHY)
