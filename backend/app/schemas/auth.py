"""Authentication request and response Pydantic schemas."""

import re
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 128
_UPPERCASE_RE = re.compile(r"[A-Z]")
_LOWERCASE_RE = re.compile(r"[a-z]")
_DIGIT_RE = re.compile(r"\d")


def normalize_email(email: str) -> str:
    """Normalize email address consistently for lookup and storage."""
    return email.strip().lower()


class SignupRequest(BaseModel):
    """User registration payload."""

    email: EmailStr
    password: str = Field(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)

    @field_validator("email", mode="before")
    @classmethod
    def clean_email(cls, value: object) -> object:
        if isinstance(value, str):
            return normalize_email(value)
        return value

    @field_validator("password")
    @classmethod
    def validate_password_strength(cls, value: str) -> str:
        if not _UPPERCASE_RE.search(value):
            raise ValueError("Password must include at least one uppercase letter.")
        if not _LOWERCASE_RE.search(value):
            raise ValueError("Password must include at least one lowercase letter.")
        if not _DIGIT_RE.search(value):
            raise ValueError("Password must include at least one number.")
        return value


class LoginRequest(BaseModel):
    """User login payload."""

    email: EmailStr
    password: str = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH)

    @field_validator("email", mode="before")
    @classmethod
    def clean_email(cls, value: object) -> object:
        if isinstance(value, str):
            return normalize_email(value)
        return value


class UserResponse(BaseModel):
    """Public user representation (never exposes password hashes)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    created_at: datetime


class AuthSessionResponse(BaseModel):
    """Access token response paired with the authenticated user profile."""

    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: UserResponse


class LogoutResponse(BaseModel):
    """Logout confirmation response."""

    status: Literal["logged_out"] = "logged_out"
