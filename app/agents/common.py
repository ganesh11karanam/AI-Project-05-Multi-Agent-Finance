# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

"""Helpers for producing consistent, provenance-aware agent responses."""

from datetime import datetime, timezone
from time import perf_counter

from app.models.agent_contracts import (
    AgentError,
    AgentExecutionStatus,
    AgentResponse,
    SourceInfo,
)


def response_for(context, agent_name, status, started, data=None, findings=None, errors=None, sources=None):
    completed = datetime.now(timezone.utc)
    execution = context.agent_executions[agent_name]
    return AgentResponse(
        investigation_id=context.investigation_id,
        task_id=execution.task_id,
        agent_name=agent_name,
        status=status,
        data=data or {},
        findings=findings or [],
        errors=errors or [],
        sources=sources or [],
        execution_time_ms=max(0, round((perf_counter() - started) * 1000)),
        created_at=completed,
        completed_at=completed,
    )


def backend_source(endpoint, source_type, source_id=None):
    return SourceInfo(
        source_system="finance-backend-api",
        source_type=source_type,
        source_id=str(source_id) if source_id is not None else None,
        reference=endpoint,
    )


def backend_failure(error: AgentError):
    return [error]
