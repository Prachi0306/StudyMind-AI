"""Safe system status and capability discovery endpoint."""

from fastapi import APIRouter

from app.api.deps import DbSessionDep, SettingsDep
from app.schemas.system import SystemStatusResponse
from app.services.health import get_system_status

router = APIRouter(prefix="/system", tags=["system"])


@router.get("/status", response_model=SystemStatusResponse)
def system_status(settings: SettingsDep, db: DbSessionDep) -> SystemStatusResponse:
    """Return safe application metadata, product limits, and milestone capabilities."""
    return get_system_status(settings, db)
