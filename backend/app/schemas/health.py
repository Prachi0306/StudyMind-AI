"""Health endpoint response schemas."""

from typing import Literal

from pydantic import BaseModel


class LivenessResponse(BaseModel):
    """Response for GET /health/live."""

    status: Literal["ok"]
    service: str
    version: str


class ReadinessChecks(BaseModel):
    """Non-sensitive dependency status indicators."""

    database: Literal["ok", "unavailable"]


class ReadinessResponse(BaseModel):
    """Response for GET /health/ready."""

    status: Literal["ready", "not_ready"]
    checks: ReadinessChecks
