# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

import sqlite3

import pytest

from app.database import Database, SCHEMA_VERSION


def test_initial_backend_database_is_migrated_without_losing_rows(tmp_path):
    path = tmp_path / "legacy.db"
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        CREATE TABLE customers (
            customer_id TEXT PRIMARY KEY, customer_number TEXT NOT NULL UNIQUE,
            legal_name TEXT NOT NULL, display_name TEXT, status TEXT NOT NULL,
            primary_currency TEXT NOT NULL, payment_terms_days INTEGER NOT NULL,
            billing_email TEXT, external_references TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE invoices (
            invoice_id TEXT PRIMARY KEY, invoice_number TEXT NOT NULL UNIQUE,
            customer_id TEXT NOT NULL REFERENCES customers(customer_id),
            issue_date TEXT NOT NULL, due_date TEXT NOT NULL, currency TEXT NOT NULL,
            subtotal TEXT NOT NULL, tax_amount TEXT NOT NULL, total_amount TEXT NOT NULL,
            amount_paid TEXT NOT NULL DEFAULT '0.00', balance_due TEXT NOT NULL,
            status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            version INTEGER NOT NULL DEFAULT 1
        );
        INSERT INTO customers VALUES ('legacy-customer','LEGACY-1','Legacy Ltd',NULL,'ACTIVE','USD',30,NULL,'{}','2026-01-01T00:00:00+00:00','2026-01-01T00:00:00+00:00',1);
        INSERT INTO invoices VALUES ('legacy-invoice','LEGACY-I','legacy-customer','2026-01-01','2026-02-01','USD','10.00','0.00','10.00','0.00','10.00','DRAFT','2026-01-01T00:00:00+00:00','2026-01-01T00:00:00+00:00',1);
        """
    )
    connection.commit()
    connection.close()

    database = Database(str(path))
    connection = database.connect()
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        assert connection.execute("SELECT customer_number FROM customers WHERE customer_id='legacy-customer'").fetchone()[0] == "LEGACY-1"
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(invoices)").fetchall()}
        assert "approval" in columns
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("INSERT INTO customers (customer_id,customer_number,legal_name,status,primary_currency,payment_terms_days,created_at,updated_at) VALUES ('bad','BAD','Bad','UNKNOWN','USD',30,'now','now')")
    finally:
        connection.close()
        database.close()
