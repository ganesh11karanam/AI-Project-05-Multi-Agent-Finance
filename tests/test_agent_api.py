# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

import os
from datetime import date
from decimal import Decimal
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient

from app.api import create_app
from app.models.agent_contracts import InvestigationStatus
from app.models.schemas import CustomerCreate, InvoiceCreate
from app.orchestration.agent_orchestrator import AgentOrchestrator
from app.orchestration.investigation_manager import InvestigationManager
from app.security.auth import LocalBearerIdentityProvider
from app.tools.finance_backend_client import FinanceBackendClient


pytestmark = pytest.mark.skipif(
    os.getenv("FINANCE_RUN_HTTP_TESTS") != "1",
    reason="HTTP TestClient requires a working asyncio runtime; opt in with FINANCE_RUN_HTTP_TESTS=1",
)

READER_TOKEN = "agent-api-reader-token-1234567890"
OPERATOR_TOKEN = "agent-api-operator-token-123456789"
NO_ROLE_TOKEN = "agent-api-no-role-token-123456789"


class StubInvestigationService:
    def __init__(self):
        self.call = None

    def investigate(self, request, bearer_token):
        self.call = (request, bearer_token)
        return InvestigationManager().create_investigation(original_request=request.request, customer_identifier=request.customer_identifier)


class InProcessBackendSession:
    """Adapt requests-style GET calls to the in-process backend TestClient."""

    def __init__(self, client):
        self.client = client
        self.paths = []

    def get(self, url, params=None, headers=None, timeout=None):
        path = urlsplit(url).path
        self.paths.append(path)
        return self.client.get(path, params=params, headers=headers)


def test_agent_investigation_endpoint_requires_read_role_and_forwards_identity(tmp_path):
    service = StubInvestigationService()
    provider = LocalBearerIdentityProvider({
        READER_TOKEN: {"user_id": "reader.agent", "roles": ["finance_reader"]},
        OPERATOR_TOKEN: {"user_id": "operator.agent", "roles": ["finance_operator", "finance_reader"]},
        NO_ROLE_TOKEN: {"user_id": "blocked.agent", "roles": []},
    })
    app = create_app(str(tmp_path / "agent-api.db"), provider, service)

    with TestClient(app) as client:
        assert client.post("/api/v1/agent/investigations", json={"request": "Investigate C1001."}).status_code == 401
        invalid = client.post("/api/v1/agent/investigations", headers={"Authorization": "Bearer invalid-token-value-123456"}, json={"request": "Investigate C1001."})
        assert invalid.status_code == 401
        forbidden = client.post("/api/v1/agent/investigations", headers={"Authorization": f"Bearer {NO_ROLE_TOKEN}"}, json={"request": "Investigate C1001."})
        assert forbidden.status_code == 403

        response = client.post(
            "/api/v1/agent/investigations",
            headers={"Authorization": f"Bearer {READER_TOKEN}"},
            json={"request": "Investigate customer C1001.", "customer_identifier": "C1001"},
        )
        assert response.status_code == 201
        assert response.json()["status"] == InvestigationStatus.CREATED.value
        assert set(response.json()["agent_executions"]) == {"SUPERVISOR", "CUSTOMER", "INVOICE", "PAYMENT", "RECONCILIATION"}
        assert service.call[1] == READER_TOKEN
        assert service.call[0].customer_identifier == "C1001"
        assert READER_TOKEN not in response.text

        malformed = client.post(
            "/api/v1/agent/investigations",
            headers={"Authorization": f"Bearer {OPERATOR_TOKEN}"},
            json={"request": ""},
        )
        assert malformed.status_code == 422


def test_agents_integrate_with_existing_backend_through_authenticated_http_reads(tmp_path):
    provider = LocalBearerIdentityProvider({
        READER_TOKEN: {"user_id": "reader.agent", "roles": ["finance_reader"]},
        OPERATOR_TOKEN: {"user_id": "operator.agent", "roles": ["finance_operator", "finance_reader"]},
    })
    app = create_app(str(tmp_path / "agent-backend-integration.db"), provider)

    class Plan:
        @staticmethod
        def propose_plan(request):
            return {"objective": "Review account records", "customer_identifier": "C1001"}

    with TestClient(app) as backend_client:
        customer = app.state.finance_service.create_customer(CustomerCreate(
            customer_number="C1001", legal_name="Integration Customer", primary_currency="INR",
        ))
        app.state.finance_service.create_invoice(InvoiceCreate(
            invoice_number="INV-C1001", customer_id=customer["customer_id"],
            issue_date=date(2026, 12, 1), due_date=date(2026, 12, 31), currency="INR",
            subtotal=Decimal("50000.00"), tax_amount=Decimal("0.00"),
        ))
        session = InProcessBackendSession(backend_client)
        backend = FinanceBackendClient("http://finance.local", READER_TOKEN, session=session)
        result = AgentOrchestrator(backend, planner=Plan()).investigate("Investigate customer C1001.")

    assert result.status.value == "COMPLETED"
    assert result.agent_executions["INVOICE"].data["invoices"][0]["balance_due"] == "50000.00"
    assert session.paths == [
        "/api/v1/customers", "/api/v1/invoices", "/api/v1/payments", "/api/v1/reconciliations",
    ]
