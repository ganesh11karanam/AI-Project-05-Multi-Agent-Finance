# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

import hashlib
import json
import logging
import sqlite3
from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import uuid4

from app.errors import DomainError
from app.models.schemas import (
    ApprovalRequest, CustomerCreate, CustomerUpdate, InvoiceCreate,
    InvestigationCreate, PaymentCreate, ReconciliationCreate, money,
)
from app.repositories.finance_repository import FinanceRepository, decode_json_fields, json_value

logger = logging.getLogger(__name__)
MATCHING_POLICIES = {
    "EXACT_REFERENCE_ONLY_V1": {"fifo_fallback": False},
    "EXACT_REFERENCE_THEN_FIFO_V1": {"fifo_fallback": True},
}


def now():
    return datetime.now(timezone.utc).isoformat()


def as_decimal(value):
    return Decimal(str(value)).quantize(Decimal("0.01"))


class FinanceService:
    """Deterministic finance operations; no LLM is involved in calculations."""

    # Internal payment rows also contain idempotency_key and
    # request_fingerprint. Keep the public representation explicit so those
    # persistence and retry-control fields cannot escape through any API path.
    PAYMENT_RESPONSE_FIELDS = (
        "payment_id", "payment_reference", "customer_id", "amount", "currency",
        "received_at", "method", "status", "bank_reference",
        "duplicate_of_payment_id", "created_at", "updated_at", "version",
    )

    def __init__(self, repository: FinanceRepository):
        self.repository = repository

    @staticmethod
    def _normalize_reference(value):
        return value.strip().casefold() if value else ""

    @staticmethod
    def _record_audit(connection, entity_type, entity_id, action, actor="finance-backend", details=None, correlation_id=None):
        FinanceRepository.insert(connection, "audit_events", {
            "event_id": str(uuid4()), "entity_type": entity_type, "entity_id": str(entity_id),
            "action": action, "actor": actor, "details": json_value(details or {}),
            "occurred_at": now(), "correlation_id": correlation_id,
        })

    @staticmethod
    def _not_found(entity, entity_id):
        raise DomainError(f"{entity.upper()}_NOT_FOUND", f"{entity.title()} was not found.", 404, {f"{entity}_id": entity_id})

    def create_customer(self, payload: CustomerCreate, actor="system"):
        customer_id, timestamp = str(uuid4()), now()
        values = {
            "customer_id": customer_id, "customer_number": payload.customer_number,
            "legal_name": payload.legal_name, "display_name": payload.display_name,
            "status": payload.status, "primary_currency": payload.primary_currency,
            "payment_terms_days": payload.payment_terms_days, "billing_email": payload.billing_email,
            "external_references": "{}", "created_at": timestamp, "updated_at": timestamp, "version": 1,
        }
        try:
            with self.repository.transaction() as connection:
                self.repository.insert(connection, "customers", values)
                self._record_audit(connection, "CUSTOMER", customer_id, "CREATED", actor=actor, details={"customer_number": payload.customer_number})
        except Exception as exc:
            if "UNIQUE constraint failed" in str(exc):
                raise DomainError("DUPLICATE_CUSTOMER_NUMBER", "Customer number already exists.", 409, {"customer_number": payload.customer_number}) from exc
            raise
        logger.info("customer_created", extra={"customer_id": customer_id})
        return self.get_customer(customer_id)

    def get_customer(self, customer_id):
        row = self.repository.one("SELECT * FROM customers WHERE customer_id = ?", (str(customer_id),))
        if not row:
            self._not_found("customer", customer_id)
        row["external_references"] = json.loads(row["external_references"])
        return row

    def list_customers(self, status_filter=None, limit=100, offset=0):
        if status_filter:
            return [self._customer_row(row) for row in self.repository.many("SELECT * FROM customers WHERE status = ? ORDER BY customer_number LIMIT ? OFFSET ?", (status_filter, limit, offset))]
        return [self._customer_row(row) for row in self.repository.many("SELECT * FROM customers ORDER BY customer_number LIMIT ? OFFSET ?", (limit, offset))]

    @staticmethod
    def _customer_row(row):
        row["external_references"] = json.loads(row["external_references"])
        return row

    def update_customer(self, customer_id, payload: CustomerUpdate, actor="system"):
        changes = payload.model_dump(exclude={"expected_version"}, exclude_unset=True, exclude_none=True)
        with self.repository.transaction() as connection:
            current = connection.execute("SELECT version FROM customers WHERE customer_id = ?", (str(customer_id),)).fetchone()
            if current is None:
                self._not_found("customer", customer_id)
            if current["version"] != payload.expected_version:
                raise DomainError("VERSION_CONFLICT", "Customer changed after it was read.", 409, {"expected_version": payload.expected_version, "current_version": current["version"]})
            if not changes:
                return self.get_customer(customer_id)
            changes.update({"updated_at": now(), "version": current["version"] + 1})
            self.repository.update(connection, "customers", "customer_id", str(customer_id), changes)
            self._record_audit(connection, "CUSTOMER", customer_id, "UPDATED", actor=actor, details=changes)
        return self.get_customer(customer_id)

    def create_invoice(self, payload: InvoiceCreate, actor="system"):
        customer = self.get_customer(str(payload.customer_id))
        if customer["status"] != "ACTIVE":
            raise DomainError("CUSTOMER_INACTIVE", "A new invoice cannot be created for a non-active customer.", 422, {"customer_id": str(payload.customer_id), "customer_status": customer["status"]})
        if payload.currency != customer["primary_currency"]:
            raise DomainError("CUSTOMER_CURRENCY_MISMATCH", "Invoice currency must match the customer's primary currency.", 422)
        subtotal, tax = as_decimal(payload.subtotal), as_decimal(payload.tax_amount)
        total, timestamp, invoice_id = subtotal + tax, now(), str(uuid4())
        values = {
            "invoice_id": invoice_id, "invoice_number": payload.invoice_number,
            "customer_id": str(payload.customer_id), "issue_date": payload.issue_date.isoformat(),
            "due_date": payload.due_date.isoformat(), "currency": payload.currency,
            "subtotal": money(subtotal), "tax_amount": money(tax), "total_amount": money(total),
            "amount_paid": "0.00", "balance_due": money(total), "status": "DRAFT", "approval": None,
            "created_at": timestamp, "updated_at": timestamp, "version": 1,
        }
        try:
            with self.repository.transaction() as connection:
                self.repository.insert(connection, "invoices", values)
                self._record_audit(connection, "INVOICE", invoice_id, "CREATED", actor=actor, details={"total_amount": money(total), "currency": payload.currency})
        except Exception as exc:
            if "UNIQUE constraint failed" in str(exc):
                raise DomainError("DUPLICATE_INVOICE_NUMBER", "Invoice number already exists.", 409, {"invoice_number": payload.invoice_number}) from exc
            raise
        logger.info("invoice_created", extra={"invoice_id": invoice_id, "customer_id": str(payload.customer_id)})
        return self.get_invoice(invoice_id)

    def issue_invoice(self, invoice_id, payload: ApprovalRequest, actor="system"):
        with self.repository.transaction() as connection:
            invoice = connection.execute("SELECT customer_id, status, version FROM invoices WHERE invoice_id = ?", (str(invoice_id),)).fetchone()
            if invoice is None:
                self._not_found("invoice", invoice_id)
            if invoice["version"] != payload.expected_version:
                raise DomainError("VERSION_CONFLICT", "Invoice changed after it was read.", 409, {"expected_version": payload.expected_version, "current_version": invoice["version"]})
            if invoice["status"] != "DRAFT":
                raise DomainError("INVALID_INVOICE_STATE", "Only a draft invoice can be issued.", 409, {"status": invoice["status"]})
            customer = connection.execute("SELECT status FROM customers WHERE customer_id = ?", (invoice["customer_id"],)).fetchone()
            if customer["status"] != "ACTIVE":
                raise DomainError("CUSTOMER_INACTIVE", "An invoice cannot be issued for a non-active customer.", 422, {"customer_id": invoice["customer_id"], "customer_status": customer["status"]})
            creator = connection.execute("SELECT actor FROM audit_events WHERE entity_type = 'INVOICE' AND entity_id = ? AND action = 'CREATED' ORDER BY occurred_at LIMIT 1", (str(invoice_id),)).fetchone()
            if creator and creator["actor"] == actor:
                raise DomainError("SELF_APPROVAL_FORBIDDEN", "The invoice creator cannot approve its issue.", 403)
            approval = {"approved_by": actor, "reason": payload.reason, "approved_at": now()}
            self.repository.update(connection, "invoices", "invoice_id", str(invoice_id), {"status": "ISSUED", "approval": json_value(approval), "updated_at": now(), "version": invoice["version"] + 1})
            self._record_audit(connection, "INVOICE", invoice_id, "ISSUED", actor=actor, details={"reason": payload.reason})
        logger.info("invoice_issued", extra={"invoice_id": str(invoice_id)})
        return self.get_invoice(invoice_id)

    def get_invoice(self, invoice_id):
        row = self.repository.one("SELECT * FROM invoices WHERE invoice_id = ?", (str(invoice_id),))
        if not row:
            self._not_found("invoice", invoice_id)
        row["approval"] = json.loads(row["approval"]) if row["approval"] else None
        return row

    def list_invoices(self, customer_id=None, status_filter=None, limit=100, offset=0):
        clauses, params = [], []
        if customer_id:
            clauses.append("customer_id = ?"); params.append(str(customer_id))
        if status_filter:
            clauses.append("status = ?"); params.append(status_filter)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        params.extend([limit, offset])
        rows = self.repository.many(f"SELECT * FROM invoices{where} ORDER BY issue_date DESC LIMIT ? OFFSET ?", params)
        for row in rows:
            row["approval"] = json.loads(row["approval"]) if row["approval"] else None
        return rows

    def create_payment(self, payload: PaymentCreate, idempotency_key: str, actor="system"):
        self.get_customer(str(payload.customer_id))
        canonical_payload = {
            "payment_reference": payload.payment_reference,
            "customer_id": str(payload.customer_id),
            "amount": money(payload.amount),
            "currency": payload.currency,
            "received_at": payload.received_at.isoformat(),
            "method": payload.method,
            "bank_reference": payload.bank_reference,
        }
        fingerprint = hashlib.sha256(json.dumps(canonical_payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        timestamp, payment_id = now(), str(uuid4())
        try:
            with self.repository.transaction() as connection:
                previous = connection.execute("SELECT * FROM payments WHERE idempotency_key = ?", (idempotency_key,)).fetchone()
                if previous:
                    if previous["request_fingerprint"] != fingerprint:
                        raise DomainError("IDEMPOTENCY_CONFLICT", "Idempotency key was already used with a different request.", 409)
                    return self._payment_response(dict(previous))

                reference_matches = connection.execute(
                    "SELECT payment_id, amount, currency FROM payments WHERE customer_id = ? AND status != 'VOID' AND (payment_reference = ? OR (? IS NOT NULL AND bank_reference = ?)) ORDER BY created_at, payment_id",
                    (str(payload.customer_id), payload.payment_reference, payload.bank_reference, payload.bank_reference),
                ).fetchall()
                mismatched_references = [row["payment_id"] for row in reference_matches if row["amount"] != money(payload.amount) or row["currency"] != payload.currency]
                if mismatched_references:
                    raise DomainError("PAYMENT_REFERENCE_CONFLICT", "A payment reference already exists with a different amount or currency.", 409, {"existing_payment_ids": mismatched_references})
                possible = reference_matches[0] if reference_matches else None
                status_value = "DUPLICATE_SUSPECTED" if possible else "RECORDED"
                duplicate_of = possible["payment_id"] if possible else None
                values = {
                    "payment_id": payment_id, "payment_reference": payload.payment_reference,
                    "customer_id": str(payload.customer_id), "amount": money(payload.amount),
                    "currency": payload.currency, "received_at": payload.received_at.isoformat(),
                    "method": payload.method, "status": status_value, "bank_reference": payload.bank_reference,
                    "duplicate_of_payment_id": duplicate_of, "idempotency_key": idempotency_key,
                    "request_fingerprint": fingerprint, "created_at": timestamp, "updated_at": timestamp, "version": 1,
                }
                self.repository.insert(connection, "payments", values)
                self._record_audit(connection, "PAYMENT", payment_id, "RECORDED", actor=actor, details={"amount": money(payload.amount), "currency": payload.currency, "status": status_value})
        except sqlite3.IntegrityError as exc:
            if "UNIQUE constraint failed: payments.idempotency_key" not in str(exc):
                raise
            previous = self.repository.one("SELECT * FROM payments WHERE idempotency_key = ?", (idempotency_key,))
            if previous and previous["request_fingerprint"] == fingerprint:
                return self._payment_response(previous)
            if previous:
                raise DomainError("IDEMPOTENCY_CONFLICT", "Idempotency key was already used with a different request.", 409) from exc
            raise DomainError("PAYMENT_CONFLICT", "Payment conflicts with an existing payment record.", 409) from exc
        logger.info("payment_recorded", extra={"payment_id": payment_id, "duplicate_suspected": bool(duplicate_of)})
        return self.get_payment(payment_id)

    @classmethod
    def _payment_response(cls, row):
        """Map an internal payment record to the stable public response shape."""
        return {field: row[field] for field in cls.PAYMENT_RESPONSE_FIELDS}

    def get_payment(self, payment_id):
        row = self.repository.one("SELECT * FROM payments WHERE payment_id = ?", (str(payment_id),))
        if not row:
            self._not_found("payment", payment_id)
        return self._payment_response(row)

    def list_payments(self, customer_id=None, status_filter=None, limit=100, offset=0):
        clauses, params = [], []
        if customer_id:
            clauses.append("customer_id = ?"); params.append(str(customer_id))
        if status_filter:
            clauses.append("status = ?"); params.append(status_filter)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        params.extend([limit, offset])
        rows = self.repository.many(f"SELECT * FROM payments{where} ORDER BY received_at DESC LIMIT ? OFFSET ?", params)
        return [self._payment_response(row) for row in rows]

    def create_investigation(self, payload: InvestigationCreate, actor="system"):
        customer = self.get_customer(str(payload.customer_id))
        invoice_rows, payment_rows = [], []
        for invoice_id in payload.invoice_ids:
            invoice = self.get_invoice(str(invoice_id))
            if invoice["customer_id"] != str(payload.customer_id):
                raise DomainError("CUSTOMER_MISMATCH", "Invoice does not belong to investigation customer.", 422, {"invoice_id": str(invoice_id)})
            invoice_rows.append(invoice)
        for payment_id in payload.payment_ids:
            payment = self.get_payment(str(payment_id))
            if payment["customer_id"] != str(payload.customer_id):
                raise DomainError("CUSTOMER_MISMATCH", "Payment does not belong to investigation customer.", 422, {"payment_id": str(payment_id)})
            payment_rows.append(payment)
        investigation_id, timestamp, correlation_id = str(uuid4()), now(), str(uuid4())
        findings = [{"type": "CUSTOMER_STATUS", "entity_id": customer["customer_id"], "status": customer["status"], "source": "finance-backend"}]
        findings.extend({
            "type": "INVOICE_BALANCE", "entity_id": invoice["invoice_id"], "invoice_number": invoice["invoice_number"],
            "status": invoice["status"], "currency": invoice["currency"], "total_amount": invoice["total_amount"],
            "amount_paid": invoice["amount_paid"], "balance_due": invoice["balance_due"], "source": "finance-backend",
        } for invoice in invoice_rows)
        findings.extend({
            "type": "PAYMENT_STATUS", "entity_id": payment["payment_id"], "payment_reference": payment["payment_reference"],
            "status": payment["status"], "currency": payment["currency"], "amount": payment["amount"], "source": "finance-backend",
        } for payment in payment_rows)
        values = {
            "investigation_id": investigation_id, "customer_id": str(payload.customer_id),
            "purpose": payload.purpose, "mode": payload.mode,
            "status": "COMPLETED",
            "initiated_by": actor,
            "entity_refs": json_value({"invoice_ids": [str(x) for x in payload.invoice_ids], "payment_ids": [str(x) for x in payload.payment_ids], "reconciliation_ids": []}),
            "findings": json_value(findings), "correlation_id": correlation_id,
            "created_at": timestamp, "updated_at": timestamp, "version": 1,
        }
        with self.repository.transaction() as connection:
            self.repository.insert(connection, "investigations", values)
            self._record_audit(connection, "INVESTIGATION", investigation_id, "COMPLETED", actor=actor, details={"mode": payload.mode, "finding_count": len(findings)}, correlation_id=correlation_id)
        logger.info("investigation_created", extra={"investigation_id": investigation_id, "mode": payload.mode})
        return self.get_investigation(investigation_id)

    def get_investigation(self, investigation_id):
        row = self.repository.one("SELECT * FROM investigations WHERE investigation_id = ?", (str(investigation_id),))
        if not row:
            self._not_found("investigation", investigation_id)
        row["entity_refs"] = json.loads(row["entity_refs"])
        row["findings"] = json.loads(row["findings"])
        return row

    def create_reconciliation(self, payload: ReconciliationCreate, actor="system"):
        investigation = self.get_investigation(str(payload.investigation_id))
        if investigation["customer_id"] != str(payload.customer_id):
            raise DomainError("CUSTOMER_MISMATCH", "Investigation customer does not match reconciliation customer.", 422)
        invoices = [self.get_invoice(str(entity_id)) for entity_id in payload.invoice_ids]
        payments = [self.get_payment(str(entity_id)) for entity_id in payload.payment_ids]
        for invoice in invoices:
            if invoice["customer_id"] != str(payload.customer_id):
                raise DomainError("CUSTOMER_MISMATCH", "Invoice belongs to another customer.", 422, {"invoice_id": invoice["invoice_id"]})
        for payment in payments:
            if payment["customer_id"] != str(payload.customer_id):
                raise DomainError("CUSTOMER_MISMATCH", "Payment belongs to another customer.", 422, {"payment_id": payment["payment_id"]})
        currencies = {row["currency"] for row in invoices + payments}
        if len(currencies) > 1:
            raise DomainError("CURRENCY_MISMATCH", "Invoices and payments must use one currency for direct reconciliation.", 422)
        currency = next(iter(currencies), "USD")
        policy = MATCHING_POLICIES[payload.matching_policy]
        ordered_invoices = sorted(invoices, key=lambda x: (x["due_date"], x["invoice_id"]))
        eligible_payments = [p for p in payments if p["status"] not in {"DUPLICATE_SUSPECTED", "VOID", "REFUNDED"}]
        ordered_payments = sorted(eligible_payments, key=lambda x: (x["received_at"], x["payment_id"]))
        remaining = {p["payment_id"]: max(Decimal("0.00"), as_decimal(p["amount"]) - self._already_allocated(p["payment_id"])) for p in ordered_payments}
        allocations, exceptions = [], []
        requested_invoice_ids = {i["invoice_id"] for i in ordered_invoices}
        customer_invoices = self.repository.many("SELECT invoice_id, invoice_number, status FROM invoices WHERE customer_id = ?", (str(payload.customer_id),))
        invoice_by_reference = {}
        for record in customer_invoices:
            invoice_by_reference.setdefault(self._normalize_reference(record["invoice_number"]), []).append(record)
        payment_targets, ambiguous_payment_ids, reserved_payment_ids = {}, set(), set()
        for payment in ordered_payments:
            reference_fields = [("payment_reference", payment["payment_reference"]), ("bank_reference", payment["bank_reference"])]
            matched_references = []
            for field, value in reference_fields:
                if value:
                    matched_references.extend(
                        {"field": field, "value": value, "invoice_id": item["invoice_id"]}
                        for item in invoice_by_reference.get(self._normalize_reference(value), [])
                    )
            matched_invoice_ids = {item["invoice_id"] for item in matched_references}
            if len(matched_invoice_ids) > 1:
                ambiguous_payment_ids.add(payment["payment_id"])
                exceptions.append({"code": "AMBIGUOUS_PAYMENT_REFERENCE", "payment_id": payment["payment_id"], "candidate_invoice_ids": sorted(matched_invoice_ids), "evidence": matched_references})
            elif matched_invoice_ids:
                target_id = next(iter(matched_invoice_ids))
                target_invoice = next(item for item in matched_references if item["invoice_id"] == target_id)
                target_record = next(item for item in invoice_by_reference[self._normalize_reference(target_invoice["value"])] if item["invoice_id"] == target_id)
                if target_id not in requested_invoice_ids:
                    reserved_payment_ids.add(payment["payment_id"])
                    exceptions.append({"code": "REFERENCE_OUT_OF_SCOPE", "payment_id": payment["payment_id"], "invoice_id": target_id, "evidence": matched_references})
                elif target_record["status"] in {"DRAFT", "VOID", "DISPUTED"}:
                    reserved_payment_ids.add(payment["payment_id"])
                    exceptions.append({"code": "REFERENCE_TO_INELIGIBLE_INVOICE", "payment_id": payment["payment_id"], "invoice_id": target_id, "invoice_status": target_record["status"], "evidence": matched_references})
                else:
                    payment_targets[payment["payment_id"]] = {"invoice_id": target_id, "references": matched_references}

        for payment_id in ambiguous_payment_ids:
            payment_targets.pop(payment_id, None)

        eligible_invoices = []
        invoice_due = {}
        for invoice in ordered_invoices:
            if invoice["status"] in {"DRAFT", "VOID", "DISPUTED"}:
                exceptions.append({"code": "INVOICE_NOT_ELIGIBLE", "invoice_id": invoice["invoice_id"], "status": invoice["status"]})
                continue
            eligible_invoices.append(invoice)
            invoice_due[invoice["invoice_id"]] = max(Decimal("0.00"), as_decimal(invoice["balance_due"]))

        def allocate(payment, invoice, match_type, evidence):
            payment_id, invoice_id = payment["payment_id"], invoice["invoice_id"]
            amount = min(invoice_due[invoice_id], remaining[payment_id])
            if amount <= 0:
                return
            allocations.append({
                "payment_id": payment_id, "invoice_id": invoice_id, "amount": money(amount),
                "currency": currency, "match_reason": match_type, "evidence": evidence, "status": "PROPOSED",
            })
            invoice_due[invoice_id] -= amount
            remaining[payment_id] -= amount

        for invoice in eligible_invoices:
            for payment in ordered_payments:
                target = payment_targets.get(payment["payment_id"])
                if target and target["invoice_id"] == invoice["invoice_id"]:
                    allocate(payment, invoice, "EXACT_REFERENCE", {
                        "policy": payload.matching_policy,
                        "matched_references": target["references"],
                    })

        fallback_payments = [
            payment for payment in ordered_payments
            if payment["payment_id"] not in payment_targets
            and payment["payment_id"] not in ambiguous_payment_ids
            and payment["payment_id"] not in reserved_payment_ids
        ]
        if policy["fifo_fallback"]:
            for invoice in eligible_invoices:
                for payment in fallback_payments:
                    allocate(payment, invoice, "APPROVED_FIFO_FALLBACK", {
                        "policy": payload.matching_policy,
                        "fallback_approved_by_policy": True,
                        "invoice_due_date": invoice["due_date"],
                        "payment_received_at": payment["received_at"],
                        "ordering": "invoice_due_date_then_payment_received_at",
                    })
        elif fallback_payments:
            exceptions.extend({"code": "NO_REFERENCE_MATCH", "payment_id": p["payment_id"], "unapplied_amount": money(remaining[p["payment_id"]])} for p in fallback_payments if remaining[p["payment_id"]] > 0)

        for invoice in eligible_invoices:
            due = invoice_due[invoice["invoice_id"]]
            if due > 0 and not ordered_payments:
                exceptions.append({"code": "NO_PAYMENT_FOUND", "invoice_id": invoice["invoice_id"], "amount_due": money(due)})
            elif due > 0 and ordered_payments:
                exceptions.append({"code": "AMOUNT_MISMATCH", "invoice_id": invoice["invoice_id"], "amount_due": money(due)})

        unmatched = sum(invoice_due.values(), Decimal("0.00"))
        unapplied = sum((max(Decimal("0.00"), amount) for amount in remaining.values()), Decimal("0.00"))
        if unapplied > 0 and allocations:
            code = "OVERPAYMENT" if unmatched == 0 else "UNALLOCATED_PAYMENT"
            exceptions.append({"code": code, "unapplied_amount": money(unapplied)})
        if any(p["status"] == "DUPLICATE_SUSPECTED" for p in payments):
            exceptions.append({"code": "DUPLICATE_PAYMENT_SUSPECTED", "payment_ids": [p["payment_id"] for p in payments if p["status"] == "DUPLICATE_SUSPECTED"]})
        status_value = "MATCHED" if allocations and unmatched == 0 and unapplied == 0 and not exceptions else "PARTIAL" if allocations else "EXCEPTION"
        reconciliation_id, timestamp = str(uuid4()), now()
        values = {
            "reconciliation_id": reconciliation_id, "investigation_id": str(payload.investigation_id),
            "customer_id": str(payload.customer_id), "status": status_value, "currency": currency,
            "invoice_ids": json_value([str(x) for x in payload.invoice_ids]),
            "payment_ids": json_value([str(x) for x in payload.payment_ids]),
            "allocations": json_value(allocations), "unmatched_invoice_amount": money(unmatched),
            "unapplied_payment_amount": money(unapplied), "exceptions": json_value(exceptions),
            "matching_rule_version": payload.matching_policy, "approval": None,
            "created_at": timestamp, "updated_at": timestamp, "version": 1,
        }
        with self.repository.transaction() as connection:
            self.repository.insert(connection, "reconciliations", values)
            self._record_audit(connection, "RECONCILIATION", reconciliation_id, "CALCULATED", actor=actor, details={"status": status_value, "rule_version": payload.matching_policy}, correlation_id=investigation["correlation_id"])
        logger.info("reconciliation_calculated", extra={"reconciliation_id": reconciliation_id, "status": status_value})
        return self.get_reconciliation(reconciliation_id)

    def _already_allocated(self, payment_id):
        rows = self.repository.many("SELECT amount FROM allocation_ledger WHERE payment_id = ?", (payment_id,))
        return sum((as_decimal(row["amount"]) for row in rows), Decimal("0.00"))

    def get_reconciliation(self, reconciliation_id):
        row = self.repository.one("SELECT * FROM reconciliations WHERE reconciliation_id = ?", (str(reconciliation_id),))
        if not row:
            self._not_found("reconciliation", reconciliation_id)
        for field in ("invoice_ids", "payment_ids", "allocations", "exceptions", "approval"):
            row[field] = json.loads(row[field]) if row[field] else None
        return row

    def list_reconciliations(self, investigation_id=None, customer_id=None, limit=100, offset=0):
        clauses, params = [], []
        if investigation_id:
            clauses.append("investigation_id = ?"); params.append(str(investigation_id))
        if customer_id:
            clauses.append("customer_id = ?"); params.append(str(customer_id))
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        params.extend([limit, offset])
        rows = self.repository.many(f"SELECT * FROM reconciliations{where} ORDER BY created_at DESC LIMIT ? OFFSET ?", params)
        return [self._decode_reconciliation(row) for row in rows]

    @staticmethod
    def _decode_reconciliation(row):
        for field in ("invoice_ids", "payment_ids", "allocations", "exceptions", "approval"):
            row[field] = json.loads(row[field]) if row[field] else None
        return row

    def approve_reconciliation(self, reconciliation_id, payload: ApprovalRequest, actor="system"):
        with self.repository.transaction() as connection:
            rec = connection.execute("SELECT status, version FROM reconciliations WHERE reconciliation_id = ?", (str(reconciliation_id),)).fetchone()
            if rec is None:
                self._not_found("reconciliation", reconciliation_id)
            if rec["version"] != payload.expected_version:
                raise DomainError("VERSION_CONFLICT", "Reconciliation changed after it was read.", 409, {"expected_version": payload.expected_version, "current_version": rec["version"]})
            if rec["status"] not in {"MATCHED", "PARTIAL", "EXCEPTION"}:
                raise DomainError("INVALID_RECONCILIATION_STATE", "Reconciliation is not awaiting approval.", 409, {"status": rec["status"]})
            creator = connection.execute("SELECT actor FROM audit_events WHERE entity_type = 'RECONCILIATION' AND entity_id = ? AND action = 'CALCULATED' ORDER BY occurred_at LIMIT 1", (str(reconciliation_id),)).fetchone()
            if creator and creator["actor"] == actor:
                raise DomainError("SELF_APPROVAL_FORBIDDEN", "The reconciliation initiator cannot approve its allocations.", 403)
            approval = {"approved_by": actor, "reason": payload.reason, "approved_at": now()}
            self.repository.update(connection, "reconciliations", "reconciliation_id", str(reconciliation_id), {"status": "APPROVED", "approval": json_value(approval), "updated_at": now(), "version": rec["version"] + 1})
            self._record_audit(connection, "RECONCILIATION", reconciliation_id, "APPROVED", actor=actor, details={"reason": payload.reason})
        return self.get_reconciliation(reconciliation_id)

    def post_reconciliation(self, reconciliation_id, actor="system"):
        rec = self.get_reconciliation(reconciliation_id)
        if rec["status"] != "APPROVED" or not rec["approval"]:
            raise DomainError("APPROVAL_REQUIRED", "Human approval is required before posting allocations.", 403)
        if rec["approval"]["approved_by"] == actor:
            raise DomainError("SEPARATION_OF_DUTIES_REQUIRED", "A different authorized user must post the approved reconciliation.", 403)
        timestamp = now()
        with self.repository.transaction() as connection:
            current = connection.execute("SELECT status, version FROM reconciliations WHERE reconciliation_id = ?", (str(reconciliation_id),)).fetchone()
            if current["status"] != "APPROVED":
                raise DomainError("INVALID_RECONCILIATION_STATE", "Reconciliation is not approved.", 409)
            if current["version"] != rec["version"]:
                raise DomainError("VERSION_CONFLICT", "Reconciliation changed after approval was read.", 409)
            investigation = connection.execute("SELECT correlation_id FROM investigations WHERE investigation_id = ?", (rec["investigation_id"],)).fetchone()
            payment_totals = {}
            invoice_totals = {}
            for allocation in rec["allocations"]:
                amount = as_decimal(allocation["amount"])
                payment = connection.execute("SELECT amount FROM payments WHERE payment_id = ?", (allocation["payment_id"],)).fetchone()
                invoice = connection.execute("SELECT total_amount, amount_paid FROM invoices WHERE invoice_id = ?", (allocation["invoice_id"],)).fetchone()
                if payment is None or invoice is None:
                    raise DomainError("ALLOCATION_ENTITY_MISSING", "Payment or invoice no longer exists.", 409)
                payment_total = payment_totals.get(allocation["payment_id"], Decimal("0.00"))
                if allocation["payment_id"] not in payment_totals:
                    existing = connection.execute("SELECT amount FROM allocation_ledger WHERE payment_id = ?", (allocation["payment_id"],)).fetchall()
                    payment_total = sum((as_decimal(row["amount"]) for row in existing), Decimal("0.00"))
                invoice_total = invoice_totals.get(allocation["invoice_id"], Decimal("0.00"))
                if allocation["invoice_id"] not in invoice_totals:
                    invoice_total = as_decimal(invoice["amount_paid"])
                if payment_total + amount > as_decimal(payment["amount"]):
                    raise DomainError("PAYMENT_OVERALLOCATED", "Allocation exceeds the payment's unapplied amount.", 409, {"payment_id": allocation["payment_id"]})
                if invoice_total + amount > as_decimal(invoice["total_amount"]):
                    raise DomainError("INVOICE_OVERALLOCATED", "Allocation exceeds the invoice balance.", 409, {"invoice_id": allocation["invoice_id"]})
                payment_totals[allocation["payment_id"]] = payment_total + amount
                invoice_totals[allocation["invoice_id"]] = invoice_total + amount
                connection.execute("INSERT INTO allocation_ledger (allocation_id, reconciliation_id, payment_id, invoice_id, amount, currency, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)", (str(uuid4()), str(reconciliation_id), allocation["payment_id"], allocation["invoice_id"], allocation["amount"], allocation["currency"], timestamp))
                new_paid = invoice_totals[allocation["invoice_id"]]
                balance = max(Decimal("0.00"), as_decimal(invoice["total_amount"]) - new_paid)
                new_status = "PAID" if balance == 0 else "PARTIALLY_PAID"
                connection.execute("UPDATE invoices SET amount_paid = ?, balance_due = ?, status = ?, updated_at = ?, version = version + 1 WHERE invoice_id = ?", (money(new_paid), money(balance), new_status, timestamp, allocation["invoice_id"]))
            for payment_id in rec["payment_ids"]:
                remaining = connection.execute("SELECT amount FROM payments WHERE payment_id = ?", (payment_id,)).fetchone()
                allocated_rows = connection.execute("SELECT amount FROM allocation_ledger WHERE payment_id = ?", (payment_id,)).fetchall()
                allocated = sum((as_decimal(row["amount"]) for row in allocated_rows), Decimal("0.00"))
                new_payment_status = "APPLIED" if allocated >= as_decimal(remaining["amount"]) else "PARTIALLY_APPLIED" if allocated > 0 else "UNAPPLIED"
                connection.execute("UPDATE payments SET status = ?, updated_at = ?, version = version + 1 WHERE payment_id = ? AND status != 'DUPLICATE_SUSPECTED'", (new_payment_status, timestamp, payment_id))
            connection.execute("UPDATE reconciliations SET status = 'POSTED', updated_at = ?, version = version + 1 WHERE reconciliation_id = ?", (timestamp, str(reconciliation_id)))
            self._record_audit(connection, "RECONCILIATION", reconciliation_id, "POSTED", actor=actor, details={
                "allocations": [
                    {"payment_id": item["payment_id"], "invoice_id": item["invoice_id"], "amount": item["amount"], "currency": item["currency"]}
                    for item in rec["allocations"]
                ],
                "approved_by": rec["approval"]["approved_by"],
            }, correlation_id=investigation["correlation_id"] if investigation else None)
        logger.info("reconciliation_posted", extra={"reconciliation_id": str(reconciliation_id)})
        return self.get_reconciliation(reconciliation_id)
