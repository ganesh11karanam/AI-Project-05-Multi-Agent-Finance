# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

"""Sequential supervisor/worker execution over the shared context."""

from app.agents.common import response_for
from app.agents.customer_agent import CustomerAgent
from app.agents.invoice_agent import InvoiceAgent
from app.agents.payment_agent import PaymentAgent
from app.agents.reconciliation_agent import ReconciliationAgent
from app.agents.supervisor_agent import SupervisorAgent
from app.models.agent_contracts import AgentError, AgentErrorCategory, AgentExecutionStatus
from app.orchestration.investigation_manager import InvestigationManager
from app.tools.customer_tools import CustomerTools
from app.tools.invoice_tools import InvoiceTools
from app.tools.payment_tools import PaymentTools
from app.tools.reconciliation_tools import ReconciliationTools


class AgentOrchestrator:
    def __init__(self, backend, planner=None, manager=None):
        self.manager = manager or InvestigationManager()
        self.supervisor = SupervisorAgent(planner)
        self.customer = CustomerAgent(CustomerTools(backend))
        self.invoice = InvoiceAgent(InvoiceTools(backend))
        self.payment = PaymentAgent(PaymentTools(backend))
        self.reconciliation = ReconciliationAgent(ReconciliationTools(backend))

    def investigate(self, user_request: str, customer_identifier: str | None = None):
        context = self.manager.create_investigation(
            original_request=user_request,
            customer_identifier=customer_identifier,
        )
        supervisor_run = self.manager.start_agent(context.investigation_id, "SUPERVISOR")
        try:
            plan, response = self.supervisor.create_plan(context)
        except Exception as exc:
            response = response_for(context, "SUPERVISOR", AgentExecutionStatus.FAILED, self.supervisor_start_clock(), errors=[AgentError(
                category=AgentErrorCategory.TECHNICAL,
                code="SUPERVISOR_PLANNING_FAILED",
                message="Supervisor could not create an investigation plan.",
                details={"exception_type": type(exc).__name__},
            )])
            plan = None
        self._record_response(context, response)
        if plan is None:
            for agent_name in ("CUSTOMER", "INVOICE", "PAYMENT", "RECONCILIATION"):
                self.manager.mark_blocked(context.investigation_id, agent_name, AgentError(
                    category=AgentErrorCategory.BUSINESS,
                    code="INVESTIGATION_PLAN_UNAVAILABLE",
                    message="Agent execution is blocked because the request could not be planned.",
                ))
            context.final_report = self.supervisor.create_report(context)
            return context

        context.plan = plan
        context.objective = plan.objective
        context.customer_identifier = plan.customer_identifier

        customer_result = self._run_agent(context, self.customer)
        if customer_result.status == AgentExecutionStatus.COMPLETED:
            customer = customer_result.data["customer"]
            context.customer_id = customer["customer_id"]
        else:
            for agent_name in ("INVOICE", "PAYMENT", "RECONCILIATION"):
                self.manager.mark_blocked(context.investigation_id, agent_name, AgentError(
                    category=AgentErrorCategory.BUSINESS,
                    code="CUSTOMER_VERIFICATION_FAILED",
                    message="Agent execution is blocked because the customer could not be verified.",
                ))

        if context.customer_id:
            for agent in (self.invoice, self.payment, self.reconciliation):
                self._run_agent(context, agent)

        context.final_report = self.supervisor.create_report(context)
        return context

    @staticmethod
    def supervisor_start_clock():
        from time import perf_counter
        return perf_counter()

    def _run_agent(self, context, agent):
        execution = self.manager.start_agent(context.investigation_id, agent.name)
        try:
            response = agent.execute(context)
        except Exception as exc:
            response = response_for(context, agent.name, AgentExecutionStatus.FAILED, self.supervisor_start_clock(), errors=[AgentError(
                category=AgentErrorCategory.TECHNICAL,
                code="AGENT_EXECUTION_FAILED",
                message="Agent execution failed unexpectedly.",
                details={"exception_type": type(exc).__name__},
            )])
        return self._record_response(context, response, execution.task_id)

    def _record_response(self, context, response, task_id=None):
        active = task_id or response.task_id
        if response.status == AgentExecutionStatus.COMPLETED:
            return self.manager.record_result(context.investigation_id, response.agent_name, active, response)
        if response.status == AgentExecutionStatus.FAILED:
            return self.manager.record_failure(
                context.investigation_id,
                response.agent_name,
                active,
                response.errors[0],
                findings=response.findings,
                structured_data=response.data,
                sources=response.sources,
            )
        if response.status == AgentExecutionStatus.BLOCKED:
            return self.manager.mark_blocked(context.investigation_id, response.agent_name, response.errors[0] if response.errors else None)
        raise ValueError(f"Unsupported agent response status: {response.status.value}")
