# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

"""Authenticated REST client for the existing finance backend read APIs."""

from typing import Any, Type
from urllib.parse import urljoin
from uuid import UUID

import requests
from pydantic import BaseModel, ValidationError

from app.models.agent_contracts import AgentError, AgentErrorCategory
from app.models.schemas import CustomerResponse, InvoiceResponse, PaymentResponse, ReconciliationResponse


class FinanceBackendError(RuntimeError):
    def __init__(self, error: AgentError, status_code: int | None = None):
        super().__init__(error.message)
        self.error = error
        self.status_code = status_code


class FinanceBackendClient:
    """Thin REST boundary; callers supply the caller's existing bearer token."""

    def __init__(self, base_url: str, bearer_token: str, timeout_seconds: float = 5.0, session=None):
        if not base_url:
            raise ValueError("finance backend base URL is required")
        if not bearer_token:
            raise ValueError("an authenticated bearer token is required")
        self.base_url = base_url.rstrip("/") + "/"
        self.bearer_token = bearer_token
        self.timeout_seconds = timeout_seconds
        self.session = session or requests.Session()

    def _request(self, path: str, params: dict[str, Any] | None = None):
        url = urljoin(self.base_url, path.lstrip("/"))
        try:
            response = self.session.get(
                url,
                params=params,
                headers={"Authorization": f"Bearer {self.bearer_token}", "Accept": "application/json"},
                timeout=self.timeout_seconds,
            )
        except requests.Timeout as exc:
            raise FinanceBackendError(AgentError(category=AgentErrorCategory.TECHNICAL, code="BACKEND_TIMEOUT", message="Finance backend request timed out.", retryable=True)) from exc
        except requests.ConnectionError as exc:
            raise FinanceBackendError(AgentError(category=AgentErrorCategory.TECHNICAL, code="BACKEND_UNAVAILABLE", message="Finance backend is unavailable.", retryable=True)) from exc
        except requests.RequestException as exc:
            raise FinanceBackendError(AgentError(category=AgentErrorCategory.TECHNICAL, code="BACKEND_REQUEST_FAILED", message="Finance backend request failed.", details={"type": type(exc).__name__}, retryable=True)) from exc

        if response.status_code >= 400:
            try:
                payload = response.json()
            except ValueError:
                payload = {}
            error_payload = payload.get("error", {}) if isinstance(payload, dict) else {}
            status_code = response.status_code
            category = (
                AgentErrorCategory.AUTHORIZATION if status_code in {401, 403}
                else AgentErrorCategory.VALIDATION if status_code == 422
                else AgentErrorCategory.BUSINESS if status_code in {400, 404, 409}
                else AgentErrorCategory.TECHNICAL
            )
            raise FinanceBackendError(AgentError(
                category=category,
                code=str(error_payload.get("code", f"BACKEND_HTTP_{status_code}")),
                message=str(error_payload.get("message", "Finance backend returned an error.")),
                details=error_payload.get("details", {}) if isinstance(error_payload.get("details", {}), dict) else {},
                retryable=status_code >= 500,
            ), status_code)

        try:
            return response.json()
        except ValueError as exc:
            raise FinanceBackendError(AgentError(category=AgentErrorCategory.TECHNICAL, code="BACKEND_INVALID_JSON", message="Finance backend returned invalid JSON.")) from exc

    @staticmethod
    def _validate(payload: Any, model: Type[BaseModel], collection: bool = False):
        try:
            if collection:
                if not isinstance(payload, list):
                    raise TypeError("expected a JSON array")
                return [model.model_validate(item).model_dump(mode="json") for item in payload]
            return model.model_validate(payload).model_dump(mode="json")
        except (ValidationError, TypeError, ValueError) as exc:
            raise FinanceBackendError(AgentError(
                category=AgentErrorCategory.TECHNICAL,
                code="BACKEND_SCHEMA_MISMATCH",
                message="Finance backend response did not match the expected schema.",
                details={"model": model.__name__},
            )) from exc

    def get_customer(self, customer_id: str):
        return self._validate(self._request(f"/api/v1/customers/{customer_id}"), CustomerResponse)

    def find_customer(self, identifier: str):
        try:
            UUID(identifier)
        except (ValueError, TypeError, AttributeError):
            pass
        else:
            return self.get_customer(identifier)
        offset = 0
        while True:
            rows = self._validate(self._request("/api/v1/customers", {"limit": 500, "offset": offset}), CustomerResponse, collection=True)
            match = next((row for row in rows if row["customer_number"].casefold() == identifier.casefold()), None)
            if match:
                return match
            if len(rows) < 500:
                break
            offset += len(rows)
        raise FinanceBackendError(AgentError(category=AgentErrorCategory.BUSINESS, code="CUSTOMER_NOT_FOUND", message="Customer was not found.", details={"customer_identifier": identifier}), 404)

    def _list_all(self, path: str, model: Type[BaseModel], customer_id: str):
        offset = 0
        items = []
        while True:
            payload = self._request(path, {"customer_id": customer_id, "limit": 500, "offset": offset})
            page = self._validate(payload, model, collection=True)
            items.extend(page)
            if len(page) < 500:
                return items
            offset += len(page)

    def list_invoices(self, customer_id: str):
        return self._list_all("/api/v1/invoices", InvoiceResponse, customer_id)

    def list_payments(self, customer_id: str):
        return self._list_all("/api/v1/payments", PaymentResponse, customer_id)

    def list_reconciliations(self, customer_id: str):
        return self._list_all("/api/v1/reconciliations", ReconciliationResponse, customer_id)
