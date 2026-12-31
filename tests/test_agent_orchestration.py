# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

from app.models.agent_contracts import AgentErrorCategory, AgentExecutionStatus
from app.orchestration.agent_orchestrator import AgentOrchestrator
from app.services.llm_service import LLMUnavailable
from app.tools.finance_backend_client import FinanceBackendError
from app.models.agent_contracts import AgentError


CUSTOMER = {
    "customer_id": "e970dd1a-63b3-4c21-a9e7-7451c15266cf", "customer_number": "C1001",
    "legal_name": "Example Ltd", "display_name": None, "status": "ACTIVE",
    "primary_currency": "INR", "payment_terms_days": 30, "billing_email": None,
    "external_references": {}, "created_at": "2026-12-01T00:00:00Z",
    "updated_at": "2026-12-01T00:00:00Z", "version": 1,
}
INVOICE = {
    "invoice_id": "54f1ec8c-45fa-449c-a9f4-c42e46bbf876", "invoice_number": "INV-1001",
    "customer_id": CUSTOMER["customer_id"], "issue_date": "2026-12-01", "due_date": "2026-12-31",
    "currency": "INR", "subtotal": "50000.00", "tax_amount": "0.00", "total_amount": "50000.00",
    "amount_paid": "0.00", "balance_due": "50000.00", "status": "ISSUED", "approval": None,
    "created_at": "2026-12-01T00:00:00Z", "updated_at": "2026-12-01T00:00:00Z", "version": 1,
}
PAYMENT = {
    "payment_id": "31e14710-770e-40f6-af62-ae31e3260e4a", "payment_reference": "BANK-1001",
    "customer_id": CUSTOMER["customer_id"], "amount": "1200.00", "currency": "INR",
    "received_at": "2026-12-20T00:00:00Z", "method": "BANK_TRANSFER", "status": "UNAPPLIED",
    "bank_reference": "BNK-1", "duplicate_of_payment_id": None,
    "created_at": "2026-12-20T00:00:00Z", "updated_at": "2026-12-20T00:00:00Z", "version": 1,
}
RECONCILIATION = {
    "reconciliation_id": "1ba106f5-1d94-4ccd-a3e3-7b74273a275b", "investigation_id": "4ad2e564-128c-4dc0-a853-5944ea279c6d",
    "customer_id": CUSTOMER["customer_id"], "status": "PROPOSED", "currency": "INR",
    "invoice_ids": [INVOICE["invoice_id"]], "payment_ids": [PAYMENT["payment_id"]], "allocations": [],
    "unmatched_invoice_amount": "50000.00", "unapplied_payment_amount": "1200.00", "exceptions": [],
    "matching_rule_version": "EXACT_REFERENCE_ONLY_V1", "approval": None,
    "created_at": "2026-12-20T00:00:00Z", "updated_at": "2026-12-20T00:00:00Z", "version": 1,
}


class FakePlanner:
    def __init__(self, unavailable=False):
        self.unavailable = unavailable

    def propose_plan(self, request):
        if self.unavailable:
            raise LLMUnavailable("test unavailable")
        return {"objective": "Review account records", "customer_identifier": "C1001"}


class FakeBackend:
    def __init__(self, payment_error=False, customer_error=False):
        self.payment_error = payment_error
        self.customer_error = customer_error
        self.calls = []

    def find_customer(self, identifier):
        self.calls.append(("customer", identifier))
        if self.customer_error:
            raise FinanceBackendError(AgentError(category=AgentErrorCategory.BUSINESS, code="CUSTOMER_NOT_FOUND", message="Customer was not found."), 404)
        return CUSTOMER

    def list_invoices(self, customer_id):
        self.calls.append(("invoices", customer_id))
        return [INVOICE]

    def list_payments(self, customer_id):
        self.calls.append(("payments", customer_id))
        if self.payment_error:
            raise FinanceBackendError(AgentError(category=AgentErrorCategory.TECHNICAL, code="BACKEND_TIMEOUT", message="Finance backend request timed out.", retryable=True))
        return [PAYMENT]

    def list_reconciliations(self, customer_id):
        self.calls.append(("reconciliations", customer_id))
        return [RECONCILIATION]


def test_sequential_read_only_investigation_returns_sources_and_authoritative_amounts():
    backend = FakeBackend()
    result = AgentOrchestrator(backend, planner=FakePlanner()).investigate(
        "Investigate customer C1001 for open invoices and payments."
    )

    assert result.status.value == "COMPLETED"
    assert [name for name, _ in backend.calls] == ["customer", "invoices", "payments", "reconciliations"]
    assert result.agent_executions["INVOICE"].data["invoices"][0]["balance_due"] == "50000.00"
    assert result.agent_executions["PAYMENT"].data["payments"][0]["status"] == "UNAPPLIED"
    assert "not treated as invoice settlement" in " ".join(result.agent_executions["PAYMENT"].findings)
    assert result.final_report.source_count == 4
    assert all(item.sources for name, item in result.agent_executions.items() if name != "SUPERVISOR")


def test_backend_failure_returns_partial_findings_and_technical_limitation():
    result = AgentOrchestrator(FakeBackend(payment_error=True), planner=FakePlanner()).investigate(
        "Investigate customer C1001."
    )

    assert result.status.value == "PARTIALLY_COMPLETED"
    assert result.agent_executions["INVOICE"].status == AgentExecutionStatus.COMPLETED
    assert result.agent_executions["PAYMENT"].status == AgentExecutionStatus.FAILED
    assert result.agent_executions["RECONCILIATION"].status == AgentExecutionStatus.COMPLETED
    assert any("timed out" in item for item in result.final_report.limitations)
    assert result.agent_executions["INVOICE"].data["invoices"][0]["total_amount"] == "50000.00"


def test_customer_not_found_blocks_dependent_agents_without_inventing_financial_data():
    backend = FakeBackend(customer_error=True)
    result = AgentOrchestrator(backend, planner=FakePlanner()).investigate("Investigate customer C1001.")

    assert result.agent_executions["CUSTOMER"].status == AgentExecutionStatus.FAILED
    assert result.status.value == "FAILED"
    assert result.agent_executions["INVOICE"].status == AgentExecutionStatus.BLOCKED
    assert result.agent_executions["PAYMENT"].status == AgentExecutionStatus.BLOCKED
    assert result.agent_executions["INVOICE"].data == {}
    assert result.final_report.source_count == 0


def test_ollama_unavailable_uses_deterministic_customer_extraction():
    result = AgentOrchestrator(FakeBackend(), planner=FakePlanner(unavailable=True)).investigate(
        "Investigate customer C1001."
    )

    assert result.plan.customer_identifier == "C1001"
    assert result.status.value == "COMPLETED"
    assert result.agent_executions["SUPERVISOR"].errors[0].code == "OLLAMA_UNAVAILABLE"


def test_inactive_customer_status_is_reported_from_backend():
    backend = FakeBackend()
    backend.find_customer = lambda identifier: {**CUSTOMER, "status": "INACTIVE"}
    result = AgentOrchestrator(backend, planner=FakePlanner()).investigate("Investigate customer C1001.")

    assert result.status.value == "COMPLETED"
    assert "INACTIVE" in result.agent_executions["CUSTOMER"].findings[0]


def test_duplicate_suspected_payment_is_highlighted_without_double_counting():
    backend = FakeBackend()
    duplicate = {**PAYMENT, "payment_id": "af271b57-fba2-43a6-a740-8859c1cebd8f", "status": "DUPLICATE_SUSPECTED"}
    backend.list_payments = lambda customer_id: [duplicate]
    result = AgentOrchestrator(backend, planner=FakePlanner()).investigate("Investigate customer C1001.")
    payment_result = result.agent_executions["PAYMENT"]

    assert payment_result.data["duplicate_payment_ids"] == [duplicate["payment_id"]]
    assert any("duplicate-suspected" in item for item in payment_result.findings)


def test_missing_customer_identifier_is_explicit_and_agents_are_blocked():
    result = AgentOrchestrator(FakeBackend(), planner=FakePlanner(unavailable=True)).investigate(
        "Investigate the account and report what you find."
    )

    assert result.agent_executions["SUPERVISOR"].status == AgentExecutionStatus.FAILED
    assert result.status.value == "FAILED"
    assert all(result.agent_executions[name].status == AgentExecutionStatus.BLOCKED for name in ("CUSTOMER", "INVOICE", "PAYMENT", "RECONCILIATION"))
    assert result.final_report.limitations


def test_multiple_currencies_are_returned_as_backend_rows_without_combining_amounts():
    backend = FakeBackend()
    second = {**INVOICE, "invoice_id": "a091fe7f-ae98-4b54-bd68-1c7cc6462fa5", "currency": "USD", "total_amount": "20.00", "balance_due": "20.00"}
    backend.list_invoices = lambda customer_id: [INVOICE, second]
    result = AgentOrchestrator(backend, planner=FakePlanner()).investigate("Investigate customer C1001.")
    invoices = result.agent_executions["INVOICE"].data["invoices"]
    assert [(row["currency"], row["balance_due"]) for row in invoices] == [("INR", "50000.00"), ("USD", "20.00")]
    assert "total_outstanding" not in result.agent_executions["INVOICE"].data
