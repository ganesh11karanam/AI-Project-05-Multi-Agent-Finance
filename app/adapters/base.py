# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

from typing import Protocol


class FinanceSystemAdapter(Protocol):
    """Boundary for local finance persistence or a future Oracle Fusion adapter."""

    def get_customer(self, customer_id: str): ...

    def get_invoice(self, invoice_id: str): ...

    def get_payment(self, payment_id: str): ...
