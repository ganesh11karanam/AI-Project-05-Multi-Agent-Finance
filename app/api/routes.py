# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

from typing import Optional

from fastapi import APIRouter, Depends, Header, Query, Request, status

from app.models.schemas import (
    ApprovalRequest, CustomerCreate, CustomerResponse, CustomerUpdate,
    InvoiceCreate, InvoiceResponse, InvestigationCreate, InvestigationResponse,
    PaymentCreate, PaymentResponse, ReconciliationCreate, ReconciliationResponse,
)
from app.services.finance_service import FinanceService
from app.security.auth import Principal, READ_ROLES, require_roles

router = APIRouter()


def get_finance_service(request: Request) -> FinanceService:
    return request.app.state.finance_service


@router.post("/customers", response_model=CustomerResponse, status_code=status.HTTP_201_CREATED, tags=["customers"])
def create_customer(payload: CustomerCreate, principal: Principal = Depends(require_roles("finance_operator")), service: FinanceService = Depends(get_finance_service)):
    return service.create_customer(payload, actor=principal.user_id)


@router.get("/customers", response_model=list[CustomerResponse], tags=["customers"])
def list_customers(status_filter: Optional[str] = Query(default=None, alias="status"), limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0), principal: Principal = Depends(require_roles(*READ_ROLES)), service: FinanceService = Depends(get_finance_service)):
    return service.list_customers(status_filter, limit, offset)


@router.get("/customers/{customer_id}", response_model=CustomerResponse, tags=["customers"])
def get_customer(customer_id: str, principal: Principal = Depends(require_roles(*READ_ROLES)), service: FinanceService = Depends(get_finance_service)):
    return service.get_customer(customer_id)


@router.patch("/customers/{customer_id}", response_model=CustomerResponse, tags=["customers"])
def update_customer(customer_id: str, payload: CustomerUpdate, principal: Principal = Depends(require_roles("finance_operator")), service: FinanceService = Depends(get_finance_service)):
    return service.update_customer(customer_id, payload, actor=principal.user_id)


@router.post("/invoices", response_model=InvoiceResponse, status_code=status.HTTP_201_CREATED, tags=["invoices"])
def create_invoice(payload: InvoiceCreate, principal: Principal = Depends(require_roles("finance_operator")), service: FinanceService = Depends(get_finance_service)):
    return service.create_invoice(payload, actor=principal.user_id)


@router.get("/invoices", response_model=list[InvoiceResponse], tags=["invoices"])
def list_invoices(customer_id: Optional[str] = None, status_filter: Optional[str] = Query(default=None, alias="status"), limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0), principal: Principal = Depends(require_roles(*READ_ROLES)), service: FinanceService = Depends(get_finance_service)):
    return service.list_invoices(customer_id, status_filter, limit, offset)


@router.get("/invoices/{invoice_id}", response_model=InvoiceResponse, tags=["invoices"])
def get_invoice(invoice_id: str, principal: Principal = Depends(require_roles(*READ_ROLES)), service: FinanceService = Depends(get_finance_service)):
    return service.get_invoice(invoice_id)


@router.post("/invoices/{invoice_id}/issue", response_model=InvoiceResponse, tags=["invoices"])
def issue_invoice(invoice_id: str, payload: ApprovalRequest, principal: Principal = Depends(require_roles("finance_approver")), service: FinanceService = Depends(get_finance_service)):
    return service.issue_invoice(invoice_id, payload, actor=principal.user_id)


@router.post("/payments", response_model=PaymentResponse, status_code=status.HTTP_201_CREATED, tags=["payments"])
def create_payment(payload: PaymentCreate, idempotency_key: str = Header(alias="Idempotency-Key", min_length=1, max_length=200), principal: Principal = Depends(require_roles("finance_operator")), service: FinanceService = Depends(get_finance_service)):
    return service.create_payment(payload, idempotency_key, actor=principal.user_id)


@router.get("/payments", response_model=list[PaymentResponse], tags=["payments"])
def list_payments(customer_id: Optional[str] = None, status_filter: Optional[str] = Query(default=None, alias="status"), limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0), principal: Principal = Depends(require_roles(*READ_ROLES)), service: FinanceService = Depends(get_finance_service)):
    return service.list_payments(customer_id, status_filter, limit, offset)


@router.get("/payments/{payment_id}", response_model=PaymentResponse, tags=["payments"])
def get_payment(payment_id: str, principal: Principal = Depends(require_roles(*READ_ROLES)), service: FinanceService = Depends(get_finance_service)):
    return service.get_payment(payment_id)


@router.post("/investigations", response_model=InvestigationResponse, status_code=status.HTTP_201_CREATED, tags=["investigations"])
def create_investigation(payload: InvestigationCreate, principal: Principal = Depends(require_roles("finance_operator")), service: FinanceService = Depends(get_finance_service)):
    return service.create_investigation(payload, actor=principal.user_id)


@router.get("/investigations/{investigation_id}", response_model=InvestigationResponse, tags=["investigations"])
def get_investigation(investigation_id: str, principal: Principal = Depends(require_roles(*READ_ROLES)), service: FinanceService = Depends(get_finance_service)):
    return service.get_investigation(investigation_id)


@router.post("/reconciliations", response_model=ReconciliationResponse, status_code=status.HTTP_201_CREATED, tags=["reconciliations"])
def create_reconciliation(payload: ReconciliationCreate, principal: Principal = Depends(require_roles("finance_operator")), service: FinanceService = Depends(get_finance_service)):
    return service.create_reconciliation(payload, actor=principal.user_id)


@router.get("/reconciliations", response_model=list[ReconciliationResponse], tags=["reconciliations"])
def list_reconciliations(investigation_id: Optional[str] = None, customer_id: Optional[str] = None, limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0), principal: Principal = Depends(require_roles(*READ_ROLES)), service: FinanceService = Depends(get_finance_service)):
    return service.list_reconciliations(investigation_id, customer_id, limit, offset)


@router.get("/reconciliations/{reconciliation_id}", response_model=ReconciliationResponse, tags=["reconciliations"])
def get_reconciliation(reconciliation_id: str, principal: Principal = Depends(require_roles(*READ_ROLES)), service: FinanceService = Depends(get_finance_service)):
    return service.get_reconciliation(reconciliation_id)


@router.post("/reconciliations/{reconciliation_id}/approve", response_model=ReconciliationResponse, tags=["reconciliations"])
def approve_reconciliation(reconciliation_id: str, payload: ApprovalRequest, principal: Principal = Depends(require_roles("finance_approver")), service: FinanceService = Depends(get_finance_service)):
    return service.approve_reconciliation(reconciliation_id, payload, actor=principal.user_id)


@router.post("/reconciliations/{reconciliation_id}/post", response_model=ReconciliationResponse, tags=["reconciliations"])
def post_reconciliation(reconciliation_id: str, principal: Principal = Depends(require_roles("finance_poster")), service: FinanceService = Depends(get_finance_service)):
    return service.post_reconciliation(reconciliation_id, actor=principal.user_id)
