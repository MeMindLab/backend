from uuid import UUID
from enum import Enum
from pydantic import BaseModel, ConfigDict, Field
from datetime import datetime
from typing import Optional
from app.models.user import UserRole


class UserBase(BaseModel):
    email: str


class UserCreate(UserBase):
    password: str = Field(..., min_length=8)
    nickname: str | None = None
    referral_code: Optional[str] = None


class UserLogin(UserBase):
    password: str


class UserSignInResponse(UserBase):
    id: UUID
    nickname: Optional[str]
    is_active: bool
    is_verified: bool
    role: UserRole
    created_at: datetime
    updated_at: datetime


class UserUpdate(UserBase):
    nickname: str
    is_verified: Optional[bool] = Field(
        False, description="Optional verification status"
    )
    mobile: Optional[str] = Field(None, description="Optional mobile number")

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "email": "test@test.com",
                    "nickname": "tester",
                    "is_verified": False,
                    "mobile": "01010048282",
                }
            ]
        }
    }


class UserMeResponse(UserSignInResponse):
    mobile: Optional[str] = None
    referral_code: str

    model_config = ConfigDict(from_attributes=True)


class UserWithdrawal(BaseModel):
    password: str = Field(..., min_length=8)
    delete_reasons: list[str]


class UserValidation(BaseModel):
    result: bool


class UserSchema(UserMeResponse):
    lemons: Optional[int]

    model_config = ConfigDict(from_attributes=True)


class Token(BaseModel):
    access_token: str
    token_type: str
    refresh_token: Optional[str]
    expires_in: int


class Channel(str, Enum):
    SMS = "sms"
    CALL = "call"
    EMAIL = "email"
    WHATSAPP = "whatsapp"
    SNA = "sna"


class VerificationResult(BaseModel):
    to: Optional[str]
    channel: Channel
    status: Optional[str]
    valid: Optional[bool]


class VerificationCheckResponse(BaseModel):
    success: bool
    data: VerificationResult
