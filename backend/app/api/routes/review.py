"""Agentic AI review endpoint."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import AgentReviewServiceDep
from app.schemas.agent import AgentReviewReport, AgentReviewRequest
from app.schemas.common import ErrorResponse

router = APIRouter(prefix="/review", tags=["review"])


@router.post(
    "/agent",
    response_model=AgentReviewReport,
    responses={
        413: {"model": ErrorResponse, "description": "Source exceeds the size limit"},
        422: {"model": ErrorResponse, "description": "Invalid source or request"},
    },
    summary="Static analysis plus an agentic local-LLM review with verified findings",
)
def review_agent(request: AgentReviewRequest, service: AgentReviewServiceDep) -> AgentReviewReport:
    """Run the review agent.

    The code is never executed. If the local model is unavailable the
    response still contains the static report, with ``status`` set to
    ``llm_unavailable``.
    """
    return service.review(request)
