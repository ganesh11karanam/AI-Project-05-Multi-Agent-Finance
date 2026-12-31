# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

import os
import sqlite3
from pathlib import Path
from uuid import uuid4


SCHEMA_VERSION = 2


class Database:
    """App-scoped SQLite database. Each operation receives its own connection."""

    def __init__(self, database_path: str | None = None):
        configured = database_path or os.getenv("FINANCE_DATABASE_PATH", "data/finance.db")
        self.path = str(configured)
        self._is_memory = self.path == ":memory:"
        if self._is_memory:
            self._dsn = f"file:finance-{uuid4().hex}?mode=memory&cache=shared"
            self._uri = True
            self._keeper = self._connect()
        else:
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
            self._dsn = self.path
            self._uri = False
            self._keeper = None
        self.initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self._dsn, timeout=15, check_same_thread=False, uri=self._uri)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 15000")
        return connection

    def connect(self) -> sqlite3.Connection:
        return self._connect()

    def initialize(self) -> None:
        connection = self._keeper or self._connect()
        try:
            if not self._is_memory:
                connection.execute("PRAGMA journal_mode = WAL")
                connection.execute("PRAGMA synchronous = NORMAL")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS customers (
                    customer_id TEXT PRIMARY KEY,
                    customer_number TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    legal_name TEXT NOT NULL CHECK (length(trim(legal_name)) > 0),
                    display_name TEXT,
                    status TEXT NOT NULL CHECK (status IN ('ACTIVE','INACTIVE','ON_HOLD','CLOSED')),
                    primary_currency TEXT NOT NULL CHECK (length(primary_currency) = 3 AND primary_currency GLOB '[A-Z][A-Z][A-Z]'),
                    payment_terms_days INTEGER NOT NULL CHECK (payment_terms_days >= 0),
                    billing_email TEXT,
                    external_references TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0)
                );
                CREATE TABLE IF NOT EXISTS invoices (
                    invoice_id TEXT PRIMARY KEY,
                    invoice_number TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    customer_id TEXT NOT NULL REFERENCES customers(customer_id),
                    issue_date TEXT NOT NULL,
                    due_date TEXT NOT NULL CHECK (due_date >= issue_date),
                    currency TEXT NOT NULL CHECK (length(currency) = 3 AND currency GLOB '[A-Z][A-Z][A-Z]'),
                    subtotal TEXT NOT NULL,
                    tax_amount TEXT NOT NULL,
                    total_amount TEXT NOT NULL,
                    amount_paid TEXT NOT NULL DEFAULT '0.00',
                    balance_due TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('DRAFT','ISSUED','PARTIALLY_PAID','PAID','OVERDUE','VOID','DISPUTED')),
                    approval TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0)
                );
                CREATE TABLE IF NOT EXISTS payments (
                    payment_id TEXT PRIMARY KEY,
                    payment_reference TEXT NOT NULL,
                    customer_id TEXT NOT NULL REFERENCES customers(customer_id),
                    amount TEXT NOT NULL CHECK (CAST(amount AS NUMERIC) > 0),
                    currency TEXT NOT NULL CHECK (length(currency) = 3 AND currency GLOB '[A-Z][A-Z][A-Z]'),
                    received_at TEXT NOT NULL,
                    method TEXT NOT NULL CHECK (method IN ('BANK_TRANSFER','CARD','CHECK','CASH','OTHER')),
                    status TEXT NOT NULL CHECK (status IN ('RECORDED','UNAPPLIED','PARTIALLY_APPLIED','APPLIED','DUPLICATE_SUSPECTED','REFUNDED','VOID')),
                    bank_reference TEXT,
                    duplicate_of_payment_id TEXT REFERENCES payments(payment_id),
                    idempotency_key TEXT NOT NULL UNIQUE,
                    request_fingerprint TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0)
                );
                CREATE TABLE IF NOT EXISTS investigations (
                    investigation_id TEXT PRIMARY KEY,
                    customer_id TEXT NOT NULL REFERENCES customers(customer_id),
                    purpose TEXT NOT NULL,
                    mode TEXT NOT NULL CHECK (mode IN ('READ_ONLY')),
                    status TEXT NOT NULL CHECK (status IN ('COMPLETED','FAILED')),
                    initiated_by TEXT NOT NULL,
                    entity_refs TEXT NOT NULL,
                    findings TEXT NOT NULL DEFAULT '[]',
                    correlation_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0)
                );
                CREATE TABLE IF NOT EXISTS reconciliations (
                    reconciliation_id TEXT PRIMARY KEY,
                    investigation_id TEXT NOT NULL REFERENCES investigations(investigation_id),
                    customer_id TEXT NOT NULL REFERENCES customers(customer_id),
                    status TEXT NOT NULL CHECK (status IN ('OPEN','MATCHED','PARTIAL','EXCEPTION','APPROVED','REJECTED','POSTED')),
                    currency TEXT NOT NULL,
                    invoice_ids TEXT NOT NULL,
                    payment_ids TEXT NOT NULL,
                    allocations TEXT NOT NULL,
                    unmatched_invoice_amount TEXT NOT NULL,
                    unapplied_payment_amount TEXT NOT NULL,
                    exceptions TEXT NOT NULL,
                    matching_rule_version TEXT NOT NULL CHECK (matching_rule_version IN ('EXACT_REFERENCE_ONLY_V1','EXACT_REFERENCE_THEN_FIFO_V1')),
                    approval TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0)
                );
                CREATE TABLE IF NOT EXISTS allocation_ledger (
                    allocation_id TEXT PRIMARY KEY,
                    reconciliation_id TEXT NOT NULL REFERENCES reconciliations(reconciliation_id),
                    payment_id TEXT NOT NULL REFERENCES payments(payment_id),
                    invoice_id TEXT NOT NULL REFERENCES invoices(invoice_id),
                    amount TEXT NOT NULL CHECK (CAST(amount AS NUMERIC) > 0),
                    currency TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(payment_id, invoice_id, reconciliation_id)
                );
                CREATE TABLE IF NOT EXISTS audit_events (
                    event_id TEXT PRIMARY KEY,
                    entity_type TEXT NOT NULL,
                    entity_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    details TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    correlation_id TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_invoice_customer_due ON invoices(customer_id, due_date, invoice_id);
                CREATE INDEX IF NOT EXISTS idx_payment_customer_received ON payments(customer_id, received_at, payment_id);
                CREATE INDEX IF NOT EXISTS idx_audit_entity_time ON audit_events(entity_type, entity_id, occurred_at);
                CREATE UNIQUE INDEX IF NOT EXISTS idx_customer_number_nocase ON customers(customer_number COLLATE NOCASE);
                CREATE UNIQUE INDEX IF NOT EXISTS idx_invoice_number_nocase ON invoices(invoice_number COLLATE NOCASE);
                CREATE TRIGGER IF NOT EXISTS trg_customer_domain_insert BEFORE INSERT ON customers
                WHEN NEW.status NOT IN ('ACTIVE','INACTIVE','ON_HOLD','CLOSED') OR NEW.payment_terms_days < 0
                  OR length(NEW.primary_currency) != 3 OR NEW.primary_currency GLOB '*[^A-Z]*'
                BEGIN SELECT RAISE(ABORT, 'customer domain constraint'); END;
                CREATE TRIGGER IF NOT EXISTS trg_customer_domain_update BEFORE UPDATE ON customers
                WHEN NEW.status NOT IN ('ACTIVE','INACTIVE','ON_HOLD','CLOSED') OR NEW.payment_terms_days < 0
                  OR length(NEW.primary_currency) != 3 OR NEW.primary_currency GLOB '*[^A-Z]*'
                BEGIN SELECT RAISE(ABORT, 'customer domain constraint'); END;
                CREATE TRIGGER IF NOT EXISTS trg_invoice_domain_insert BEFORE INSERT ON invoices
                WHEN NEW.status NOT IN ('DRAFT','ISSUED','PARTIALLY_PAID','PAID','OVERDUE','VOID','DISPUTED')
                  OR length(NEW.currency) != 3 OR NEW.currency GLOB '*[^A-Z]*'
                  OR CAST(NEW.subtotal AS NUMERIC) < 0 OR CAST(NEW.tax_amount AS NUMERIC) < 0
                  OR CAST(NEW.total_amount AS NUMERIC) < 0 OR CAST(NEW.amount_paid AS NUMERIC) < 0
                  OR CAST(NEW.balance_due AS NUMERIC) < 0
                BEGIN SELECT RAISE(ABORT, 'invoice domain constraint'); END;
                CREATE TRIGGER IF NOT EXISTS trg_invoice_domain_update BEFORE UPDATE ON invoices
                WHEN NEW.status NOT IN ('DRAFT','ISSUED','PARTIALLY_PAID','PAID','OVERDUE','VOID','DISPUTED')
                  OR length(NEW.currency) != 3 OR NEW.currency GLOB '*[^A-Z]*'
                  OR CAST(NEW.subtotal AS NUMERIC) < 0 OR CAST(NEW.tax_amount AS NUMERIC) < 0
                  OR CAST(NEW.total_amount AS NUMERIC) < 0 OR CAST(NEW.amount_paid AS NUMERIC) < 0
                  OR CAST(NEW.balance_due AS NUMERIC) < 0
                BEGIN SELECT RAISE(ABORT, 'invoice domain constraint'); END;
                CREATE TRIGGER IF NOT EXISTS trg_payment_domain_insert BEFORE INSERT ON payments
                WHEN NEW.status NOT IN ('RECORDED','UNAPPLIED','PARTIALLY_APPLIED','APPLIED','DUPLICATE_SUSPECTED','REFUNDED','VOID')
                  OR NEW.method NOT IN ('BANK_TRANSFER','CARD','CHECK','CASH','OTHER')
                  OR length(NEW.currency) != 3 OR NEW.currency GLOB '*[^A-Z]*'
                  OR CAST(NEW.amount AS NUMERIC) <= 0
                BEGIN SELECT RAISE(ABORT, 'payment domain constraint'); END;
                CREATE TRIGGER IF NOT EXISTS trg_payment_domain_update BEFORE UPDATE ON payments
                WHEN NEW.status NOT IN ('RECORDED','UNAPPLIED','PARTIALLY_APPLIED','APPLIED','DUPLICATE_SUSPECTED','REFUNDED','VOID')
                  OR NEW.method NOT IN ('BANK_TRANSFER','CARD','CHECK','CASH','OTHER')
                  OR length(NEW.currency) != 3 OR NEW.currency GLOB '*[^A-Z]*'
                  OR CAST(NEW.amount AS NUMERIC) <= 0
                BEGIN SELECT RAISE(ABORT, 'payment domain constraint'); END;
                CREATE TRIGGER IF NOT EXISTS trg_allocation_domain_insert BEFORE INSERT ON allocation_ledger
                WHEN CAST(NEW.amount AS NUMERIC) <= 0 OR NOT EXISTS (
                    SELECT 1 FROM invoices i JOIN payments p ON p.payment_id = NEW.payment_id
                    WHERE i.invoice_id = NEW.invoice_id AND i.customer_id = p.customer_id
                      AND i.currency = p.currency AND NEW.currency = i.currency
                )
                BEGIN SELECT RAISE(ABORT, 'allocation domain constraint'); END;
                CREATE TRIGGER IF NOT EXISTS trg_reconciliation_domain_insert BEFORE INSERT ON reconciliations
                WHEN NEW.status NOT IN ('OPEN','MATCHED','PARTIAL','EXCEPTION','APPROVED','REJECTED','POSTED')
                  OR NEW.matching_rule_version NOT IN ('EXACT_REFERENCE_ONLY_V1','EXACT_REFERENCE_THEN_FIFO_V1')
                BEGIN SELECT RAISE(ABORT, 'reconciliation domain constraint'); END;
                """
            )
            # Retain compatibility with databases created by the initial backend schema.
            invoice_columns = {row["name"] for row in connection.execute("PRAGMA table_info(invoices)").fetchall()}
            if "approval" not in invoice_columns:
                connection.execute("ALTER TABLE invoices ADD COLUMN approval TEXT")
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        finally:
            if connection is not self._keeper:
                connection.close()

    def close(self) -> None:
        if self._keeper is not None:
            self._keeper.close()
            self._keeper = None
