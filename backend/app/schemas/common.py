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


class LLMStatus(BaseModel):
    """Availability of the local model used by the review agent."""

    provider: str | None
    model: str | None
    available: bool
    detail: str


class HealthResponse(BaseModel):
    """Liveness / readiness information."""

    status: str
    version: str
    environment: str
    tools: dict[str, bool]
    llm: LLMStatus
