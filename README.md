# Project 05 Finance Backend

For a step-by-step setup, two-process local run, Swagger usage, tests, and GitLab handoff, see [PROJECT_SETUP_AND_EXECUTION.md](PROJECT_SETUP_AND_EXECUTION.md).

FastAPI backend for customer, invoice, payment, investigation, and deterministic reconciliation workflows. The current implementation uses SQLite through Python's standard-library `sqlite3`; it does not require SQLAlchemy at runtime.

## Local authentication

All `/api/v1` routes require a bearer token. The local learning identity provider loads token-to-user/role mappings from `FINANCE_LOCAL_USERS`. Keep these values in the process environment or a local secret manager; do not commit real tokens.

```powershell
$env:FINANCE_LOCAL_USERS = '{"operator-dev-token-change-this-123456":{"user_id":"operator.alex","roles":["finance_operator","finance_reader"]},"approver-dev-token-change-this-123456":{"user_id":"approver.jo","roles":["finance_approver","finance_reader"]},"poster-dev-token-change-this-123456":{"user_id":"poster.lee","roles":["finance_poster","finance_reader"]}}'
```

Roles are `finance_reader`, `finance_operator`, `finance_approver`, `finance_poster`, and `finance_admin`. Invoice issue and reconciliation approval require an approver; posting requires a poster distinct from the approver. The local provider implements an identity-provider protocol so a future enterprise OIDC/JWT adapter can replace it without changing route authorization rules.

## Run

Use Python 3.10 with the dependencies listed in `requirements.txt` available in the environment. Set `FINANCE_DATABASE_PATH` to choose a database file; the default is `data/finance.db`.

```powershell
$env:FINANCE_DATABASE_PATH = "data/finance.db"
python -m uvicorn main:app --reload
```

Open Swagger at `http://127.0.0.1:8000/docs`. The OpenAPI JSON is at `/openapi.json`; the health endpoint is `/health`.

## Verify

```powershell
python -m pytest -q
```

Tests exercise service and SQLite integration, deterministic allocation behavior, read-only investigations, approval-gated posting, validation, rollback, and concurrency. HTTP tests use FastAPI's in-process `TestClient` and do not start a network listener. Enable them with `$env:FINANCE_RUN_HTTP_TESTS = "1"`; the current managed Python runtime stalls on a basic `asyncio.run(asyncio.sleep(0))`, so they are skipped by default in this environment. No packages were installed for this work.

## API groups

- `POST, GET /api/v1/customers`; `GET, PATCH /api/v1/customers/{customer_id}`
- `POST, GET /api/v1/invoices`; `GET /api/v1/invoices/{invoice_id}`
- `POST /api/v1/invoices/{invoice_id}/issue` (approval required)
- `POST, GET /api/v1/payments`; `GET /api/v1/payments/{payment_id}`
- `POST /api/v1/investigations`; `GET /api/v1/investigations/{investigation_id}`
- `POST, GET /api/v1/reconciliations`; `GET /api/v1/reconciliations/{reconciliation_id}`
- `POST /api/v1/reconciliations/{reconciliation_id}/approve`
- `POST /api/v1/reconciliations/{reconciliation_id}/post`

Payment creation requires an `Idempotency-Key` header. Reconciliation calculations are read-only proposals. The default `EXACT_REFERENCE_ONLY_V1` policy does not guess. `EXACT_REFERENCE_THEN_FIFO_V1` enables an explicit FIFO fallback after exact invoice-reference matches. Ambiguous references are held out and each proposed allocation contains matching evidence. Posting requires an approval record and rechecks available invoice and payment balances in a database transaction.

## Current scope

The finance backend is preserved. The read-only multi-agent investigation layer uses native Python agents, a sequential InvestigationManager, and the existing authenticated REST APIs. It does not read SQLite directly, issue invoices, modify payments, approve/post reconciliations, or calculate financial totals. Local bearer tokens are suitable only for learning and require secure provisioning/rotation; enterprise identity integration is not implemented. Incoming payment recording and allocation are supported, but payment release/disbursement is not part of this accounts-receivable backend yet. Oracle Fusion integration is represented by an adapter protocol; no Oracle client is implemented.

## Multi-agent investigation API

`POST /api/v1/agent/investigations` accepts a read-only investigation request. The caller must have an existing read role and the same bearer token is forwarded to the configured finance backend URL.

```json
{
  "request": "Investigate customer C1001. Identify outstanding invoices, verify received payments and check reconciliation status.",
  "customer_identifier": "C1001"
}
```

Configuration:

- `FINANCE_BACKEND_URL`: finance REST API base URL (default `http://127.0.0.1:8000`).
- `OLLAMA_ENABLED`: enable Supervisor planning through Ollama (default `true`).
- `OLLAMA_BASE_URL`: Ollama base URL (default `http://127.0.0.1:11434`).
- `OLLAMA_MODEL`: local model name (default `qwen2.5:0.5b`).
- `OLLAMA_TIMEOUT_SECONDS`: planner request timeout (default `2`).

If Ollama is unavailable or returns invalid data, the Supervisor uses conservative local customer-reference extraction and reports the limitation. The model only helps identify request intent; it never supplies financial facts. The agent endpoint does not grant additional backend privileges.

## Business problem and learning goals

The project models accounts-receivable workflows where finance staff need auditable customer, invoice, payment, and reconciliation operations. It demonstrates API design, SQLite transactions, role-based authorization, deterministic allocation policies, idempotency, multi-agent orchestration, and explicit separation between model planning and financial facts.

## Architecture

The FastAPI routes validate and authorize requests, then call finance services and repositories backed by SQLite. Payment and reconciliation tools use the existing finance API. The read-only investigation manager coordinates customer, invoice, payment, and reconciliation agents; its Supervisor may use Ollama to classify a request, while all financial facts come from the authenticated backend APIs. The architecture and agent boundaries are described in [MULTI_AGENT_ARCHITECTURE.md](MULTI_AGENT_ARCHITECTURE.md).

## Installation

Use Python 3.10 or later. Create and activate a virtual environment, then install the dependencies listed in `requirements.txt`:

```powershell
python -m pip install -r requirements.txt
```

Optional Ollama planning uses the local endpoint and model configured by environment variables. The API can run without a real Oracle connection; the Oracle adapter is an interface boundary only.

## Simulation and limitations

SQLite and local bearer-token identity are learning implementations. Oracle Fusion and enterprise identity-provider integrations are not implemented. The `data/` database and runtime logs are local state and are excluded from Git; the project source and documented behavior are the reproducible materials.

## Future enhancements

Add a production identity adapter, a separately configured Oracle Fusion integration, database migration and backup guidance, and deployment observability while preserving the current approval and transaction boundaries.

See [MULTI_AGENT_ARCHITECTURE.md](MULTI_AGENT_ARCHITECTURE.md), [AGENT_RESPONSIBILITIES.md](AGENT_RESPONSIBILITIES.md), [AGENT_COMMUNICATION_CONTRACTS.md](AGENT_COMMUNICATION_CONTRACTS.md), [INVESTIGATION_WORKFLOW.md](INVESTIGATION_WORKFLOW.md), [SECURITY_AND_GOVERNANCE.md](SECURITY_AND_GOVERNANCE.md), and [TESTING_AND_VALIDATION.md](TESTING_AND_VALIDATION.md).

## Code attribution

Developer and code owner: **Ganesh Karanam** (attribution date: **2026-12-27**). See [CODE_OWNERSHIP.md](CODE_OWNERSHIP.md) for the scope and Git hosting distinction.


## Learning documents and diagrams

See [`docs/README.md`](docs/README.md) for the selected implementation guide, historical execution report, learning summary, and current architecture diagrams. The older deployment diagram with mismatched ports was excluded.
