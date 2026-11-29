from uuid import UUID

from fastapi import APIRouter, Path, Depends, HTTPException, status

from app.auth.authenticate import get_current_user, get_current_admin
from app.service import LemonService
from app.schemas.lemon import LemonResponse, LemonUpdate


lemon_user_module = APIRouter()


@lemon_user_module.get("/{user_id}/lemons", response_model=LemonResponse)
async def read_lemons_by_user(
    user_id: UUID = Path(..., title="User ID", description="The ID of the user"),
    current_user: str = Depends(get_current_user),
    lemon_service: LemonService = Depends(),
):
    # 본인 레몬만 조회 가능
    if str(user_id) != str(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="본인의 레몬만 조회할 수 있습니다",
        )

    lemons = await lemon_service.get_lemon_by_user_id(user_id)
    return lemons


# 레몬 개수를 직접 지정하므로 관리자만 사용 가능
@lemon_user_module.patch("/{user_id}/lemon")
async def update_lemon_by_user(
    lemon_data: LemonUpdate,
    user_id: UUID = Path(..., title="User ID", description="The ID of the user"),
    admin: str = Depends(get_current_admin),
    lemon_service: LemonService = Depends(),
):
    updated_lemon = await lemon_service.update_lemon_by_user_id(lemon_data, user_id)
    return updated_lemon
