from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field


class LemonBase(BaseModel):
    lemon_count: int = Field(ge=0)

    model_config = ConfigDict(from_attributes=True)


class LemonCreate(LemonBase):
    pass


class LemonUpdate(LemonBase):
    pass


class LemonRead(LemonBase):
    id: int


class LemonResponse(LemonBase):
    user_id: UUID
