# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

"""HTTP tests can be enabled where Python's asyncio runtime is functional.

Set FINANCE_RUN_HTTP_TESTS=1 to run these in-process TestClient tests. They do not
start a network listener. The managed Python 3.10 runtime used for this task
currently blocks even on asyncio.run(asyncio.sleep(0)), so these are skipped by
default here rather than leaving the full test command hung.
"""

import os

import pytest
from fastapi.testclient import TestClient

from app.api import create_app
from app.models.schemas import PaymentResponse
from app.security.auth import LocalBearerIdentityProvider


pytestmark = pytest.mark.skipif(
    os.getenv("FINANCE_RUN_HTTP_TESTS") != "1",
    reason="HTTP TestClient requires a working asyncio runtime; opt in with FINANCE_RUN_HTTP_TESTS=1",
)

TOKENS = {
    "operator-local-token-1234567890": {"user_id": "operator.alex", "roles": ["finance_operator", "finance_reader"]},
    "approver-local-token-123456789": {"user_id": "approver.jo", "roles": ["finance_approver", "finance_reader"]},
    "poster-local-token-1234567890": {"user_id": "poster.lee", "roles": ["finance_poster", "finance_reader"]},
    "reader-local-token-1234567890": {"user_id": "reader.sam", "roles": ["finance_reader"]},
}


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_http_authentication_and_role_denials(tmp_path):
    app = create_app(str(tmp_path / "http-auth.db"), LocalBearerIdentityProvider(TOKENS))
    with TestClient(app) as client:
        assert client.get("/api/v1/customers").status_code == 401
        assert client.get("/api/v1/customers", headers=auth("not-a-valid-local-token-123456")).status_code == 401
        body = {"customer_number": "HTTP-C", "legal_name": "HTTP Customer", "primary_currency": "USD"}
        assert client.post("/api/v1/customers", json=body, headers=auth("reader-local-token-1234567890")).status_code == 403
        assert client.post("/api/v1/customers", json=body, headers=auth("operator-local-token-1234567890")).status_code == 201


def test_http_invoice_issue_reconciliation_approval_and_posting(tmp_path):
    app = create_app(str(tmp_path / "http-workflow.db"), LocalBearerIdentityProvider(TOKENS))
    with TestClient(app) as client:
        operator = auth("operator-local-token-1234567890")
        approver = auth("approver-local-token-123456789")
        poster = auth("poster-local-token-1234567890")
        customer_response = client.post("/api/v1/customers", json={"customer_number": "HTTP-FLOW", "legal_name": "HTTP Flow Ltd", "primary_currency": "USD"}, headers=operator)
        assert customer_response.status_code == 201
        customer_id = customer_response.json()["customer_id"]
        invoice_response = client.post("/api/v1/invoices", json={
            "invoice_number": "HTTP-INV-1", "customer_id": customer_id, "issue_date": "2026-12-01",
            "due_date": "2026-12-31", "currency": "USD", "subtotal": "75.00", "tax_amount": "0.00",
        }, headers=operator)
        assert invoice_response.status_code == 201
        invoice = invoice_response.json()
        assert invoice["status"] == "DRAFT"
        assert client.post(f"/api/v1/invoices/{invoice['invoice_id']}/issue", json={"reason": "Reviewed", "expected_version": 1}, headers=operator).status_code == 403
        forged = client.post(f"/api/v1/invoices/{invoice['invoice_id']}/issue", json={"reason": "Reviewed", "expected_version": 1, "approved_by": "somebody-else"}, headers=approver)
        assert forged.status_code == 422
        issued = client.post(f"/api/v1/invoices/{invoice['invoice_id']}/issue", json={"reason": "Reviewed", "expected_version": 1}, headers=approver)
        assert issued.status_code == 200
        invoice_list = client.get("/api/v1/invoices", headers=operator)
        assert invoice_list.status_code == 200
        assert invoice_list.json()[0]["approval"]["approved_by"] == "approver.jo"

        payment = client.post("/api/v1/payments", headers={**operator, "Idempotency-Key": "http-payment-key-123456789012"}, json={
            "payment_reference": "HTTP-INV-1", "customer_id": customer_id, "amount": "75.00", "currency": "USD",
            "received_at": "2026-12-20T00:00:00Z", "method": "BANK_TRANSFER",
        })
        assert payment.status_code == 201
        investigation = client.post("/api/v1/investigations", headers=operator, json={
            "customer_id": customer_id, "purpose": "HTTP integration check",
            "invoice_ids": [invoice["invoice_id"]], "payment_ids": [payment.json()["payment_id"]],
        })
        assert investigation.status_code == 201
        assert investigation.json()["status"] == "COMPLETED"
        reconciliation = client.post("/api/v1/reconciliations", headers=operator, json={
            "investigation_id": investigation.json()["investigation_id"], "customer_id": customer_id,
            "invoice_ids": [invoice["invoice_id"]], "payment_ids": [payment.json()["payment_id"]],
        })
        assert reconciliation.status_code == 201
        reconciliation_id = reconciliation.json()["reconciliation_id"]
        approval_body = {"reason": "Remittance confirmed", "expected_version": 1}
        assert client.post(f"/api/v1/reconciliations/{reconciliation_id}/approve", json=approval_body, headers=operator).status_code == 403
        assert client.post(f"/api/v1/reconciliations/{reconciliation_id}/approve", json=approval_body, headers=approver).status_code == 200
        assert client.post(f"/api/v1/reconciliations/{reconciliation_id}/post", headers=approver).status_code == 403
        assert client.post(f"/api/v1/reconciliations/{reconciliation_id}/post", headers=poster).status_code == 200
        audit = app.state.finance_service.repository.many("SELECT actor FROM audit_events WHERE entity_type = 'RECONCILIATION' AND action IN ('APPROVED','POSTED') ORDER BY action")
        assert {row["actor"] for row in audit} == {"approver.jo", "poster.lee"}


def test_http_payment_public_response_idempotency_and_duplicate_detection(tmp_path):
    app = create_app(str(tmp_path / "http-payments.db"), LocalBearerIdentityProvider(TOKENS))
    operator = auth("operator-local-token-1234567890")
    idempotency_key = "http-payment-key-123456789012"
    payment_body = {
        "payment_reference": "HTTP-PAY-1", "amount": "75.00", "currency": "USD",
        "received_at": "2026-12-20T00:00:00Z", "method": "BANK_TRANSFER",
        "bank_reference": "HTTP-BANK-1",
    }

    with TestClient(app) as client:
        customer = client.post("/api/v1/customers", json={
            "customer_number": "HTTP-PAY-C", "legal_name": "HTTP Payment Customer",
            "primary_currency": "USD",
        }, headers=operator)
        assert customer.status_code == 201
        customer_id = customer.json()["customer_id"]
        payment_body["customer_id"] = customer_id

        created = client.post("/api/v1/payments", headers={
            **operator, "Idempotency-Key": idempotency_key,
        }, json=payment_body)
        assert created.status_code == 201
        public_fields = set(PaymentResponse.model_fields)
        assert set(created.json()) == public_fields
        assert PaymentResponse.model_validate(created.json()).payment_reference == "HTTP-PAY-1"
        assert "idempotency_key" not in created.json()
        assert "request_fingerprint" not in created.json()

        payment_id = created.json()["payment_id"]
        retrieved = client.get(f"/api/v1/payments/{payment_id}", headers=operator)
        assert retrieved.status_code == 200
        assert retrieved.json() == created.json()
        assert set(retrieved.json()) == public_fields
        assert "idempotency_key" not in retrieved.json()
        assert "request_fingerprint" not in retrieved.json()

        listed = client.get("/api/v1/payments", headers=operator)
        assert listed.status_code == 200
        assert len(listed.json()) == 1
        assert listed.json()[0] == created.json()
        assert set(listed.json()[0]) == public_fields
        assert "idempotency_key" not in listed.json()[0]
        assert "request_fingerprint" not in listed.json()[0]

        retry = client.post("/api/v1/payments", headers={
            **operator, "Idempotency-Key": idempotency_key,
        }, json=payment_body)
        assert retry.status_code == 201
        assert retry.json() == created.json()
        assert "idempotency_key" not in retry.json()
        assert "request_fingerprint" not in retry.json()

        conflicting_body = {**payment_body, "amount": "76.00"}
        conflict = client.post("/api/v1/payments", headers={
            **operator, "Idempotency-Key": idempotency_key,
        }, json=conflicting_body)
        assert conflict.status_code == 409
        assert conflict.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"

        duplicate_body = {
            **payment_body, "payment_reference": "HTTP-PAY-2",
        }
        duplicate = client.post("/api/v1/payments", headers={
            **operator, "Idempotency-Key": "http-payment-key-duplicate-2",
        }, json=duplicate_body)
        assert duplicate.status_code == 201
        assert duplicate.json()["status"] == "DUPLICATE_SUSPECTED"
        assert duplicate.json()["duplicate_of_payment_id"] == payment_id
        assert "idempotency_key" not in duplicate.json()
        assert "request_fingerprint" not in duplicate.json()
