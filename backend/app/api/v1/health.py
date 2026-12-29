"""Liveness and readiness endpoints."""

from fastapi import APIRouter, status
from fastapi.responses import JSONResponse

from app.api.deps import DbSessionDep, SettingsDep
from app.schemas.health import LivenessResponse, ReadinessResponse
from app.services.health import get_liveness, get_readiness

router = APIRouter(tags=["health"])


@router.get("/health/live", response_model=LivenessResponse)
def health_live(settings: SettingsDep) -> LivenessResponse:
    """Check whether the FastAPI process is running (no database call)."""
    return get_liveness(settings)


@router.get(
    "/health/ready",
    response_model=ReadinessResponse,
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ReadinessResponse}},
)
def health_ready(db: DbSessionDep) -> ReadinessResponse | JSONResponse:
    """Check required backend infrastructure without leaking sensitive details."""
    readiness = get_readiness(db)
    if readiness.status != "ready":
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=readiness.model_dump(),
        )
    return readiness
