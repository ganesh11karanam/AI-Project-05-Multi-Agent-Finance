# Investigation Workflow

```mermaid
sequenceDiagram
  actor User
  participant API as Agent API
  participant Supervisor
  participant Manager
  participant Workers as Customer/Invoice/Payment/Reconciliation
  participant Backend as Finance REST API
  User->>API: POST investigation + bearer token
  API->>Supervisor: validated request
  Supervisor->>Manager: create context and start planning task
  Supervisor->>Supervisor: optional Ollama intent extraction
  Supervisor->>Manager: record plan response
  loop sequential worker execution
    Manager->>Workers: start one task with shared context
    Workers->>Backend: authenticated GET request
    Backend-->>Workers: validated authoritative response
    Workers-->>Manager: AgentResponse with source/error data
  end
  Manager-->>Supervisor: final shared context
  Supervisor->>Supervisor: consolidate without financial calculations
  API-->>User: context, execution records, report and limitations
```

1. The authenticated route validates the request and forwards the caller's bearer token to the backend client.
2. The Supervisor creates a plan. If Ollama is unavailable, deterministic reference extraction is used and the limitation is recorded.
3. The Customer Agent resolves the customer. Failure blocks dependent workers without inventing financial data.
4. Invoice, Payment, and Reconciliation Agents make sequential GET requests through specialized tools.
5. Each result includes data, findings, errors, timestamps, and source provenance.
6. The manager derives overall status. A worker failure plus successful findings yields partial completion; all failed/no successful work yields failure.
7. The Supervisor returns the consolidated report and leaves financial facts as supplied by the backend.

No step issues invoices, modifies/releases payments, or approves/posts reconciliations.
