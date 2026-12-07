from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import (
    HTTPAuthorizationCredentials,
    HTTPBearer,
)
from jose import JWTError

from app.auth.jwt_hanlder import decode_token
from app.models.user import UserRole
from app.repository.user import UserRepository

http_bearer = HTTPBearer(auto_error=False)


def authenticate_bearer(
    auth_header: HTTPAuthorizationCredentials | None = Depends(http_bearer),
) -> str | None:
    if auth_header is None:
        raise HTTPException(status_code=401, detail="Not Authorized")
    return auth_header.credentials


# get current users
def get_current_user(
    request: Request, token: Annotated[str, Depends(authenticate_bearer)]
) -> int:
    if token is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="인증되지 않았습니다"
        )
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid authentication credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = decode_token(token)
        user_id = payload.get("id")

        if user_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No access token supplied",
            )

        # 요청 로그에 남길 사용자. 이 함수는 스레드풀에서 실행되어 contextvars 값이
        # 미들웨어로 돌아가지 않으므로, 미들웨어와 공유되는 request.state에 넣는다.
        request.state.user_id = str(user_id)
        return user_id

    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid token"
        )
    except Exception as e:
        raise credentials_exception


# 관리자 권한 확인
async def get_current_admin(
    user_id: Annotated[str, Depends(get_current_user)],
    user_repository: UserRepository = Depends(UserRepository),
) -> str:
    user = await user_repository.find_user_by_id(user_id)

    if user is None or user.role != UserRole.admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="관리자 권한이 필요합니다"
        )

    return user_id
