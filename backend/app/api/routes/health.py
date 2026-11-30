"""Health endpoint."""

from __future__ import annotations

from fastapi import APIRouter

from app import __version__
from app.api.deps import AgentReviewServiceDep, SettingsDep, StaticAnalysisServiceDep
from app.schemas.common import HealthResponse, LLMStatus

router = APIRouter(tags=["health"])


@router.get(
    "/health", response_model=HealthResponse, summary="Service health and tool availability"
)
def health(
    settings: SettingsDep, service: StaticAnalysisServiceDep, review: AgentReviewServiceDep
) -> HealthResponse:
    """Report liveness, installed analysers and whether the local model is ready.

    ``status`` stays ``ok`` when the model is unavailable: AI review is optional
    and the static analysis API remains fully functional.
    """
    available, detail = review.llm_status()
    return HealthResponse(
        status="ok",
        version=__version__,
        environment=settings.environment,
        tools=service.tool_availability(),
        llm=LLMStatus(
            provider=settings.llm_provider if settings.llm_provider != "disabled" else None,
            model=settings.llm_model if settings.llm_provider != "disabled" else None,
            available=available,
            detail=detail,
        ),
    )
