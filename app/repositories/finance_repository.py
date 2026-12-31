# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

import json
import sqlite3
from contextlib import closing, contextmanager

from app.database import Database


class FinanceRepository:
    def __init__(self, database: Database):
        self.database = database

    @contextmanager
    def transaction(self):
        connection = self.database.connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def one(self, sql, params=()):
        with closing(self.database.connect()) as connection:
            row = connection.execute(sql, params).fetchone()
            return dict(row) if row else None

    def many(self, sql, params=()):
        with closing(self.database.connect()) as connection:
            return [dict(row) for row in connection.execute(sql, params).fetchall()]

    @staticmethod
    def insert(connection: sqlite3.Connection, table: str, values: dict):
        columns = ", ".join(values)
        placeholders = ", ".join("?" for _ in values)
        connection.execute(f"INSERT INTO {table} ({columns}) VALUES ({placeholders})", tuple(values.values()))

    @staticmethod
    def update(connection: sqlite3.Connection, table: str, primary_key: str, entity_id: str, values: dict):
        assignments = ", ".join(f"{column} = ?" for column in values)
        connection.execute(f"UPDATE {table} SET {assignments} WHERE {primary_key} = ?", (*values.values(), entity_id))


def json_value(value):
    return json.dumps(value, separators=(",", ":"), sort_keys=True)


def decode_json_fields(row, fields):
    if row is None:
        return None
    for field in fields:
        row[field] = json.loads(row[field]) if row.get(field) is not None else None
    return row
