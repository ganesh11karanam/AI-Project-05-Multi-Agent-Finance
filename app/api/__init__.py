# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

from fastapi import FastAPI

from app.api.routes import router
from app.api.agent_routes import router as agent_router
from app.database import Database
from app.errors import register_exception_handlers
from app.logging_config import configure_logging
from app.security.auth import IdentityProvider, LocalBearerIdentityProvider
from app.repositories.finance_repository import FinanceRepository
from app.services.finance_service import FinanceService
from app.services.investigation_service import InvestigationService


def create_app(database_path=None, identity_provider: IdentityProvider | None = None, investigation_service: InvestigationService | None = None) -> FastAPI:
    configure_logging()
    database = Database(database_path)
    application = FastAPI(
        title="Enterprise Finance Backend",
        description="Finance business APIs with deterministic reconciliation.",
        version="1.0.0",
    )
    application.state.identity_provider = identity_provider or LocalBearerIdentityProvider.from_environment()
    application.state.database = database
    application.state.finance_service = FinanceService(FinanceRepository(database))
    application.state.investigation_service = investigation_service or InvestigationService()
    register_exception_handlers(application)
    application.include_router(router, prefix="/api/v1")
    application.include_router(agent_router, prefix="/api/v1/agent", tags=["agent investigations"])

    @application.get("/", tags=["system"])
    def root():
        return {"application": "Enterprise Finance Backend", "status": "running", "version": "1.0.0"}

    @application.get("/health", tags=["system"])
    def health():
        return {"status": "healthy", "service": "finance-backend"}

    return application


