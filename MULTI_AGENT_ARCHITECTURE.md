# Multi-Agent Finance Investigation Architecture

## Boundaries

The multi-agent layer is an additive application feature. It calls the existing finance backend through read-only REST requests and never accesses its SQLite database. The existing bearer token is propagated so the backend continues to enforce the caller's identity and `finance_reader`-compatible role.

```mermaid
flowchart TD
  U[Authenticated user] --> API[POST /api/v1/agent/investigations]
  API --> S[Supervisor: plan and report]
  S --> M[InvestigationManager]
  M <--> C[Shared InvestigationContext]
  M --> CA[Customer Agent]
  M --> IA[Invoice Agent]
  M --> PA[Payment Agent]
  M --> RA[Reconciliation Agent]
  CA --> T[Read-only finance tools]
  IA --> T
  PA --> T
  RA --> T
  T --> B[Authenticated FinanceBackendClient]
  B --> F[Existing Finance REST API]
  S -. intent assistance only .-> L[Optional Ollama Qwen]
```

The Supervisor coordinates and summarizes. It does not calculate balances, allocate payments, or decide whether a financial record is correct. The backend is authoritative for invoice amounts, payment statuses, and reconciliation proposals.

## Modules

- `app/models/agent_contracts.py`: Pydantic request, plan, response, source, error, execution, context, and report contracts.
- `app/orchestration/investigation_manager.py`: in-memory sequential state and transition checks.
- `app/orchestration/agent_orchestrator.py`: Supervisor/worker lifecycle.
- `app/agents/`: specialized read-only workers and Supervisor.
- `app/tools/finance_backend_client.py`: authenticated HTTP boundary with timeouts, status mapping, and schema validation.
- `app/tools/*_tools.py`: narrow customer, invoice, payment, and reconciliation reads.
- `app/services/llm_service.py`: optional local Ollama planner with deterministic fallback.
- `app/api/agent_routes.py`: new authenticated route; existing finance route definitions remain unchanged.

## Execution model

One agent runs at a time. The manager stores an execution record per agent and rejects overlapping starts. This makes current state mutation predictable while leaving the context/result contracts suitable for a later scheduler. Manager state is in-memory and scoped to the request in this phase; durable investigation history is not implemented.
