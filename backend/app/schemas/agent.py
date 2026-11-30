"""Schemas for the agentic AI code review.

Two kinds of model live here:

* **LLM-facing** (`AgentAction`, `AgentFinalReport`, `AIFindingClaim`): the
  exact JSON the model must emit. They are validated strictly. Invalid output
  is sent back to the model with the validation errors, never trusted.
* **API-facing** (`VerifiedAIFinding`, `AgentReviewReport`, ...): what clients
  receive, including the deterministic verification verdict for every claim.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.analysis import Category, Severity, StaticAnalysisReport, StaticAnalysisRequest

_CATEGORY_SYNONYMS: dict[str, str] = {
    "bug": "logic",
    "error": "logic",
    "correctness": "logic",
    "edge-case": "logic",
    "vulnerability": "security",
    "performance": "suspicious",
    "maintainability": "complexity",
    "readability": "style",
}


class AIFindingClaim(BaseModel):
    """A defect the model *claims* to have found. Unverified by definition."""

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    title: str = Field(min_length=3, max_length=200)
    line: int = Field(ge=1, description="1-based line where the defect is.")
    end_line: int | None = Field(default=None, ge=1)
    severity: Severity
    category: Category
    evidence: str = Field(
        min_length=1,
        max_length=2000,
        description="Code copied verbatim from the file that shows the defect.",
    )
    explanation: str = Field(min_length=10, max_length=3000)
    failure_scenario: str = Field(
        default="", max_length=2000, description="Concrete input/state and the wrong outcome."
    )
    suggested_fix: str = Field(default="", max_length=3000)
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)

    @field_validator("severity", "category", mode="before")
    @classmethod
    def _normalise_enum(cls, value: Any) -> Any:
        if isinstance(value, str):
            lowered = value.strip().lower().replace("_", "-")
            return _CATEGORY_SYNONYMS.get(lowered, lowered)
        return value

    @model_validator(mode="after")
    def _check_range(self) -> AIFindingClaim:
        if self.end_line is not None and self.end_line < self.line:
            self.end_line = self.line
        return self


class AgentFinalReport(BaseModel):
    """The model's final answer."""

    model_config = ConfigDict(extra="ignore")

    summary: str = Field(default="", max_length=4000)
    findings: list[AIFindingClaim] = Field(default_factory=list, max_length=30)


class AgentAction(BaseModel):
    """One step of the agent: call a tool, or finish with a report."""

    model_config = ConfigDict(extra="ignore")

    thought: str = Field(default="", max_length=4000)
    action: Literal["call_tool", "finish"]
    tool: str | None = Field(default=None, max_length=64)
    arguments: dict[str, Any] = Field(default_factory=dict)
    report: AgentFinalReport | None = None

    @model_validator(mode="after")
    def _check_consistency(self) -> AgentAction:
        if self.action == "call_tool" and not self.tool:
            msg = "action 'call_tool' requires 'tool'"
            raise ValueError(msg)
        if self.action == "finish" and self.report is None:
            msg = "action 'finish' requires 'report'"
            raise ValueError(msg)
        return self


class VerificationStatus(StrEnum):
    """Deterministic verdict on an AI claim. Never 'confirmed'; tests confirm (M5)."""

    CORROBORATED = "corroborated"  # grounded in the source and backed by static analysis
    PLAUSIBLE = "plausible"  # grounded in the source; no independent confirmation
    REJECTED = "rejected"  # location or evidence does not exist: likely hallucination


class VerifiedAIFinding(BaseModel):
    """An AI claim plus TestPilot's verification of it."""

    claim: AIFindingClaim
    status: VerificationStatus
    verified_line: int | None = Field(
        default=None, description="Line where the evidence was actually found."
    )
    corroborating_rules: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)
    calibrated_confidence: float = Field(ge=0.0, le=1.0)


class AgentStep(BaseModel):
    """Audit trail entry for one agent step."""

    index: int
    action: Literal["call_tool", "finish", "invalid"]
    thought: str = ""
    tool: str | None = None
    arguments: dict[str, Any] = Field(default_factory=dict)
    observation: str = ""
    ok: bool = True
    duration_ms: float = Field(ge=0)


class AgentRunStatus(StrEnum):
    """How the agent run ended."""

    COMPLETED = "completed"
    STEP_LIMIT = "step_limit_reached"
    TIME_LIMIT = "time_limit_reached"
    INVALID_OUTPUT = "invalid_output"
    LLM_UNAVAILABLE = "llm_unavailable"
    LLM_ERROR = "llm_error"


class AgentReviewRequest(StaticAnalysisRequest):
    """Request body for ``POST /review/agent``."""

    max_steps: int | None = Field(
        default=None, ge=1, le=30, description="Override the server's agent step budget."
    )


class AgentReviewSummary(BaseModel):
    """Counts over the verified AI findings."""

    ai_findings: int
    corroborated: int
    plausible: int
    rejected: int
    steps: int
    tool_calls: int


DISCLAIMER = (
    "AI findings are hypotheses. 'corroborated' means the cited code exists and independent "
    "static analysis flags the same area; 'plausible' means only the cited code exists. "
    "Neither is a confirmed defect until reproduced by a test."
)


class AgentReviewReport(BaseModel):
    """Static analysis plus the agent's verified review."""

    review_id: str
    filename: str
    created_at: datetime
    provider: str | None
    model: str | None
    status: AgentRunStatus
    status_detail: str = ""
    static_report: StaticAnalysisReport
    ai_summary: str = ""
    ai_findings: list[VerifiedAIFinding] = Field(default_factory=list)
    summary: AgentReviewSummary
    steps: list[AgentStep] = Field(default_factory=list)
    disclaimer: str = DISCLAIMER
