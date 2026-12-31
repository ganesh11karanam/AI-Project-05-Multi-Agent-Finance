# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

"""Sequential in-memory lifecycle management for shared investigations."""

from datetime import datetime, timezone
from typing import Iterable, Optional
from uuid import UUID, uuid4

from app.models.agent_contracts import (
    AgentError,
    AgentExecutionResult,
    AgentExecutionStatus,
    AgentResponse,
    InvestigationContext,
    InvestigationStatus,
    SourceInfo,
)


DEFAULT_AGENT_NAMES = (
    "SUPERVISOR",
    "CUSTOMER",
    "INVOICE",
    "PAYMENT",
    "RECONCILIATION",
)


class InvestigationManagerError(ValueError):
    """Base class for invalid investigation-manager operations."""


class UnknownInvestigationError(InvestigationManagerError):
    pass


class UnknownAgentError(InvestigationManagerError):
    pass


class InvalidAgentStateTransition(InvestigationManagerError):
    pass


class InvestigationManager:
    """Own investigation contexts and enforce sequential agent transitions.

    Contexts are kept in memory for this phase. A caller passes the context ID
    and the manager updates a single shared context; persistence and parallel
    scheduling are intentionally outside this foundation.
    """

    def __init__(self):
        self._contexts: dict[UUID, InvestigationContext] = {}

    def create_investigation(
        self,
        agent_names: Iterable[str] = DEFAULT_AGENT_NAMES,
        investigation_id: Optional[UUID] = None,
        original_request: Optional[str] = None,
        customer_identifier: Optional[str] = None,
    ) -> InvestigationContext:
        names = tuple(agent_names)
        if not names:
            raise ValueError("an investigation must define at least one agent")
        if any(not isinstance(name, str) or not name.strip() for name in names):
            raise ValueError("agent names must be non-empty strings")
        if len(set(names)) != len(names):
            raise ValueError("agent names must be unique")

        context_id = investigation_id or uuid4()
        if context_id in self._contexts:
            raise ValueError("investigation ID already exists")
        timestamp = self._now()
        executions = {
            name: AgentExecutionResult(
                investigation_id=context_id,
                task_id=uuid4(),
                agent_name=name,
                status=AgentExecutionStatus.PENDING,
            )
            for name in names
        }
        context = InvestigationContext(
            investigation_id=context_id,
            status=InvestigationStatus.CREATED,
            created_at=timestamp,
            updated_at=timestamp,
            agent_executions=executions,
            original_request=original_request,
            customer_identifier=customer_identifier,
        )
        self._contexts[context_id] = context
        return context

    def get_context(self, investigation_id: UUID) -> InvestigationContext:
        try:
            return self._contexts[UUID(str(investigation_id))]
        except (KeyError, ValueError, TypeError) as exc:
            raise UnknownInvestigationError(f"Unknown investigation: {investigation_id}") from exc

    def start_agent(self, investigation_id: UUID, agent_name: str) -> AgentExecutionResult:
        context = self.get_context(investigation_id)
        current = self._execution(context, agent_name)
        if current.status != AgentExecutionStatus.PENDING:
            raise InvalidAgentStateTransition(f"Cannot start {agent_name} from {current.status.value}.")
        running = [name for name, item in context.agent_executions.items() if item.status == AgentExecutionStatus.RUNNING]
        if running:
            raise InvalidAgentStateTransition(f"Sequential execution already has a running agent: {running[0]}.")

        updated = self._copy_execution(current, status=AgentExecutionStatus.RUNNING, started_at=self._now())
        self._store_execution(context, updated)
        return updated

    def record_result(
        self,
        investigation_id: UUID,
        agent_name: str,
        task_id: UUID,
        response: AgentResponse,
    ) -> AgentExecutionResult:
        """Record a successful response for the identified running agent."""
        if response.status != AgentExecutionStatus.COMPLETED:
            raise InvalidAgentStateTransition("record_result requires a COMPLETED AgentResponse.")
        context = self.get_context(investigation_id)
        if response.investigation_id != context.investigation_id or response.task_id != task_id or response.agent_name != agent_name:
            raise InvalidAgentStateTransition("Agent response identity does not match the active execution.")
        current = self._running_execution(context, agent_name, task_id)
        return self._finish_execution(context, current, response)

    def record_failure(
        self,
        investigation_id: UUID,
        agent_name: str,
        task_id: UUID,
        error: AgentError,
        findings: Optional[list[str]] = None,
        structured_data: Optional[dict] = None,
        sources: Optional[list[SourceInfo]] = None,
    ) -> AgentExecutionResult:
        context = self.get_context(investigation_id)
        current = self._running_execution(context, agent_name, task_id)
        response = AgentResponse(
            investigation_id=context.investigation_id,
            task_id=current.task_id,
            agent_name=agent_name,
            status=AgentExecutionStatus.FAILED,
            findings=findings or [],
            data=structured_data or {},
            errors=[error],
            sources=sources or [],
            completed_at=self._now(),
        )
        return self._finish_execution(context, current, response)

    def mark_blocked(
        self,
        investigation_id: UUID,
        agent_name: str,
        error: Optional[AgentError] = None,
    ) -> AgentExecutionResult:
        context = self.get_context(investigation_id)
        current = self._execution(context, agent_name)
        if current.status not in {AgentExecutionStatus.PENDING, AgentExecutionStatus.RUNNING}:
            raise InvalidAgentStateTransition(f"Cannot block {agent_name} from {current.status.value}.")
        blocked = AgentExecutionResult(
            investigation_id=context.investigation_id,
            task_id=current.task_id,
            agent_name=agent_name,
            status=AgentExecutionStatus.BLOCKED,
            started_at=current.started_at,
            completed_at=self._now(),
            errors=[error] if error else [],
        )
        self._store_execution(context, blocked)
        return blocked

    def mark_skipped(self, investigation_id: UUID, agent_name: str) -> AgentExecutionResult:
        context = self.get_context(investigation_id)
        current = self._execution(context, agent_name)
        if current.status != AgentExecutionStatus.PENDING:
            raise InvalidAgentStateTransition(f"Cannot skip {agent_name} from {current.status.value}.")
        skipped = AgentExecutionResult(
            investigation_id=context.investigation_id,
            task_id=current.task_id,
            agent_name=agent_name,
            status=AgentExecutionStatus.SKIPPED,
            completed_at=self._now(),
        )
        self._store_execution(context, skipped)
        return skipped

    @staticmethod
    def _now() -> datetime:
        return datetime.now(timezone.utc)

    @staticmethod
    def _execution(context: InvestigationContext, agent_name: str) -> AgentExecutionResult:
        try:
            return context.agent_executions[agent_name]
        except KeyError as exc:
            raise UnknownAgentError(f"Unknown agent: {agent_name}") from exc

    def _running_execution(
        self,
        context: InvestigationContext,
        agent_name: Optional[str],
        task_id: UUID,
    ) -> AgentExecutionResult:
        if agent_name is not None:
            current = self._execution(context, agent_name)
            if current.task_id != task_id:
                raise InvalidAgentStateTransition("Task ID does not match the active agent execution.")
            if current.status != AgentExecutionStatus.RUNNING:
                raise InvalidAgentStateTransition(f"Cannot complete {agent_name} from {current.status.value}.")
            return current
        return self._running_execution_by_task(context, task_id)

    @staticmethod
    def _running_execution_by_task(context: InvestigationContext, task_id: UUID) -> AgentExecutionResult:
        for current in context.agent_executions.values():
            if current.task_id == task_id:
                if current.status != AgentExecutionStatus.RUNNING:
                    raise InvalidAgentStateTransition(f"Cannot complete agent from {current.status.value}.")
                return current
        raise InvalidAgentStateTransition("Task ID does not belong to a running agent in this investigation.")

    def _finish_execution(
        self,
        context: InvestigationContext,
        current: AgentExecutionResult,
        response: AgentResponse,
    ) -> AgentExecutionResult:
        completed = AgentExecutionResult(
            investigation_id=context.investigation_id,
            task_id=current.task_id,
            agent_name=current.agent_name,
            status=response.status,
            started_at=current.started_at,
            completed_at=response.completed_at or self._now(),
            data=response.data,
            findings=response.findings,
            errors=response.errors,
            sources=response.sources,
            execution_time_ms=response.execution_time_ms,
            created_at=response.created_at,
        )
        self._store_execution(context, completed)
        return completed

    def _store_execution(self, context: InvestigationContext, result: AgentExecutionResult) -> None:
        context.agent_executions[result.agent_name] = result
        context.errors = [error for execution in context.agent_executions.values() for error in execution.errors]
        context.updated_at = self._now()
        context.status = self._overall_status(context)

    @staticmethod
    def _copy_execution(current: AgentExecutionResult, **changes) -> AgentExecutionResult:
        values = current.model_dump()
        values.update(changes)
        return AgentExecutionResult.model_validate(values)

    @staticmethod
    def _overall_status(context: InvestigationContext) -> InvestigationStatus:
        statuses = [execution.status for execution in context.agent_executions.values()]
        if all(status == AgentExecutionStatus.PENDING for status in statuses):
            return InvestigationStatus.CREATED
        if any(status in {AgentExecutionStatus.PENDING, AgentExecutionStatus.RUNNING} for status in statuses):
            return InvestigationStatus.IN_PROGRESS

        # A completed Supervisor plan is not itself successful financial
        # coverage. At least one worker must complete before failures are
        # classified as partial success.
        completed = any(
            name != "SUPERVISOR" and execution.status == AgentExecutionStatus.COMPLETED
            for name, execution in context.agent_executions.items()
        )
        failed = any(status == AgentExecutionStatus.FAILED for status in statuses)
        blocked = any(status == AgentExecutionStatus.BLOCKED for status in statuses)
        if completed and (failed or blocked):
            return InvestigationStatus.PARTIALLY_COMPLETED
        if failed or blocked or all(status == AgentExecutionStatus.SKIPPED for status in statuses):
            return InvestigationStatus.FAILED
        return InvestigationStatus.COMPLETED
