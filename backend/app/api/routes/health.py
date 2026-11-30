"""Health endpoint."""

from __future__ import annotations

from fastapi import APIRouter

from app import __version__
from app.api.deps import SettingsDep, StaticAnalysisServiceDep
from app.schemas.common import HealthResponse

router = APIRouter(tags=["health"])


@router.get(
    "/health", response_model=HealthResponse, summary="Service health and tool availability"
)
def health(settings: SettingsDep, service: StaticAnalysisServiceDep) -> HealthResponse:
    """Report liveness plus which external analysers are installed."""
    return HealthResponse(
        status="ok",
        version=__version__,
        environment=settings.environment,
        tools=service.tool_availability(),
    )
