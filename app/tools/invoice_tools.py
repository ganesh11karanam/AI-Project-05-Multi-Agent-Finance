# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

"""Read-only invoice lookups through FinanceBackendClient."""


class InvoiceTools:
    def __init__(self, backend):
        self.backend = backend

    def list_customer_invoices(self, customer_id: str):
        return self.backend.list_invoices(customer_id)
