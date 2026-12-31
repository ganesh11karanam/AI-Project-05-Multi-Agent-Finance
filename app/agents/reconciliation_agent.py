# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

"""Reconciliation status investigator; does not compute or post allocations."""

from time import perf_counter

from app.agents.common import backend_source, response_for
from app.models.agent_contracts import AgentError, AgentErrorCategory, AgentExecutionStatus
from app.tools.finance_backend_client import FinanceBackendError


class ReconciliationAgent:
    name = "RECONCILIATION"

    def __init__(self, reconciliation_tools):
        self.tools = reconciliation_tools

    def execute(self, context):
        started = perf_counter()
        if not context.customer_id:
            return response_for(context, self.name, AgentExecutionStatus.BLOCKED, started, errors=[AgentError(
                category=AgentErrorCategory.BUSINESS, code="CUSTOMER_CONTEXT_REQUIRED",
                message="Reconciliation lookup is blocked until the customer is verified.",
            )])
        try:
            rows = self.tools.list_customer_reconciliations(context.customer_id)
        except FinanceBackendError as exc:
            return response_for(context, self.name, AgentExecutionStatus.FAILED, started, errors=[exc.error])
        findings = [f"Retrieved {len(rows)} reconciliation record(s)."]
        if not rows:
            findings.append("No reconciliation records were returned for this customer.")
        for row in rows:
            for exception in row.get("exceptions", []):
                code = exception.get("code", "RECONCILIATION_EXCEPTION") if isinstance(exception, dict) else "RECONCILIATION_EXCEPTION"
                message = exception.get("message", "Backend reported a reconciliation exception.") if isinstance(exception, dict) else str(exception)
                findings.append(f"Reconciliation exception {code}: {message}")
        return response_for(
            context, self.name, AgentExecutionStatus.COMPLETED, started,
            data={"reconciliations": rows, "statuses": [row["status"] for row in rows]},
            findings=findings,
            sources=[backend_source("GET /api/v1/reconciliations", "reconciliation", row["reconciliation_id"]) for row in rows],
        )
