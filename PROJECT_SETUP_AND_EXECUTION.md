# Project 05 Setup and Execution Guide

**Developer and code owner:** Ganesh Karanam  
**Document date:** 2026-12-27  
**Purpose:** Help another developer set up, run, and verify the read-only Multi-Agent Finance Assistant locally.

## 1. What runs

The repository contains one FastAPI application with both the Finance Backend routes and the Agent API route. For a realistic local integration run, launch two separate application processes:

| Process | Example port | Purpose |
|---|---:|---|
| Finance Backend | 8001 | Stores local finance data in SQLite and serves customer, invoice, payment, and reconciliation APIs. |
| Agent API | 8002 | Accepts investigation requests and calls the Finance Backend at `http://127.0.0.1:8001` using the caller's bearer token. |

Both processes load the same application code. The Agent API's backend reads cross the HTTP boundary; agents do not read SQLite. The agent process also has the existing finance routes, but its finance database is separate and is not used for investigation data.

```mermaid
flowchart LR
  User[Developer / Swagger UI] -->|Bearer token| Agent[Agent API :8002]
  Agent -->|Read-only REST with same bearer token| Backend[Finance Backend :8001]
  Backend --> DB[(Local SQLite)]
  Agent --> Ollama[Ollama Qwen 2.5 0.5B]
```

## 2. Prerequisites

- Windows PowerShell.
- Python 3.10; the validated environment used Python 3.10.22.
- Project requirements installed in the active Python environment.
- Ollama installed for live model planning. The app can still run when Ollama is unavailable; the Supervisor falls back to deterministic customer-reference extraction and reports the limitation.

Open PowerShell in the project directory:

```powershell
Set-Location 'C:\AI-Learning\Project-05-Multi-Agent-Finance-Assistant'
```

For a new Conda environment:

```powershell
conda create -n enterprise-rag python=3.10 -y
conda activate enterprise-rag
python -m pip install -r requirements.txt
```

The current `requirements.txt` lists packages without version pins. For a repeatable team setup, use the project's tested Python/dependency versions or introduce an approved lock file in a separate change. Do not upgrade the validated environment just to follow this guide.

## 3. Prepare Ollama

Check whether the local Ollama service is already listening before starting it:

```powershell
ollama list
```

Confirm `qwen2.5:0.5b` is listed. If it is not, download the model:

```powershell
ollama pull qwen2.5:0.5b
```

Verify a short live response:

```powershell
ollama run qwen2.5:0.5b "Return JSON with objective and customer_identifier for: Investigate customer C1001."
```

Ollama commonly runs as a background application on Windows. If `ollama list` cannot connect and no Ollama service is running, open a dedicated terminal and run:

```powershell
ollama serve
```

Keep that terminal open while testing and stop only the service you started with `Ctrl+C`. Do not start another Ollama server when one already owns port 11434.

## 4. Create local bearer identities

The API requires bearer authentication. Use different random tokens for the reader, operator, approver, and poster. Invoice issue and reconciliation approval require the approver; posting requires a different poster.

In the PowerShell window that will launch both app processes, generate local-only tokens and build the identity map:

```powershell
$readerToken = [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')
$operatorToken = [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')
$approverToken = [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')
$posterToken = [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')

$users = @{}
$users[$readerToken] = @{ user_id = 'local.reader'; roles = @('finance_reader') }
$users[$operatorToken] = @{ user_id = 'local.operator'; roles = @('finance_operator', 'finance_reader') }
$users[$approverToken] = @{ user_id = 'local.approver'; roles = @('finance_approver', 'finance_reader') }
$users[$posterToken] = @{ user_id = 'local.poster'; roles = @('finance_poster', 'finance_reader') }
$env:FINANCE_LOCAL_USERS = ConvertTo-Json -InputObject $users -Compress -Depth 5
```

These tokens exist in the current PowerShell process and its child processes. They are not written into the repository. Keep the variables available for Swagger authorization and never commit token values.

To copy a token into Swagger without adding it to a file, display only the one you need in the local PowerShell window, for example:

```powershell
$readerToken
```

## 5. Start the Finance Backend and Agent API

Check that ports 8001 and 8002 are free. Create the local data/log folders:

```powershell
New-Item -ItemType Directory -Force data, logs | Out-Null
Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue |
  Where-Object LocalPort -In 8001,8002 |
  Select-Object LocalAddress,LocalPort,OwningProcess
```

If either port is already in use, choose unused ports and update `FINANCE_BACKEND_URL` below. Do not stop an application you did not start.

Start the backend process:

```powershell
$pythonExe = (Get-Command python).Source
$env:FINANCE_DATABASE_PATH = 'data/finance.db'
$env:OLLAMA_ENABLED = 'false'
$backendProcess = Start-Process -FilePath $pythonExe `
  -ArgumentList @('-m','uvicorn','main:app','--host','127.0.0.1','--port','8001') `
  -WorkingDirectory (Get-Location).Path -WindowStyle Hidden -PassThru `
  -RedirectStandardOutput 'logs/backend.stdout.log' `
  -RedirectStandardError 'logs/backend.stderr.log'
```

Start the Agent API process with a separate local database and the backend URL:

```powershell
$env:FINANCE_DATABASE_PATH = 'data/agent-local.db'
$env:FINANCE_BACKEND_URL = 'http://127.0.0.1:8001'
$env:OLLAMA_ENABLED = 'true'
$env:OLLAMA_BASE_URL = 'http://127.0.0.1:11434'
$env:OLLAMA_MODEL = 'qwen2.5:0.5b'
$env:OLLAMA_TIMEOUT_SECONDS = '10'
$agentProcess = Start-Process -FilePath $pythonExe `
  -ArgumentList @('-m','uvicorn','main:app','--host','127.0.0.1','--port','8002') `
  -WorkingDirectory (Get-Location).Path -WindowStyle Hidden -PassThru `
  -RedirectStandardOutput 'logs/agent.stdout.log' `
  -RedirectStandardError 'logs/agent.stderr.log'
```

Wait for both processes to become healthy:

```powershell
Invoke-RestMethod http://127.0.0.1:8001/health
Invoke-RestMethod http://127.0.0.1:8002/health
```

The Finance Backend Swagger UI is at [http://127.0.0.1:8001/docs](http://127.0.0.1:8001/docs). The Agent API Swagger UI is at [http://127.0.0.1:8002/docs](http://127.0.0.1:8002/docs).

To stop only these two processes:

```powershell
Stop-Process -Id $agentProcess.Id,$backendProcess.Id
```

Do not use `Stop-Process -Name python` or stop all Uvicorn processes; other Python applications may be running.

## 6. Use Swagger to investigate

1. Open the Agent API Swagger page on port 8002.
2. Select **Authorize** and enter the generated reader token as a bearer credential.
3. Expand `POST /api/v1/agent/investigations` and select **Try it out**.
4. Submit a request such as:

```json
{
  "request": "Investigate customer C1001. Identify outstanding invoices, verify received payments, check reconciliation status, and explain discrepancies.",
  "customer_identifier": "C1001"
}
```

The response contains the investigation status, plan, execution results for each agent, source references, findings, errors, and report. If the customer is not present in the local backend database, the Customer Agent returns a business error and dependent agents are blocked. Add test customers and financial data through the backend API or Swagger using the appropriate role tokens.

Finance write operations remain approval-controlled. Agents use read-only backend GET requests and do not issue invoices, modify payments, approve reconciliations, or post allocations.

## 7. Run tests and compilation

Run the full suite, including in-process HTTP tests:

```powershell
$env:FINANCE_RUN_HTTP_TESTS = '1'
python -m pytest -q
```

Compile all application and test modules:

```powershell
python -m compileall -q app tests main.py
```

The validated project suite completed with 60 passing tests, no failures, and no skips. HTTP tests use TestClient and do not require persistent services. In environments that block local loopback socket setup, run them in a normal local Python environment with loopback access.

## 8. Troubleshooting

| Symptom | Checks |
|---|---|
| Health endpoint does not answer | Inspect `logs/backend.stderr.log` or `logs/agent.stderr.log`; check the port and process PID. |
| Agent reports `BACKEND_UNAVAILABLE` | Confirm the backend health endpoint works and `FINANCE_BACKEND_URL` in the Agent API process points to the backend port. |
| Agent returns 401 | Use a token configured in `FINANCE_LOCAL_USERS`; include it in Swagger's **Authorize** dialog. |
| Agent returns 403 | The token must have a read role such as `finance_reader`. |
| `OLLAMA_UNAVAILABLE` appears | Check `ollama list`, the 11434 listener, model name, and `OLLAMA_BASE_URL`. The investigation can continue with deterministic request parsing. |
| Invoice/payment data looks empty | Check the selected customer identifier and confirm records exist in the backend database configured by `FINANCE_DATABASE_PATH`. Missing data is not treated as zero. |
| HTTP tests hang in a sandbox | The TestClient runtime needs local loopback access; run tests outside the restricted sandbox. |

## 9. GitLab handoff

This guide is ready to add to the project GitLab repository. Before publishing, check that `.env`, local bearer tokens, SQLite database files, and logs are excluded. The repository currently has no local `.git` metadata or configured Git remote in this workspace, so no push is performed by this guide.

When the project is checked out as a Git repository, use the team's normal branch and merge-request process. A typical documentation change is:

```powershell
git config user.name "Ganesh Karanam"
git config user.email "<your verified GitLab email>"
git status --short
git add PROJECT_SETUP_AND_EXECUTION.md README.md
git commit -m "docs: add project setup and execution guide"
git push <remote> <branch>
```

GitLab push permissions and commit identity are controlled by the GitLab account and repository settings. Source-file attribution alone does not grant repository ownership or push permission.
