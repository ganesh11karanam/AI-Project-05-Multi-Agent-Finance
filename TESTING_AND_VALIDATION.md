# Testing and Validation

The unit suite uses fake tools/backends for agent behavior and mocked HTTP sessions for backend-client cases. HTTP API tests use in-process FastAPI TestClient; no persistent server is required.

Run service/unit tests in the existing Python environment:

```powershell
python -m pytest -q
```

Enable HTTP tests and run the complete suite:

```powershell
$env:FINANCE_RUN_HTTP_TESTS = "1"
python -m pytest -q
```

Compile source and tests:

```powershell
python -m compileall -q app tests main.py
```

Coverage includes common contract and lifecycle validation, successful and failed agent results, partial success, unavailable Ollama fallback, missing customers, backend status/error mapping, timeouts, invalid JSON/schema, source provenance, backend identity forwarding, and API authentication/validation. Existing finance tests continue to cover transaction rollback, payment concurrency/idempotency, authorization, migration, and deterministic reconciliation.

The HTTP tests require a working asyncio runtime and local TestClient socket setup. In a restricted runtime, run them where loopback socket access is permitted; do not replace them with direct route invocation and claim HTTP validation.
