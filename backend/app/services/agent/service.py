"""Agentic review orchestration.

static analysis ─► ReviewContext ─► ReviewAgent (LLM + read-only tools) ─► ClaimVerifier ─► report

The static report is always produced. If the model is disabled, unreachable
or misbehaves, the response still contains the full static analysis plus a
status explaining why AI findings are missing. AI is additive, never a
single point of failure.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from app.core.config import Settings
from app.core.logging import get_logger
from app.schemas.agent import (
    AgentReviewReport,
    AgentReviewRequest,
    AgentReviewSummary,
    AgentRunStatus,
    VerificationStatus,
    VerifiedAIFinding,
)
from app.services.agent.context import ReviewContext
from app.services.agent.loop import AgentRunResult, ReviewAgent
from app.services.agent.tools import ToolRegistry
from app.services.agent.verifier import ClaimVerifier
from app.services.llm.base import LLMProvider
from app.services.static_analysis.engine import StaticAnalysisService

logger = get_logger(__name__)


def summarize_review(findings: list[VerifiedAIFinding], run: AgentRunResult) -> AgentReviewSummary:
    """Count verified findings by status."""

    def count(status: VerificationStatus) -> int:
        return sum(1 for f in findings if f.status is status)

    return AgentReviewSummary(
        ai_findings=len(findings),
        corroborated=count(VerificationStatus.CORROBORATED),
        plausible=count(VerificationStatus.PLAUSIBLE),
        rejected=count(VerificationStatus.REJECTED),
        steps=len(run.steps),
        tool_calls=run.tool_calls,
    )


class AgentReviewService:
    """Runs static analysis and, when a model is available, the review agent."""

    def __init__(
        self,
        settings: Settings,
        static_service: StaticAnalysisService,
        provider: LLMProvider | None,
        registry: ToolRegistry | None = None,
    ) -> None:
        self._settings = settings
        self._static = static_service
        self._provider = provider
        self._registry = registry or ToolRegistry()

    def llm_status(self) -> tuple[bool, str]:
        """Whether the model can be used right now, with a reason."""
        if self._provider is None:
            return False, "LLM provider disabled (TESTPILOT_LLM_PROVIDER=disabled)"
        return self._provider.availability()

    def review(self, request: AgentReviewRequest) -> AgentReviewReport:
        """Produce a full review; never fails because of the model."""
        static_report = self._static.analyze(request)
        ctx = ReviewContext.build(request.filename, request.source_code, static_report)

        available, detail = self.llm_status()
        if available and self._provider is not None:
            run = self._agent(request).run(ctx)
        else:
            run = AgentRunResult(status=AgentRunStatus.LLM_UNAVAILABLE, detail=detail)

        claims = run.report.findings if run.report else []
        verified = ClaimVerifier(ctx).verify_all(claims)
        logger.info(
            "Agent review of %s: status=%s claims=%d steps=%d",
            request.filename,
            run.status.value,
            len(claims),
            len(run.steps),
        )
        return AgentReviewReport(
            review_id=str(uuid.uuid4()),
            filename=request.filename,
            created_at=datetime.now(UTC),
            provider=self._provider.name if self._provider else None,
            model=self._provider.model if self._provider else None,
            status=run.status,
            status_detail=run.detail,
            static_report=static_report,
            ai_summary=run.report.summary if run.report else "",
            ai_findings=verified,
            summary=summarize_review(verified, run),
            steps=run.steps,
        )

    def _agent(self, request: AgentReviewRequest) -> ReviewAgent:
        assert self._provider is not None  # noqa: S101 - guarded by caller
        s = self._settings
        return ReviewAgent(
            self._provider,
            self._registry,
            max_steps=request.max_steps or s.agent_max_steps,
            max_repairs=s.agent_max_repairs,
            timeout_seconds=s.agent_timeout_seconds,
            observation_chars=s.agent_observation_chars,
            context_tokens=s.llm_context_tokens,
            inline_source_lines=s.agent_inline_source_lines,
        )
