# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

"""Authenticated, read-only natural-language investigation API."""

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.models.agent_contracts import InvestigationContext, InvestigationRequest
from app.security.auth import READ_ROLES, Principal, require_roles
from app.services.investigation_service import InvestigationService


router = APIRouter()
bearer_scheme = HTTPBearer(auto_error=False)


def get_investigation_service(request: Request) -> InvestigationService:
    return request.app.state.investigation_service


@router.post("/investigations", response_model=InvestigationContext, status_code=status.HTTP_201_CREATED)
def run_investigation(
    payload: InvestigationRequest,
    response: Response,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    principal: Principal = Depends(require_roles(*READ_ROLES)),
    service: InvestigationService = Depends(get_investigation_service),
):
    # The incoming credential is forwarded only to the configured backend REST
    # adapter, preserving that user's read permissions and audit identity.
    if credentials is None:
        # require_roles already rejects this; retained as a defensive boundary.
        response.status_code = status.HTTP_401_UNAUTHORIZED
        return {"detail": "Bearer credentials are required."}
    return service.investigate(payload, credentials.credentials)
