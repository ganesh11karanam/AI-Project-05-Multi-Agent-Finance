# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from uuid import UUID

import pytest

from app.api import create_app
from app.errors import DomainError
from app.models.schemas import CustomerCreate, PaymentCreate
from app.services.finance_service import FinanceService


def make_service(tmp_path):
    app = create_app(str(tmp_path / "payments.db"))
    service = app.state.finance_service
    customer = service.create_customer(CustomerCreate(customer_number="PAY-C", legal_name="Payment Customer"))
    return service, UUID(customer["customer_id"])


def payment(customer_id, amount="25.00", reference="BANK-REF", bank_reference="BANK-REF-1"):
    return PaymentCreate(
        payment_reference=reference,
        customer_id=customer_id,
        amount=Decimal(amount),
        currency="USD",
        received_at="2026-12-20T14:32:00+00:00",
        method="BANK_TRANSFER",
        bank_reference=bank_reference,
    )


def test_concurrent_identical_idempotent_requests_return_one_payment(tmp_path):
    service, customer_id = make_service(tmp_path)
    payload = payment(customer_id)
    with ThreadPoolExecutor(max_workers=8) as pool:
        responses = list(pool.map(lambda _: service.create_payment(payload, "same-key-12345678901234567890"), range(16)))
    assert len({row["payment_id"] for row in responses}) == 1
    assert len(service.list_payments(customer_id=str(customer_id))) == 1


def test_concurrent_different_payloads_with_same_key_conflict(tmp_path):
    service, customer_id = make_service(tmp_path)
    payloads = [payment(customer_id, amount="25.00"), payment(customer_id, amount="26.00")]

    def submit(payload):
        try:
            return service.create_payment(payload, "conflict-key-123456789012345678")
        except DomainError as exc:
            return exc

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(submit, payloads))
    assert sum(not isinstance(item, DomainError) for item in responses) == 1
    errors = [item for item in responses if isinstance(item, DomainError)]
    assert len(errors) == 1
    assert errors[0].code == "IDEMPOTENCY_CONFLICT"
    assert len(service.list_payments(customer_id=str(customer_id))) == 1


def test_concurrent_duplicate_bank_reference_is_flagged(tmp_path):
    service, customer_id = make_service(tmp_path)
    payloads = [payment(customer_id, reference=f"RECEIPT-{index}") for index in range(2)]

    def submit(item):
        key = f"duplicate-key-{item.payment_reference}-123456789"
        return service.create_payment(item, key)

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(submit, payloads))
    assert sorted(row["status"] for row in responses) == ["DUPLICATE_SUSPECTED", "RECORDED"]
    assert len(service.list_payments(customer_id=str(customer_id))) == 2


def test_existing_reference_with_different_amount_returns_conflict(tmp_path):
    service, customer_id = make_service(tmp_path)
    service.create_payment(payment(customer_id, amount="25.00", reference="RECEIPT-A", bank_reference="BANK-SAME"), "ref-conflict-first-123456789")
    with pytest.raises(DomainError) as error:
        service.create_payment(payment(customer_id, amount="26.00", reference="RECEIPT-B", bank_reference="BANK-SAME"), "ref-conflict-second-123456")
    assert error.value.code == "PAYMENT_REFERENCE_CONFLICT"
    assert len(service.list_payments(customer_id=str(customer_id))) == 1
