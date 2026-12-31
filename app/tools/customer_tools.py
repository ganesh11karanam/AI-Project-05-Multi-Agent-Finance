# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

"""Read-only customer lookups through FinanceBackendClient."""


class CustomerTools:
    def __init__(self, backend):
        self.backend = backend

    def get_customer(self, identifier: str):
        return self.backend.find_customer(identifier)
