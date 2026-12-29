"""Shared API schema primitives."""

from pydantic import BaseModel, Field


class ErrorDetail(BaseModel):
    """Standardized error payload body."""

    code: str
    message: str
    details: dict[str, object] = Field(default_factory=dict)


class ErrorEnvelope(BaseModel):
    """Uniform error response envelope."""

    error: ErrorDetail
