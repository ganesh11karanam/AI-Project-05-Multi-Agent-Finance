# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

"""Small native Python interface shared by all investigation agents."""

from typing import Protocol

from app.models.agent_contracts import AgentResponse, InvestigationContext


class InvestigationAgent(Protocol):
    name: str

    def execute(self, context: InvestigationContext) -> AgentResponse: ...
