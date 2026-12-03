import uuid

from app.auth.hashpassword import HashPassword
from app.models import User

# passlib 1.7.4의 CryptContext(schemes=["bcrypt"])로 만든 합성 비밀번호의 해시.
# 해싱 구현을 바꿔도 기존에 저장된 해시가 검증되는지 확인하는 기준값이다.
LEGACY_PASSWORD = "synthetic-password-1"
LEGACY_HASH = "$2b$12$F/02Fx8Oiq7tMcGwUHWodu9YjOYRjJhIFm8Ewgz17H2Vp.YGcY5EO"


def test_legacy_hash_is_verified():
    assert HashPassword.verify_hash(LEGACY_PASSWORD, LEGACY_HASH) is True


def test_wrong_password_is_rejected():
    assert HashPassword.verify_hash("wrong-password", LEGACY_HASH) is False


def test_created_hash_round_trips_in_bcrypt_format():
    hashed = HashPassword.create_hash("new-password-1")

    assert hashed.startswith("$2b$12$")
    assert len(hashed) == 60
    assert HashPassword.verify_hash("new-password-1", hashed) is True


def test_same_password_gets_different_hashes():
    # salt가 매번 달라 같은 비밀번호도 해시가 다르다.
    assert HashPassword.create_hash("new-password-1") != HashPassword.create_hash(
        "new-password-1"
    )


def test_password_is_compared_by_first_72_bytes():
    # bcrypt는 앞 72바이트만 사용한다. 기존 동작을 고정해 둔다.
    base = "a" * 72
    hashed = HashPassword.create_hash(base + "tail-1")

    assert HashPassword.verify_hash(base + "tail-2", hashed) is True
    assert HashPassword.verify_hash("b" + base[1:], hashed) is False


async def make_login_user(session_factory, hashed_password):
    email = f"{uuid.uuid4()}@test.com"
    async with session_factory() as session:
        session.add(User(email=email, password=hashed_password))
        await session.commit()
    return email


async def test_login_succeeds_with_legacy_hash(client, session_factory):
    email = await make_login_user(session_factory, LEGACY_HASH)

    response = await client.post(
        "/auth/login", json={"email": email, "password": LEGACY_PASSWORD}
    )

    assert response.status_code == 200
    assert response.json()["token_type"] == "bearer"


async def test_login_fails_with_wrong_password(client, session_factory):
    email = await make_login_user(session_factory, LEGACY_HASH)

    response = await client.post(
        "/auth/login", json={"email": email, "password": "wrong-password"}
    )

    assert response.status_code == 401
