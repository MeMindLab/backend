import bcrypt


class HashPassword:
    # bcrypt는 앞 72바이트만 사용한다. 버전에 따라 초과 입력을 거부하므로 직접 자른다.
    _MAX_BYTES = 72

    @staticmethod
    def _to_bytes(password: str) -> bytes:
        return password.encode("utf-8")[: HashPassword._MAX_BYTES]

    @staticmethod
    def create_hash(password: str) -> str:
        hashed = bcrypt.hashpw(
            HashPassword._to_bytes(password), bcrypt.gensalt(rounds=12)
        )
        return hashed.decode("utf-8")

    @staticmethod
    def verify_hash(plain_password: str, hashed_password: str) -> bool:
        return bcrypt.checkpw(
            HashPassword._to_bytes(plain_password), hashed_password.encode("utf-8")
        )
