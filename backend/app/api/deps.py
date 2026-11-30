"""FastAPI dependency providers.

Endpoints depend on these functions rather than constructing services
themselves, so tests can swap implementations via
``app.dependency_overrides``.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated

from fastapi import Depends

from app.core.config import Settings, get_settings
from app.services.agent.service import AgentReviewService
from app.services.llm import LLMProvider, build_provider
from app.services.static_analysis.engine import StaticAnalysisService


@lru_cache(maxsize=4)
def _service_for(settings: Settings) -> StaticAnalysisService:
    return StaticAnalysisService(settings)


def get_static_analysis_service(
    settings: Annotated[Settings, Depends(get_settings)],
) -> StaticAnalysisService:
    """Return a (cached) static analysis service for the active settings."""
    return _service_for(settings)


@lru_cache(maxsize=4)
def _provider_for(settings: Settings) -> LLMProvider | None:
    return build_provider(settings)


def get_llm_provider(
    settings: Annotated[Settings, Depends(get_settings)],
) -> LLMProvider | None:
    """Return the configured LLM provider (``None`` when disabled)."""
    return _provider_for(settings)


def get_agent_review_service(
    settings: Annotated[Settings, Depends(get_settings)],
    static_service: Annotated[StaticAnalysisService, Depends(get_static_analysis_service)],
    provider: Annotated[LLMProvider | None, Depends(get_llm_provider)],
) -> AgentReviewService:
    """Compose the agent review service from its dependencies."""
    return AgentReviewService(settings, static_service, provider)


SettingsDep = Annotated[Settings, Depends(get_settings)]
StaticAnalysisServiceDep = Annotated[StaticAnalysisService, Depends(get_static_analysis_service)]
AgentReviewServiceDep = Annotated[AgentReviewService, Depends(get_agent_review_service)]
