# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

"""Application service that builds a read-only, per-request agent workflow."""

import os

from app.orchestration.agent_orchestrator import AgentOrchestrator
from app.services.llm_service import OllamaPlanner
from app.tools.finance_backend_client import FinanceBackendClient


class InvestigationService:
    def __init__(self, backend_url=None, planner=None, timeout_seconds=5.0):
        self.backend_url = backend_url or os.getenv("FINANCE_BACKEND_URL", "http://127.0.0.1:8000")
        self.planner = planner
        self.timeout_seconds = timeout_seconds

    def investigate(self, request, bearer_token: str):
        backend = FinanceBackendClient(self.backend_url, bearer_token, timeout_seconds=self.timeout_seconds)
        planner = self.planner if self.planner is not None else OllamaPlanner()
        return AgentOrchestrator(backend=backend, planner=planner).investigate(
            request.request,
            customer_identifier=request.customer_identifier,
        )
