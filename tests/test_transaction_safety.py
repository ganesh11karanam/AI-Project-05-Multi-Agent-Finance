# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
import sqlite3
from uuid import UUID

from app.api import create_app
from app.errors import DomainError
from app.models.schemas import ApprovalRequest, CustomerCreate, InvoiceCreate, InvestigationCreate, PaymentCreate, ReconciliationCreate


def test_payment_and_audit_write_rollback_together(tmp_path):
    app = create_app(str(tmp_path / "rollback.db"))
    service = app.state.finance_service
    customer = service.create_customer(CustomerCreate(customer_number="ROLLBACK-C", legal_name="Rollback Customer"))
    connection = app.state.database.connect()
    try:
        connection.execute("CREATE TRIGGER reject_payment_audit BEFORE INSERT ON audit_events WHEN NEW.entity_type = 'PAYMENT' BEGIN SELECT RAISE(ABORT, 'forced audit failure'); END")
        connection.commit()
    finally:
        connection.close()
    payload = PaymentCreate(
        payment_reference="ROLLBACK-P", customer_id=UUID(customer["customer_id"]), amount=Decimal("10.00"),
        currency="USD", received_at="2026-12-20T00:00:00Z", method="BANK_TRANSFER",
    )
    connection = app.state.database.connect()
    try:
        payment_audit_count = connection.execute("SELECT COUNT(*) FROM audit_events WHERE entity_type = 'PAYMENT'").fetchone()[0]
    finally:
        connection.close()
    assert payment_audit_count == 0
    try:
        service.create_payment(payload, "rollback-key-1234567890123456", actor="operator")
    except sqlite3.IntegrityError as exc:
        assert "forced audit failure" in str(exc)
    else:
        raise AssertionError("Forced audit failure must abort the payment transaction")
    assert service.list_payments(customer_id=customer["customer_id"]) == []
    connection = app.state.database.connect()
    try:
        assert connection.execute("SELECT COUNT(*) FROM audit_events WHERE entity_type = 'PAYMENT'").fetchone()[0] == 0
    finally:
        connection.close()


def test_two_approved_reconciliations_cannot_spend_same_payment_twice(tmp_path):
    app = create_app(str(tmp_path / "recon-race.db"))
    service = app.state.finance_service
    customer = service.create_customer(CustomerCreate(customer_number="RACE-C", legal_name="Race Customer"), actor="operator")
    invoice = service.create_invoice(InvoiceCreate(
        invoice_number="RACE-INV", customer_id=UUID(customer["customer_id"]), issue_date=date(2026, 1, 1),
        due_date=date(2026, 2, 1), currency="USD", subtotal=Decimal("100.00"), tax_amount=Decimal("0.00"),
    ), actor="operator")
    service.issue_invoice(invoice["invoice_id"], ApprovalRequest(reason="Invoice approved", expected_version=invoice["version"]), actor="approver")
    payment = service.create_payment(PaymentCreate(
        payment_reference="RACE-INV", customer_id=UUID(customer["customer_id"]), amount=Decimal("100.00"),
        currency="USD", received_at="2026-01-15T00:00:00Z", method="BANK_TRANSFER",
    ), "race-payment-key-12345678901234", actor="operator")

    reconciliation_ids = []
    for case in range(2):
        context = service.create_investigation(InvestigationCreate(customer_id=UUID(customer["customer_id"]), purpose=f"Race case {case}"), actor="operator")
        rec = service.create_reconciliation(ReconciliationCreate(
            investigation_id=UUID(context["investigation_id"]), customer_id=UUID(customer["customer_id"]),
            invoice_ids=[UUID(invoice["invoice_id"])], payment_ids=[UUID(payment["payment_id"])],
        ), actor="operator")
        service.approve_reconciliation(rec["reconciliation_id"], ApprovalRequest(reason="Reviewed", expected_version=rec["version"]), actor="approver")
        reconciliation_ids.append(rec["reconciliation_id"])

    def post(rec_id):
        try:
            return service.post_reconciliation(rec_id, actor="poster")
        except DomainError as exc:
            return exc

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(post, reconciliation_ids))
    assert sum(not isinstance(item, DomainError) for item in results) == 1
    errors = [item for item in results if isinstance(item, DomainError)]
    assert len(errors) == 1
    assert errors[0].code in {"PAYMENT_OVERALLOCATED", "INVOICE_OVERALLOCATED"}
    updated_invoice = service.get_invoice(invoice["invoice_id"])
    assert updated_invoice["amount_paid"] == "100.00"
    assert updated_invoice["balance_due"] == "0.00"
