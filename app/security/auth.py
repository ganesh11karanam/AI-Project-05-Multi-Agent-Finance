# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

import hmac
import json
import os
from dataclasses import dataclass
from typing import Mapping, Protocol

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.errors import DomainError


@dataclass(frozen=True)
class Principal:
    user_id: str
    roles: frozenset[str]


class IdentityProvider(Protocol):
    def authenticate(self, bearer_token: str) -> Principal | None: ...


class LocalBearerIdentityProvider:
    """Local learning identity provider. Store random bearer tokens outside source control."""

    def __init__(self, token_users: Mapping[str, Mapping]):
        allowed_roles = {"finance_reader", "finance_operator", "finance_approver", "finance_poster", "finance_admin"}
        configured = {}
        for token, value in token_users.items():
            if not isinstance(token, str) or len(token) < 24:
                raise ValueError("local bearer tokens must be at least 24 characters")
            user_id, roles = value.get("user_id"), value.get("roles", [])
            if not isinstance(user_id, str) or not user_id.strip() or not isinstance(roles, list):
                raise ValueError("each local user requires a non-empty user_id and a roles list")
            if any(role not in allowed_roles for role in roles):
                raise ValueError("local user contains an unknown finance role")
            configured[token] = Principal(user_id, frozenset(roles))
        self._token_users = configured

    @classmethod
    def from_environment(cls):
        raw = os.getenv("FINANCE_LOCAL_USERS", "{}")
        try:
            users = json.loads(raw)
            if not isinstance(users, dict):
                raise ValueError("must be a JSON object")
            return cls(users)
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            raise RuntimeError("FINANCE_LOCAL_USERS must map bearer tokens to user_id and roles") from exc

    def authenticate(self, bearer_token: str) -> Principal | None:
        match = None
        for configured_token, principal in self._token_users.items():
            if hmac.compare_digest(configured_token.encode("utf-8"), bearer_token.encode("utf-8")):
                match = principal
        return match


bearer_scheme = HTTPBearer(auto_error=False)


def current_principal(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> Principal:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise DomainError("AUTHENTICATION_REQUIRED", "A bearer token is required.", 401)
    principal = request.app.state.identity_provider.authenticate(credentials.credentials)
    if principal is None:
        raise DomainError("INVALID_CREDENTIALS", "The bearer token is invalid.", 401)
    return principal


def require_roles(*allowed_roles: str):
    def authorize(principal: Principal = Depends(current_principal)) -> Principal:
        if "finance_admin" not in principal.roles and not (principal.roles & set(allowed_roles)):
            raise DomainError("INSUFFICIENT_ROLE", "The authenticated user is not authorized for this operation.", 403, {"required_roles": list(allowed_roles)})
        return principal
    return authorize


READ_ROLES = ("finance_reader", "finance_operator", "finance_approver", "finance_poster")
