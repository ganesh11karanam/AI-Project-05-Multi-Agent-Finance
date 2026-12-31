# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

"""Read-only payment lookups through FinanceBackendClient."""


class PaymentTools:
    def __init__(self, backend):
        self.backend = backend

    def list_customer_payments(self, customer_id: str):
        return self.backend.list_payments(customer_id)
