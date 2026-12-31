# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

"""Invoice status and authoritative balance investigator."""

from time import perf_counter

from app.agents.common import backend_source, response_for
from app.models.agent_contracts import AgentError, AgentErrorCategory, AgentExecutionStatus
from app.tools.finance_backend_client import FinanceBackendError


class InvoiceAgent:
    name = "INVOICE"

    def __init__(self, invoice_tools):
        self.tools = invoice_tools

    def execute(self, context):
        started = perf_counter()
        if not context.customer_id:
            return response_for(context, self.name, AgentExecutionStatus.BLOCKED, started, errors=[AgentError(
                category=AgentErrorCategory.BUSINESS, code="CUSTOMER_CONTEXT_REQUIRED",
                message="Invoice investigation is blocked until the customer is verified.",
            )])
        try:
            invoices = self.tools.list_customer_invoices(context.customer_id)
        except FinanceBackendError as exc:
            return response_for(context, self.name, AgentExecutionStatus.FAILED, started, errors=[exc.error])
        outstanding = [invoice for invoice in invoices if invoice.get("balance_due") not in {None, "0.00"}]
        overdue = [invoice for invoice in invoices if invoice.get("status") == "OVERDUE"]
        disputed = [invoice for invoice in invoices if invoice.get("status") == "DISPUTED"]
        findings = [f"Retrieved {len(invoices)} invoice record(s)."]
        if outstanding:
            findings.append(f"{len(outstanding)} invoice(s) have an outstanding backend balance.")
        if overdue:
            findings.append(f"{len(overdue)} invoice(s) are marked overdue by the backend.")
        if disputed:
            findings.append(f"{len(disputed)} invoice(s) are marked disputed by the backend.")
        if not invoices:
            findings.append("No invoices were returned for this customer.")
        return response_for(
            context, self.name, AgentExecutionStatus.COMPLETED, started,
            data={"invoices": invoices, "outstanding_invoice_ids": [row["invoice_id"] for row in outstanding], "overdue_invoice_ids": [row["invoice_id"] for row in overdue], "disputed_invoice_ids": [row["invoice_id"] for row in disputed]},
            findings=findings,
            sources=[backend_source("GET /api/v1/invoices", "invoice", row["invoice_id"]) for row in invoices],
        )
