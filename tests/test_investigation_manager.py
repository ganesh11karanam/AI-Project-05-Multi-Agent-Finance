# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

from datetime import datetime, timezone
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.models.agent_contracts import (
    AgentError,
    AgentErrorCategory,
    AgentExecutionResult,
    AgentExecutionStatus,
    AgentResponse,
    InvestigationStatus,
    SourceInfo,
)
from app.orchestration.investigation_manager import (
    InvalidAgentStateTransition,
    InvestigationManager,
)


def completed_response(investigation_id, task_id, agent_name, **kwargs):
    return AgentResponse(
        investigation_id=investigation_id,
        task_id=task_id,
        agent_name=agent_name,
        status=AgentExecutionStatus.COMPLETED,
        **kwargs,
    )


def test_investigation_creation_has_all_five_agents_pending():
    manager = InvestigationManager()
    context = manager.create_investigation()

    assert context.status == InvestigationStatus.CREATED
    assert set(context.agent_executions) == {
        "SUPERVISOR", "CUSTOMER", "INVOICE", "PAYMENT", "RECONCILIATION",
    }
    assert all(item.status == AgentExecutionStatus.PENDING for item in context.agent_executions.values())
    assert all(item.investigation_id == context.investigation_id for item in context.agent_executions.values())
    assert all(item.task_id for item in context.agent_executions.values())


def test_successful_agent_result_records_findings_sources_and_timestamps():
    manager = InvestigationManager()
    context = manager.create_investigation(["CUSTOMER"])
    started = manager.start_agent(context.investigation_id, "CUSTOMER")
    assert started.status == AgentExecutionStatus.RUNNING
    assert started.started_at.tzinfo == timezone.utc
    assert context.status == InvestigationStatus.IN_PROGRESS

    result = manager.record_result(
        context.investigation_id,
        "CUSTOMER",
        started.task_id,
        completed_response(
            context.investigation_id, started.task_id, "CUSTOMER",
            findings=["Customer is active."],
            data={"customer_status": "ACTIVE"},
            sources=[SourceInfo(source_system="finance-api", source_type="customer", source_id="C-1")],
        ),
    )

    assert result.status == AgentExecutionStatus.COMPLETED
    assert result.findings == ["Customer is active."]
    assert result.structured_data == {"customer_status": "ACTIVE"}
    assert result.sources[0].source_id == "C-1"
    assert result.completed_at.tzinfo == timezone.utc
    assert result.completed_at >= result.started_at
    assert context.status == InvestigationStatus.COMPLETED


def test_failure_and_partial_success_preserve_successful_findings():
    manager = InvestigationManager()
    context = manager.create_investigation(["CUSTOMER", "INVOICE", "PAYMENT"])

    customer = manager.start_agent(context.investigation_id, "CUSTOMER")
    manager.record_result(
        context.investigation_id, "CUSTOMER", customer.task_id,
        completed_response(context.investigation_id, customer.task_id, "CUSTOMER", findings=["Customer verified."]),
    )
    invoice = manager.start_agent(context.investigation_id, "INVOICE")
    failed = manager.record_failure(
        context.investigation_id,
        "INVOICE",
        invoice.task_id,
        AgentError(category=AgentErrorCategory.TECHNICAL, code="UPSTREAM_TIMEOUT", message="Invoice source timed out.", retryable=True),
        findings=["Invoice lookup started."],
    )
    manager.mark_skipped(context.investigation_id, "PAYMENT")

    assert failed.status == AgentExecutionStatus.FAILED
    assert failed.errors[0].category == AgentErrorCategory.TECHNICAL
    assert context.status == InvestigationStatus.PARTIALLY_COMPLETED
    assert context.agent_executions["CUSTOMER"].findings == ["Customer verified."]
    assert context.agent_executions["INVOICE"].findings == ["Invoice lookup started."]


def test_blocked_agent_status_and_overall_status():
    manager = InvestigationManager()
    context = manager.create_investigation(["RECONCILIATION"])
    error = AgentError(category=AgentErrorCategory.BUSINESS, code="APPROVAL_REQUIRED", message="Approval is required.")

    blocked = manager.mark_blocked(context.investigation_id, "RECONCILIATION", error)

    assert blocked.status == AgentExecutionStatus.BLOCKED
    assert blocked.errors == [error]
    assert blocked.completed_at is not None
    assert context.status == InvestigationStatus.FAILED


def test_overall_status_is_completed_when_remaining_agents_are_skipped():
    manager = InvestigationManager()
    context = manager.create_investigation(["CUSTOMER", "PAYMENT"])
    current = manager.start_agent(context.investigation_id, "CUSTOMER")
    manager.record_result(
        context.investigation_id, "CUSTOMER", current.task_id,
        completed_response(context.investigation_id, current.task_id, "CUSTOMER", findings=["Customer checked."]),
    )
    manager.mark_skipped(context.investigation_id, "PAYMENT")

    assert context.status == InvestigationStatus.COMPLETED


def test_all_failed_agents_produce_failed_investigation_status():
    manager = InvestigationManager()
    context = manager.create_investigation(["INVOICE"])
    current = manager.start_agent(context.investigation_id, "INVOICE")
    manager.record_failure(
        context.investigation_id, "INVOICE", current.task_id,
        AgentError(category=AgentErrorCategory.VALIDATION, code="BAD_SCOPE", message="Invoice scope is invalid."),
    )

    assert context.status == InvestigationStatus.FAILED


def test_invalid_state_transitions_are_rejected():
    manager = InvestigationManager()
    context = manager.create_investigation(["CUSTOMER", "INVOICE"])
    task_id = context.agent_executions["CUSTOMER"].task_id
    response = completed_response(context.investigation_id, task_id, "CUSTOMER", findings=["ok"])

    with pytest.raises(InvalidAgentStateTransition):
        manager.record_result(context.investigation_id, "CUSTOMER", task_id, response)

    manager.start_agent(context.investigation_id, "CUSTOMER")
    with pytest.raises(InvalidAgentStateTransition):
        manager.start_agent(context.investigation_id, "INVOICE")


def test_timestamp_and_pydantic_contract_validation():
    with pytest.raises(ValidationError):
        SourceInfo(source_system="finance-api", source_type="payment", retrieved_at=datetime(2026, 12, 1))

    with pytest.raises(ValidationError):
        AgentResponse(
            investigation_id=uuid4(), task_id=uuid4(), agent_name="CUSTOMER",
            status=AgentExecutionStatus.FAILED, findings=["partial result"],
        )

    with pytest.raises(ValidationError):
        AgentError(category="NOT_AN_ERROR_CATEGORY", code="BAD", message="Invalid category.")

    with pytest.raises(ValidationError):
        AgentExecutionResult(
            investigation_id=uuid4(), task_id=uuid4(), agent_name="CUSTOMER",
            status=AgentExecutionStatus.COMPLETED,
            started_at=datetime(2026, 12, 2, tzinfo=timezone.utc),
            completed_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        )
