# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

from unittest.mock import Mock

import pytest
import requests

from app.models.agent_contracts import AgentErrorCategory
from app.models.schemas import CustomerResponse
from app.tools.finance_backend_client import FinanceBackendClient, FinanceBackendError


class FakeResponse:
    def __init__(self, status_code=200, payload=None, invalid_json=False):
        self.status_code = status_code
        self.payload = payload
        self.invalid_json = invalid_json

    def json(self):
        if self.invalid_json:
            raise ValueError("invalid json")
        return self.payload


def test_client_uses_bearer_auth_timeout_and_validates_public_customer_schema():
    payload = {
        "customer_id": "e970dd1a-63b3-4c21-a9e7-7451c15266cf", "customer_number": "C1001",
        "legal_name": "Example Ltd", "display_name": None, "status": "ACTIVE",
        "primary_currency": "INR", "payment_terms_days": 30, "billing_email": None,
        "external_references": {}, "created_at": "2026-12-01T00:00:00Z",
        "updated_at": "2026-12-01T00:00:00Z", "version": 1,
    }
    session = Mock()
    session.get.return_value = FakeResponse(payload=payload)
    client = FinanceBackendClient("http://finance.local", "opaque-bearer-token", timeout_seconds=1.25, session=session)

    customer = client.get_customer(payload["customer_id"])

    assert customer["customer_number"] == "C1001"
    kwargs = session.get.call_args.kwargs
    assert kwargs["headers"]["Authorization"] == "Bearer opaque-bearer-token"
    assert kwargs["timeout"] == 1.25


@pytest.mark.parametrize(
    "status_code,category",
    [
        (400, AgentErrorCategory.BUSINESS),
        (401, AgentErrorCategory.AUTHORIZATION),
        (403, AgentErrorCategory.AUTHORIZATION),
        (404, AgentErrorCategory.BUSINESS),
        (409, AgentErrorCategory.BUSINESS),
        (422, AgentErrorCategory.VALIDATION),
        (500, AgentErrorCategory.TECHNICAL),
    ],
)
def test_client_maps_http_errors_to_structured_categories(status_code, category):
    session = Mock()
    session.get.return_value = FakeResponse(status_code, {"error": {"code": "BACKEND_ERROR", "message": "Request rejected."}})
    client = FinanceBackendClient("http://finance.local", "token", session=session)

    with pytest.raises(FinanceBackendError) as caught:
        client._request("/api/v1/customers")

    assert caught.value.status_code == status_code
    assert caught.value.error.category == category
    assert caught.value.error.code == "BACKEND_ERROR"


def test_client_handles_timeout_connection_invalid_json_and_schema_mismatch():
    session = Mock()
    client = FinanceBackendClient("http://finance.local", "token", session=session)

    session.get.side_effect = requests.Timeout()
    with pytest.raises(FinanceBackendError) as timeout:
        client._request("/api/v1/customers")
    assert timeout.value.error.code == "BACKEND_TIMEOUT"

    session.get.side_effect = requests.ConnectionError()
    with pytest.raises(FinanceBackendError) as unavailable:
        client._request("/api/v1/customers")
    assert unavailable.value.error.code == "BACKEND_UNAVAILABLE"

    session.get.side_effect = None
    session.get.return_value = FakeResponse(invalid_json=True)
    with pytest.raises(FinanceBackendError) as invalid_json:
        client._request("/api/v1/customers")
    assert invalid_json.value.error.code == "BACKEND_INVALID_JSON"

    with pytest.raises(FinanceBackendError) as bad_schema:
        client._validate({"surprise": True}, CustomerResponse)
    assert bad_schema.value.error.code == "BACKEND_SCHEMA_MISMATCH"
