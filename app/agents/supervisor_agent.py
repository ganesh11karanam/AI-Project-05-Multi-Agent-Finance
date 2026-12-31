# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

"""Supervisor planning and report consolidation without financial calculations."""

import re
from time import perf_counter

from app.agents.common import response_for
from app.models.agent_contracts import (
    AgentError,
    AgentErrorCategory,
    AgentExecutionStatus,
    InvestigationPlan,
    InvestigationReport,
)
from app.services.llm_service import LLMUnavailable


CUSTOMER_PATTERN = re.compile(r"\b[A-Z]{1,12}[0-9]{3,}\b", re.IGNORECASE)
WORKER_AGENTS = ["CUSTOMER", "INVOICE", "PAYMENT", "RECONCILIATION"]


class SupervisorAgent:
    name = "SUPERVISOR"

    def __init__(self, planner=None):
        self.planner = planner

    def create_plan(self, context):
        started = perf_counter()
        text = context.original_request or ""
        identifier = context.customer_identifier
        objective = "Investigate customer account status, invoices, payments, and reconciliation records."
        warnings = []

        if self.planner is not None:
            try:
                proposed = self.planner.propose_plan(text)
                candidate = proposed.get("customer_identifier")
                if candidate and str(candidate).casefold() in text.casefold():
                    identifier = identifier or str(candidate)
                if proposed.get("objective"):
                    objective = str(proposed["objective"])[:1000]
            except LLMUnavailable as exc:
                warnings.append(AgentError(
                    category=AgentErrorCategory.TECHNICAL,
                    code="OLLAMA_UNAVAILABLE",
                    message="Ollama planning was unavailable; deterministic request parsing was used.",
                    details={"reason": str(exc)},
                    retryable=True,
                ))

        if not identifier:
            match = CUSTOMER_PATTERN.search(text)
            identifier = match.group(0) if match else None
        if not identifier:
            return None, response_for(
                context, self.name, AgentExecutionStatus.FAILED, started,
                errors=warnings + [AgentError(
                    category=AgentErrorCategory.VALIDATION,
                    code="CUSTOMER_IDENTIFIER_REQUIRED",
                    message="Specify a customer identifier, for example C1001.",
                )],
            )

        plan = InvestigationPlan(
            objective=objective,
            customer_identifier=identifier,
            planned_agents=WORKER_AGENTS,
            mandatory_agents=["CUSTOMER", "INVOICE", "PAYMENT", "RECONCILIATION"],
            rationale="The agents make read-only calls to authoritative finance backend APIs.",
        )
        findings = [f"Planned a read-only investigation for customer identifier {identifier}."]
        if warnings:
            findings.append("LLM assistance was unavailable; the investigation proceeded with deterministic planning.")
        response = response_for(
            context, self.name, AgentExecutionStatus.COMPLETED, started,
            data={"plan": plan.model_dump(mode="json")}, findings=findings, errors=warnings,
        )
        return plan, response

    @staticmethod
    def create_report(context) -> InvestigationReport:
        findings = []
        errors = []
        source_count = 0
        for name, result in context.agent_executions.items():
            if name == "SUPERVISOR":
                continue
            findings.extend(result.findings)
            errors.extend(result.errors)
            source_count += len(result.sources)
        discrepancies = [finding for finding in findings if any(word in finding.casefold() for word in ("outstanding", "overdue", "duplicate", "unapplied", "discrepanc"))]
        limitations = [error.message for error in errors]
        summary = f"Investigation {context.investigation_id} finished with status {context.status.value}."
        if context.status.value != "COMPLETED":
            summary += " Some requested information may be unavailable; review the errors and limitations."
        return InvestigationReport(
            summary=summary,
            findings=findings,
            discrepancies=discrepancies,
            limitations=limitations,
            source_count=source_count,
        )
