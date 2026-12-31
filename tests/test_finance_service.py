# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

from datetime import date
from decimal import Decimal
from uuid import UUID

import pytest
from pydantic import ValidationError

from app.api import create_app
from app.models.schemas import (
    ApprovalRequest, CustomerCreate, CustomerUpdate, InvoiceCreate, InvestigationCreate,
    PaymentCreate, ReconciliationCreate,
)


def test_money_calculation_and_customer_validation(tmp_path):
    app = create_app(str(tmp_path / "unit.db"))
    service = app.state.finance_service
    customer = service.create_customer(CustomerCreate(customer_number="C-1", legal_name="Northstar", primary_currency="USD"))
    invoice = service.create_invoice(InvoiceCreate(
        invoice_number="I-1", customer_id=UUID(customer["customer_id"]),
        issue_date=date(2026, 12, 1), due_date=date(2026, 12, 31), currency="USD",
        subtotal=Decimal("12.30"), tax_amount=Decimal("1.70"),
    ))
    assert invoice["total_amount"] == "14.00"
    assert invoice["balance_due"] == "14.00"
    assert invoice["status"] == "DRAFT"
    issued = service.issue_invoice(invoice["invoice_id"], ApprovalRequest(reason="Approved invoice", expected_version=invoice["version"]), actor="reviewer")
    assert issued["status"] == "ISSUED"
    assert issued["approval"]["approved_by"] == "reviewer"


def test_financial_amounts_require_decimal_strings_and_timezone():
    invoice_json = '{"invoice_number":"I-STRICT","customer_id":"00000000-0000-0000-0000-000000000001","issue_date":"2026-12-01","due_date":"2026-12-31","currency":"USD","subtotal":"10.00","tax_amount":"1.00"}'
    assert InvoiceCreate.model_validate_json(invoice_json).subtotal == Decimal("10.00")
    numeric_amount_json = invoice_json.replace('"10.00"', "10.00")
    with pytest.raises(ValidationError):
        InvoiceCreate.model_validate_json(numeric_amount_json)
    payment_json = '{"payment_reference":"P-STRICT","customer_id":"00000000-0000-0000-0000-000000000001","amount":"2.00","currency":"USD","received_at":"2026-12-20T14:32:00Z","method":"BANK_TRANSFER"}'
    assert PaymentCreate.model_validate_json(payment_json).amount == Decimal("2.00")
    with pytest.raises(ValidationError):
        PaymentCreate.model_validate_json(payment_json.replace("14:32:00Z", "14:32:00"))


def test_read_only_investigation_does_not_change_financial_state(tmp_path):
    app = create_app(str(tmp_path / "readonly.db"))
    service = app.state.finance_service
    customer = service.create_customer(CustomerCreate(customer_number="C-2", legal_name="Northstar", primary_currency="USD"))
    invoice = service.create_invoice(InvoiceCreate(
        invoice_number="I-2", customer_id=UUID(customer["customer_id"]),
        issue_date=date(2026, 12, 1), due_date=date(2026, 12, 31), currency="USD",
        subtotal=Decimal("80.00"), tax_amount=Decimal("0.00"),
    ))
    before = service.get_invoice(invoice["invoice_id"])
    context = service.create_investigation(InvestigationCreate(
        customer_id=UUID(customer["customer_id"]), purpose="Read only review", invoice_ids=[UUID(invoice["invoice_id"])],
    ))
    after = service.get_invoice(invoice["invoice_id"])
    assert context["status"] == "COMPLETED"
    assert before == after


def test_reconciliation_partial_payment_and_approval_posting(tmp_path):
    app = create_app(str(tmp_path / "reconciliation.db"))
    service = app.state.finance_service
    customer = service.create_customer(CustomerCreate(customer_number="C-4", legal_name="Northstar", primary_currency="USD"))
    invoice = service.create_invoice(InvoiceCreate(
        invoice_number="I-4", customer_id=UUID(customer["customer_id"]),
        issue_date=date(2026, 12, 1), due_date=date(2026, 12, 31), currency="USD",
        subtotal=Decimal("1000.00"), tax_amount=Decimal("80.00"),
    ))
    service.issue_invoice(invoice["invoice_id"], ApprovalRequest(reason="Approved invoice", expected_version=invoice["version"]), actor="reviewer")
    payment = service.create_payment(PaymentCreate(
        payment_reference="P-4", customer_id=UUID(customer["customer_id"]), amount=Decimal("600.00"),
        currency="USD", received_at="2026-12-20T14:32:00Z", method="BANK_TRANSFER",
    ), "key-4")
    investigation = service.create_investigation(InvestigationCreate(
        customer_id=UUID(customer["customer_id"]), purpose="Reconcile payment",
        invoice_ids=[UUID(invoice["invoice_id"])], payment_ids=[UUID(payment["payment_id"])],
    ))
    reconciliation = service.create_reconciliation(ReconciliationCreate(
        investigation_id=UUID(investigation["investigation_id"]), customer_id=UUID(customer["customer_id"]),
        invoice_ids=[UUID(invoice["invoice_id"])], payment_ids=[UUID(payment["payment_id"])],
        matching_policy="EXACT_REFERENCE_THEN_FIFO_V1",
    ))
    assert reconciliation["status"] == "PARTIAL"
    assert reconciliation["unmatched_invoice_amount"] == "480.00"
    assert any(item["code"] == "AMOUNT_MISMATCH" for item in reconciliation["exceptions"])
    try:
        service.post_reconciliation(reconciliation["reconciliation_id"])
    except Exception as exc:
        assert getattr(exc, "code", None) == "APPROVAL_REQUIRED"
    else:
        raise AssertionError("Posting must require human approval")
    service.approve_reconciliation(reconciliation["reconciliation_id"], ApprovalRequest(reason="Checked remittance", expected_version=reconciliation["version"]), actor="reviewer")
    service.post_reconciliation(reconciliation["reconciliation_id"])
    updated_invoice = service.get_invoice(invoice["invoice_id"])
    assert updated_invoice["amount_paid"] == "600.00"
    assert updated_invoice["balance_due"] == "480.00"


def test_overpayment_is_not_allocated_above_invoice_balance(tmp_path):
    app = create_app(str(tmp_path / "overpayment.db"))
    service = app.state.finance_service
    customer = service.create_customer(CustomerCreate(customer_number="C-5", legal_name="Northstar", primary_currency="USD"))
    invoice = service.create_invoice(InvoiceCreate(
        invoice_number="I-5", customer_id=UUID(customer["customer_id"]),
        issue_date=date(2026, 12, 1), due_date=date(2026, 12, 31), currency="USD",
        subtotal=Decimal("100.00"), tax_amount=Decimal("0.00"),
    ))
    service.issue_invoice(invoice["invoice_id"], ApprovalRequest(reason="Approved invoice", expected_version=invoice["version"]), actor="reviewer")
    payment = service.create_payment(PaymentCreate(
        payment_reference="P-5", customer_id=UUID(customer["customer_id"]), amount=Decimal("125.00"),
        currency="USD", received_at="2026-12-20T14:32:00Z", method="BANK_TRANSFER",
    ), "key-5")
    investigation = service.create_investigation(InvestigationCreate(customer_id=UUID(customer["customer_id"]), purpose="Overpayment check"))
    reconciliation = service.create_reconciliation(ReconciliationCreate(
        investigation_id=UUID(investigation["investigation_id"]), customer_id=UUID(customer["customer_id"]),
        invoice_ids=[UUID(invoice["invoice_id"])], payment_ids=[UUID(payment["payment_id"])],
        matching_policy="EXACT_REFERENCE_THEN_FIFO_V1",
    ))
    assert reconciliation["allocations"][0]["amount"] == "100.00"
    assert reconciliation["unapplied_payment_amount"] == "25.00"
    assert reconciliation["exceptions"][0]["code"] == "OVERPAYMENT"


def test_invoice_without_payment_and_inactive_customer(tmp_path):
    app = create_app(str(tmp_path / "exceptions.db"))
    service = app.state.finance_service
    customer = service.create_customer(CustomerCreate(customer_number="C-6", legal_name="Northstar", primary_currency="USD"))
    invoice = service.create_invoice(InvoiceCreate(
        invoice_number="I-6", customer_id=UUID(customer["customer_id"]),
        issue_date=date(2026, 12, 1), due_date=date(2026, 12, 31), currency="USD",
        subtotal=Decimal("55.00"), tax_amount=Decimal("0.00"),
    ))
    service.issue_invoice(invoice["invoice_id"], ApprovalRequest(reason="Approved invoice", expected_version=invoice["version"]), actor="reviewer")
    investigation = service.create_investigation(InvestigationCreate(customer_id=UUID(customer["customer_id"]), purpose="Missing payment"))
    result = service.create_reconciliation(ReconciliationCreate(
        investigation_id=UUID(investigation["investigation_id"]), customer_id=UUID(customer["customer_id"]),
        invoice_ids=[UUID(invoice["invoice_id"])], payment_ids=[],
    ))
    assert result["exceptions"][0]["code"] == "NO_PAYMENT_FOUND"
    service.update_customer(customer["customer_id"], CustomerUpdate(status="INACTIVE", expected_version=customer["version"]))
    try:
        service.create_invoice(InvoiceCreate(
            invoice_number="I-7", customer_id=UUID(customer["customer_id"]),
            issue_date=date(2026, 12, 1), due_date=date(2026, 12, 31), currency="USD",
            subtotal=Decimal("1.00"), tax_amount=Decimal("0.00"),
        ))
    except Exception as exc:
        assert getattr(exc, "code", None) == "CUSTOMER_INACTIVE"
    else:
        raise AssertionError("Inactive customer must not be used for a new invoice")


def test_openapi_documents_finance_routes(tmp_path):
    application = create_app(str(tmp_path / "openapi.db"))
    paths = application.openapi()["paths"]
    assert "/api/v1/customers" in paths
    assert "/api/v1/invoices/{invoice_id}" in paths
    assert "/api/v1/payments/{payment_id}" in paths
    assert "/api/v1/reconciliations" in paths
    assert "/api/v1/investigations" in paths
    assert "HTTPBearer" in application.openapi()["components"]["securitySchemes"]


def test_multiple_app_instances_keep_database_state_isolated(tmp_path):
    app_one = create_app(str(tmp_path / "one.db"))
    app_two = create_app(str(tmp_path / "two.db"))
    first = app_one.state.finance_service.create_customer(CustomerCreate(customer_number="APP-ONE", legal_name="First"))
    second = app_two.state.finance_service.create_customer(CustomerCreate(customer_number="APP-TWO", legal_name="Second"))
    assert app_one.state.finance_service.get_customer(first["customer_id"])["customer_number"] == "APP-ONE"
    assert app_two.state.finance_service.get_customer(second["customer_id"])["customer_number"] == "APP-TWO"
    try:
        app_one.state.finance_service.get_customer(second["customer_id"])
    except Exception as exc:
        assert getattr(exc, "code", None) == "CUSTOMER_NOT_FOUND"
    else:
        raise AssertionError("App database state must not leak across application instances")


def test_invoice_collection_decodes_approval_and_readonly_context_has_findings(tmp_path):
    app = create_app(str(tmp_path / "response-shapes.db"))
    service = app.state.finance_service
    customer = service.create_customer(CustomerCreate(customer_number="C-8", legal_name="Northstar", primary_currency="USD"))
    draft = service.create_invoice(InvoiceCreate(
        invoice_number="I-8", customer_id=UUID(customer["customer_id"]),
        issue_date=date(2026, 12, 1), due_date=date(2026, 12, 31), currency="USD",
        subtotal=Decimal("20.00"), tax_amount=Decimal("0.00"),
    ))
    issued = service.issue_invoice(draft["invoice_id"], ApprovalRequest(reason="Approved", expected_version=draft["version"]), actor="approver")
    listed = service.list_invoices(customer_id=customer["customer_id"])
    assert listed[0]["approval"] == issued["approval"]
    context = service.create_investigation(InvestigationCreate(customer_id=UUID(customer["customer_id"]), purpose="Read facts", invoice_ids=[UUID(draft["invoice_id"])]), actor="reader")
    assert context["status"] == "COMPLETED"
    assert context["initiated_by"] == "reader"
    assert any(item["type"] == "INVOICE_BALANCE" for item in context["findings"])


def test_in_memory_database_keeps_schema_across_connections():
    app = create_app(":memory:")
    customer = app.state.finance_service.create_customer(CustomerCreate(customer_number="MEM-1", legal_name="Memory"))
    assert app.state.finance_service.get_customer(customer["customer_id"])["customer_number"] == "MEM-1"
    app.state.database.close()


def test_payment_idempotency_detects_conflicting_payload(tmp_path):
    app = create_app(str(tmp_path / "payment.db"))
    service = app.state.finance_service
    customer = service.create_customer(CustomerCreate(customer_number="C-3", legal_name="Northstar", primary_currency="USD"))
    common = {"payment_reference": "P-1", "customer_id": UUID(customer["customer_id"]), "currency": "USD", "received_at": "2026-12-26T00:00:00Z", "method": "BANK_TRANSFER"}
    service.create_payment(PaymentCreate(amount=Decimal("10.00"), **common), "key-1")
    try:
        service.create_payment(PaymentCreate(amount=Decimal("11.00"), **common), "key-1")
    except Exception as exc:
        assert getattr(exc, "code", None) == "IDEMPOTENCY_CONFLICT"
    else:
        raise AssertionError("Expected a conflicting idempotency key to be rejected")


def test_duplicate_payment_reference_is_flagged_not_reapplied(tmp_path):
    app = create_app(str(tmp_path / "duplicate.db"))
    service = app.state.finance_service
    customer = service.create_customer(CustomerCreate(customer_number="C-7", legal_name="Northstar", primary_currency="USD"))
    data = {"payment_reference": "BANK-REC-7", "customer_id": UUID(customer["customer_id"]), "amount": Decimal("45.00"), "currency": "USD", "received_at": "2026-12-20T14:32:00Z", "method": "BANK_TRANSFER", "bank_reference": "BANK-7"}
    first = service.create_payment(PaymentCreate(**data), "duplicate-key-1")
    suspected = service.create_payment(PaymentCreate(**data), "duplicate-key-2")
    assert first["status"] == "RECORDED"
    assert suspected["status"] == "DUPLICATE_SUSPECTED"
    assert suspected["duplicate_of_payment_id"] == first["payment_id"]
