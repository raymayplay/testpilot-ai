"""Schemas shared across endpoints."""

from __future__ import annotations

from pydantic import BaseModel


class ErrorDetail(BaseModel):
    """Machine-readable error payload."""

    code: str
    message: str


class ErrorResponse(BaseModel):
    """Envelope returned for every handled error."""

    error: ErrorDetail


class HealthResponse(BaseModel):
    """Liveness / readiness information."""

    status: str
    version: str
    environment: str
    tools: dict[str, bool]
