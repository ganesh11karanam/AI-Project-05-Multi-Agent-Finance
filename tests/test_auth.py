# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

import pytest
from pydantic import ValidationError

from app.errors import DomainError
from app.models.schemas import ApprovalRequest
from app.security.auth import LocalBearerIdentityProvider, Principal, require_roles


def test_local_bearer_identity_and_invalid_token():
    provider = LocalBearerIdentityProvider({
        "operator-local-token-1234567890": {"user_id": "operator.alex", "roles": ["finance_operator"]},
    })
    assert provider.authenticate("operator-local-token-1234567890").user_id == "operator.alex"
    assert provider.authenticate("wrong-local-token-123456789") is None


def test_reader_cannot_approve_or_post_protected_financial_actions():
    reader = Principal("reader.sam", frozenset({"finance_reader"}))
    for role in ("finance_approver", "finance_poster"):
        authorize = require_roles(role)
        with pytest.raises(DomainError) as error:
            authorize(reader)
        assert error.value.status_code == 403
        assert error.value.code == "INSUFFICIENT_ROLE"


def test_operator_cannot_issue_invoice_or_approve_reconciliation():
    operator = Principal("operator.alex", frozenset({"finance_operator"}))
    for role in ("finance_approver", "finance_poster"):
        with pytest.raises(DomainError) as error:
            require_roles(role)(operator)
        assert error.value.status_code == 403


def test_approval_payload_cannot_supply_approver_identity():
    with pytest.raises(ValidationError):
        ApprovalRequest(reason="Approve", expected_version=1, approved_by="forged-user")
