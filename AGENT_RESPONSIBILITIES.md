# Agent Responsibilities

## Supervisor Agent

- Extracts a customer reference and investigation objective, optionally using Ollama.
- Creates the read-only plan and chooses the four worker agents.
- Starts workers sequentially through the orchestrator/manager.
- Preserves partial findings and reports errors and source counts.
- Does not calculate finance values or make allocations.

## Customer Agent

- Resolves a customer number or UUID through the customer REST API.
- Reports returned customer identity and active/inactive status.
- Stops downstream work when customer verification fails.

## Invoice Agent

- Retrieves customer invoice records and reports backend-provided statuses and balances.
- Identifies records with a non-zero backend balance and backend-marked overdue invoices.
- Does not sum balances or recalculate invoice totals.

## Payment Agent

- Retrieves customer payments and reports backend statuses and references.
- Highlights `DUPLICATE_SUSPECTED`, `RECORDED`, and `UNAPPLIED` records.
- Does not count recorded payments as applied or settled.

## Reconciliation Agent

- Retrieves reconciliation records, proposals, approvals, postings, and exceptions.
- Reports backend-provided allocations/statuses as evidence.
- Does not match, allocate, approve, or post payments.

All agents are read-only. Agent tool classes expose GET operations only.
