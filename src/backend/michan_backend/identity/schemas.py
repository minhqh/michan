"""Strict authentication inputs and safe public account/session response models."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    WithJsonSchema,
    field_serializer,
    field_validator,
)

from michan_backend.common.clock import utc_rfc3339

from .security import display_username, validate_password

SerializedUTCTimestamp = Annotated[
    str,
    WithJsonSchema({"type": "string", "format": "date-time", "pattern": "Z$"}),
]


class LoginRequest(BaseModel):
    """Strict username/password input shared by login and account creation."""
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    username: str = Field(min_length=1, json_schema_extra={"x-post-trim-max-length": 64})
    password: SecretStr = Field(min_length=8, max_length=128)

    @field_validator("username")
    @classmethod
    def username_policy(cls, value: str) -> str:
        """Apply the shared username display and normalization policy."""
        return display_username(value)

    @field_validator("password", mode="before")
    @classmethod
    def password_policy(cls, value: object) -> str:
        """Validate raw password input before Pydantic wraps it as a secret."""
        return validate_password(value)


class UserResponse(BaseModel):
    """Public account identity without authentication credentials."""
    model_config = ConfigDict(extra="forbid")

    user_id: UUID
    username: str
    role: Literal["HOME_USER", "ADMIN"]
    created_at: datetime = Field(json_schema_extra={"pattern": "Z$"})

    @field_serializer("created_at")
    def serialize_created_at(self, value: datetime) -> SerializedUTCTimestamp:
        """Emit the account creation timestamp in UTC with a Z suffix."""
        return utc_rfc3339(value)


class LoginResponse(BaseModel):
    """New bearer session and user identity returned only by successful login."""
    model_config = ConfigDict(extra="forbid", json_schema_serialization_defaults_required=True)

    access_token: Annotated[
        SecretStr,
        WithJsonSchema({"type": "string", "minLength": 40}, mode="serialization")
    ]
    token_type: Literal["bearer"] = "bearer"
    expires_at: datetime = Field(json_schema_extra={"pattern": "Z$"})
    user: UserResponse

    @field_serializer("expires_at")
    def serialize_expires_at(self, value: datetime) -> SerializedUTCTimestamp:
        """Emit the fixed session expiration timestamp in UTC."""
        return utc_rfc3339(value)

    @field_serializer("access_token", when_used="json")
    def serialize_token(self, value: SecretStr) -> str:
        # The sole API serialization allowed to expose a newly issued raw token.
        """Reveal the newly issued token only during the login JSON serialization."""
        return value.get_secret_value()


class CreateUserRequest(LoginRequest):
    """Admin-supplied account credentials and initial role."""
    role: Literal["HOME_USER", "ADMIN"]


class RoleChangeRequest(BaseModel):
    """Strict request for a supported account role transition."""
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    role: Literal["HOME_USER", "ADMIN"]


class UserList(BaseModel):
    """Account page with total count and requested pagination bounds."""
    model_config = ConfigDict(extra="forbid")

    items: list[UserResponse]
    limit: int = Field(ge=1, le=100)
    offset: int = Field(ge=0)
    total: int = Field(ge=0)
