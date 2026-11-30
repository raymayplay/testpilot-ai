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
from app.services.static_analysis.engine import StaticAnalysisService


@lru_cache(maxsize=4)
def _service_for(settings: Settings) -> StaticAnalysisService:
    return StaticAnalysisService(settings)


def get_static_analysis_service(
    settings: Annotated[Settings, Depends(get_settings)],
) -> StaticAnalysisService:
    """Return a (cached) static analysis service for the active settings."""
    return _service_for(settings)


SettingsDep = Annotated[Settings, Depends(get_settings)]
StaticAnalysisServiceDep = Annotated[StaticAnalysisService, Depends(get_static_analysis_service)]
