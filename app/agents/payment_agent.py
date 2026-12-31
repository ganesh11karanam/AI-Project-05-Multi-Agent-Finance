# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

"""Payment status, duplicate and unapplied-payment investigator."""

from time import perf_counter

from app.agents.common import backend_source, response_for
from app.models.agent_contracts import AgentError, AgentErrorCategory, AgentExecutionStatus
from app.tools.finance_backend_client import FinanceBackendError


class PaymentAgent:
    name = "PAYMENT"

    def __init__(self, payment_tools):
        self.tools = payment_tools

    def execute(self, context):
        started = perf_counter()
        if not context.customer_id:
            return response_for(context, self.name, AgentExecutionStatus.BLOCKED, started, errors=[AgentError(
                category=AgentErrorCategory.BUSINESS, code="CUSTOMER_CONTEXT_REQUIRED",
                message="Payment investigation is blocked until the customer is verified.",
            )])
        try:
            payments = self.tools.list_customer_payments(context.customer_id)
        except FinanceBackendError as exc:
            return response_for(context, self.name, AgentExecutionStatus.FAILED, started, errors=[exc.error])
        duplicates = [payment for payment in payments if payment.get("status") == "DUPLICATE_SUSPECTED"]
        unapplied = [payment for payment in payments if payment.get("status") in {"RECORDED", "UNAPPLIED"}]
        findings = [f"Retrieved {len(payments)} payment record(s)."]
        if duplicates:
            findings.append(f"{len(duplicates)} payment(s) are marked duplicate-suspected by the backend.")
        if unapplied:
            findings.append(f"{len(unapplied)} payment(s) are recorded or unapplied and are not treated as invoice settlement.")
        if not payments:
            findings.append("No payments were returned for this customer.")
        return response_for(
            context, self.name, AgentExecutionStatus.COMPLETED, started,
            data={"payments": payments, "duplicate_payment_ids": [row["payment_id"] for row in duplicates], "unapplied_payment_ids": [row["payment_id"] for row in unapplied]},
            findings=findings,
            sources=[backend_source("GET /api/v1/payments", "payment", row["payment_id"]) for row in payments],
        )
