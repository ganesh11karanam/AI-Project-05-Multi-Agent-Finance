# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

"""Customer identity and status investigator."""

from time import perf_counter

from app.agents.common import backend_source, response_for
from app.errors import DomainError
from app.models.agent_contracts import AgentError, AgentErrorCategory, AgentExecutionStatus
from app.tools.finance_backend_client import FinanceBackendError


class CustomerAgent:
    name = "CUSTOMER"

    def __init__(self, customer_tools):
        self.tools = customer_tools

    def execute(self, context):
        started = perf_counter()
        identifier = context.customer_identifier
        if not identifier:
            return response_for(context, self.name, AgentExecutionStatus.FAILED, started, errors=[AgentError(
                category=AgentErrorCategory.VALIDATION, code="CUSTOMER_IDENTIFIER_REQUIRED",
                message="A customer identifier is required for this investigation.",
            )])
        try:
            customer = self.tools.get_customer(identifier)
        except FinanceBackendError as exc:
            return response_for(context, self.name, AgentExecutionStatus.FAILED, started, errors=[exc.error])
        except DomainError as exc:
            return response_for(context, self.name, AgentExecutionStatus.FAILED, started, errors=[AgentError(
                category=AgentErrorCategory.BUSINESS, code=exc.code, message=exc.message, details=exc.details,
            )])
        status = customer.get("status", "UNKNOWN")
        finding = f"Customer {customer['customer_number']} was found with status {status}."
        return response_for(
            context, self.name, AgentExecutionStatus.COMPLETED, started,
            data={"customer": customer}, findings=[finding],
            sources=[backend_source("GET /api/v1/customers", "customer", customer.get("customer_id"))],
        )
