# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

"""Framework-independent contracts shared by finance investigation agents."""

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class AgentExecutionStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    BLOCKED = "BLOCKED"
    SKIPPED = "SKIPPED"


class InvestigationStatus(str, Enum):
    CREATED = "CREATED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    PARTIALLY_COMPLETED = "PARTIALLY_COMPLETED"
    FAILED = "FAILED"


class AgentErrorCategory(str, Enum):
    BUSINESS = "BUSINESS"
    VALIDATION = "VALIDATION"
    AUTHORIZATION = "AUTHORIZATION"
    TECHNICAL = "TECHNICAL"


class AgentContract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AgentError(AgentContract):
    """Machine-readable error information safe to pass between agents."""

    category: AgentErrorCategory
    code: str = Field(min_length=1, max_length=100)
    message: str = Field(min_length=1, max_length=1000)
    details: dict[str, Any] = Field(default_factory=dict)
    retryable: bool = False


class SourceInfo(AgentContract):
    """Provenance for data used to produce an agent finding."""

    source_system: str = Field(min_length=1, max_length=128)
    source_type: str = Field(min_length=1, max_length=128)
    source_id: Optional[str] = Field(default=None, max_length=256)
    reference: Optional[str] = Field(default=None, max_length=512)
    retrieved_at: datetime = Field(default_factory=utc_now)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("retrieved_at")
    @classmethod
    def retrieved_at_is_timezone_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("retrieved_at must include a timezone")
        return value.astimezone(timezone.utc)


class AgentResponse(AgentContract):
    """Standard output payload returned by any investigation agent."""

    investigation_id: UUID
    task_id: UUID
    agent_name: str = Field(min_length=1, max_length=128)
    status: AgentExecutionStatus
    data: dict[str, Any] = Field(default_factory=dict)
    findings: list[str] = Field(default_factory=list)
    errors: list[AgentError] = Field(default_factory=list)
    sources: list[SourceInfo] = Field(default_factory=list)
    execution_time_ms: int = Field(default=0, ge=0)
    created_at: datetime = Field(default_factory=utc_now)
    completed_at: Optional[datetime] = None

    @property
    def structured_data(self) -> dict[str, Any]:
        """Compatibility name for consumers that describe response data as structured."""
        return self.data

    @field_validator("created_at", "completed_at")
    @classmethod
    def response_timestamps_are_timezone_aware(cls, value: Optional[datetime]) -> Optional[datetime]:
        if value is not None:
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError("agent response timestamps must include a timezone")
            return value.astimezone(timezone.utc)
        return value

    @model_validator(mode="after")
    def failed_response_has_error(self):
        if self.status == AgentExecutionStatus.FAILED and not self.errors:
            raise ValueError("a failed agent response must include at least one error")
        return self


class AgentExecutionResult(AgentResponse):
    """Agent response with identity and timing recorded by orchestration."""

    started_at: Optional[datetime] = None

    @field_validator("started_at")
    @classmethod
    def timestamps_are_timezone_aware(cls, value: Optional[datetime]) -> Optional[datetime]:
        if value is not None:
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError("agent execution timestamps must include a timezone")
            return value.astimezone(timezone.utc)
        return value

    @model_validator(mode="after")
    def timestamps_match_status(self):
        if self.started_at is not None and self.completed_at is not None and self.completed_at < self.started_at:
            raise ValueError("completed_at cannot precede started_at")
        if self.status == AgentExecutionStatus.PENDING and (self.started_at is not None or self.completed_at is not None):
            raise ValueError("pending executions cannot have start or completion timestamps")
        if self.status == AgentExecutionStatus.RUNNING and (self.started_at is None or self.completed_at is not None):
            raise ValueError("running executions require started_at and cannot have completed_at")
        if self.status in {AgentExecutionStatus.COMPLETED, AgentExecutionStatus.FAILED} and (self.started_at is None or self.completed_at is None):
            raise ValueError("completed and failed executions require start and completion timestamps")
        if self.status in {AgentExecutionStatus.BLOCKED, AgentExecutionStatus.SKIPPED} and self.completed_at is None:
            raise ValueError("blocked and skipped executions require completed_at")
        return self


class InvestigationContext(AgentContract):
    """Shared, in-memory state for a sequential multi-agent investigation."""

    investigation_id: UUID
    status: InvestigationStatus = InvestigationStatus.CREATED
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    agent_executions: dict[str, AgentExecutionResult]
    original_request: Optional[str] = None
    customer_identifier: Optional[str] = None
    customer_id: Optional[str] = None
    objective: Optional[str] = None
    plan: Optional["InvestigationPlan"] = None
    final_report: Optional["InvestigationReport"] = None
    errors: list[AgentError] = Field(default_factory=list)

    @field_validator("created_at", "updated_at")
    @classmethod
    def context_timestamps_are_timezone_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("investigation timestamps must include a timezone")
        return value.astimezone(timezone.utc)

    @model_validator(mode="after")
    def execution_keys_match_context(self):
        if self.updated_at < self.created_at:
            raise ValueError("updated_at cannot precede created_at")
        for name, execution in self.agent_executions.items():
            if name != execution.agent_name:
                raise ValueError("agent execution mapping key must match agent_name")
            if execution.investigation_id != self.investigation_id:
                raise ValueError("agent execution must belong to this investigation")
        return self


class InvestigationRequest(AgentContract):
    request: str = Field(min_length=1, max_length=4000)
    customer_identifier: Optional[str] = Field(default=None, min_length=1, max_length=128)


class InvestigationPlan(AgentContract):
    objective: str = Field(min_length=1, max_length=1000)
    customer_identifier: str = Field(min_length=1, max_length=128)
    planned_agents: list[str] = Field(min_length=1)
    mandatory_agents: list[str] = Field(default_factory=list)
    rationale: str = Field(default="Read-only finance account investigation.", max_length=1000)


class InvestigationReport(AgentContract):
    summary: str = Field(min_length=1, max_length=4000)
    findings: list[str] = Field(default_factory=list)
    discrepancies: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    source_count: int = Field(ge=0)


InvestigationContext.model_rebuild()
