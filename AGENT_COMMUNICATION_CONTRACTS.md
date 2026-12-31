# Agent Communication Contracts

Contracts are framework-independent Pydantic models in `app/models/agent_contracts.py`.

- `InvestigationRequest`: original natural-language request and optional customer identifier.
- `InvestigationPlan`: objective, customer identifier, selected worker names, mandatory workers, and rationale.
- `AgentResponse`: investigation/task/agent identity, execution status, structured `data`, findings, categorized errors, source provenance, execution time, and creation/completion timestamps.
- `AgentExecutionResult`: response fields plus manager-recorded start time.
- `InvestigationContext`: request and customer scope, lifecycle status, plan, per-agent execution records, errors, and final report.
- `AgentError`: category (`BUSINESS`, `VALIDATION`, `AUTHORIZATION`, `TECHNICAL`), code, safe message, details, and retryability.
- `SourceInfo`: source system/type, source identifier/reference, retrieval time, and metadata.
- `InvestigationReport`: summary, findings, discrepancy text, limitations, and source count.

An agent receives the shared context and returns one `AgentResponse`. The orchestrator records it in the context using the matching investigation ID, task ID, and agent name. Successful results remain intact if another agent fails. Structured values and source references are kept alongside human-readable findings.

`AgentExecutionStatus` values are `PENDING`, `RUNNING`, `COMPLETED`, `FAILED`, `BLOCKED`, and `SKIPPED`. The investigation status is derived from all agent states; incomplete mandatory information cannot yield `COMPLETED`.
