# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

"""Read-only reconciliation lookups through FinanceBackendClient."""


class ReconciliationTools:
    def __init__(self, backend):
        self.backend = backend

    def list_customer_reconciliations(self, customer_id: str):
        return self.backend.list_reconciliations(customer_id)
