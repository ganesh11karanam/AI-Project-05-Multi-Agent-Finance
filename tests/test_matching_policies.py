# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

from datetime import date
from decimal import Decimal
from uuid import UUID

from app.api import create_app
from app.models.schemas import CustomerCreate, InvoiceCreate, InvestigationCreate, PaymentCreate, ReconciliationCreate


def setup_customer_and_service(tmp_path):
    app = create_app(str(tmp_path / "matching.db"))
    service = app.state.finance_service
    customer = service.create_customer(CustomerCreate(customer_number="MATCH-C", legal_name="Matching Customer"))
    return service, UUID(customer["customer_id"])


def add_invoice(service, customer_id, number, due_date):
    draft = service.create_invoice(InvoiceCreate(
        invoice_number=number, customer_id=customer_id,
        issue_date=date(2026, 1, 1), due_date=due_date, currency="USD",
        subtotal=Decimal("100.00"), tax_amount=Decimal("0.00"),
    ))
    from app.models.schemas import ApprovalRequest
    return service.issue_invoice(draft["invoice_id"], ApprovalRequest(reason="Approved", expected_version=draft["version"]), actor="approver")


def add_payment(service, customer_id, reference, bank_reference, key):
    return service.create_payment(PaymentCreate(
        payment_reference=reference, customer_id=customer_id, amount=Decimal("100.00"),
        currency="USD", received_at="2026-02-01T00:00:00Z", method="BANK_TRANSFER",
        bank_reference=bank_reference,
    ), key)


def reconcile(service, customer_id, invoices, payments, policy):
    context = service.create_investigation(InvestigationCreate(customer_id=customer_id, purpose="Matching policy test"))
    return service.create_reconciliation(ReconciliationCreate(
        investigation_id=UUID(context["investigation_id"]), customer_id=customer_id,
        invoice_ids=[UUID(row["invoice_id"]) for row in invoices],
        payment_ids=[UUID(row["payment_id"]) for row in payments],
        matching_policy=policy,
    ))


def test_exact_reference_wins_before_approved_fifo_fallback(tmp_path):
    service, customer_id = setup_customer_and_service(tmp_path)
    earlier_invoice = add_invoice(service, customer_id, "INV-EARLY", date(2026, 2, 1))
    later_invoice = add_invoice(service, customer_id, "INV-LATE", date(2026, 3, 1))
    exact_payment = add_payment(service, customer_id, "INV-LATE", "BANK-LATE", "matching-key-exact-123456789")
    fallback_payment = add_payment(service, customer_id, "REMIT-UNSPECIFIED", "BANK-EARLY", "matching-key-fallback-12345")

    result = reconcile(service, customer_id, [earlier_invoice, later_invoice], [exact_payment, fallback_payment], "EXACT_REFERENCE_THEN_FIFO_V1")

    allocation_by_payment = {row["payment_id"]: row for row in result["allocations"]}
    assert allocation_by_payment[exact_payment["payment_id"]]["invoice_id"] == later_invoice["invoice_id"]
    assert allocation_by_payment[exact_payment["payment_id"]]["match_reason"] == "EXACT_REFERENCE"
    assert allocation_by_payment[exact_payment["payment_id"]]["evidence"]["policy"] == "EXACT_REFERENCE_THEN_FIFO_V1"
    assert allocation_by_payment[fallback_payment["payment_id"]]["invoice_id"] == earlier_invoice["invoice_id"]
    assert allocation_by_payment[fallback_payment["payment_id"]]["match_reason"] == "APPROVED_FIFO_FALLBACK"
    assert allocation_by_payment[fallback_payment["payment_id"]]["evidence"]["fallback_approved_by_policy"] is True


def test_exact_only_policy_does_not_apply_unreferenced_payment(tmp_path):
    service, customer_id = setup_customer_and_service(tmp_path)
    invoice = add_invoice(service, customer_id, "INV-EXACT", date(2026, 2, 1))
    payment = add_payment(service, customer_id, "BANK-RECEIPT-ONLY", "BANK-X", "matching-key-exactonly-123456")

    result = reconcile(service, customer_id, [invoice], [payment], "EXACT_REFERENCE_ONLY_V1")

    assert result["allocations"] == []
    assert any(item["code"] == "NO_REFERENCE_MATCH" for item in result["exceptions"])
    assert result["unmatched_invoice_amount"] == "100.00"
    assert result["unapplied_payment_amount"] == "100.00"


def test_conflicting_references_are_quarantined_as_ambiguous(tmp_path):
    service, customer_id = setup_customer_and_service(tmp_path)
    invoice_a = add_invoice(service, customer_id, "INV-A", date(2026, 2, 1))
    invoice_b = add_invoice(service, customer_id, "INV-B", date(2026, 3, 1))
    payment = add_payment(service, customer_id, "INV-A", "INV-B", "matching-key-ambiguous-12345")

    result = reconcile(service, customer_id, [invoice_a, invoice_b], [payment], "EXACT_REFERENCE_THEN_FIFO_V1")

    assert result["allocations"] == []
    ambiguity = next(item for item in result["exceptions"] if item["code"] == "AMBIGUOUS_PAYMENT_REFERENCE")
    assert set(ambiguity["candidate_invoice_ids"]) == {invoice_a["invoice_id"], invoice_b["invoice_id"]}
    assert result["unapplied_payment_amount"] == "100.00"
