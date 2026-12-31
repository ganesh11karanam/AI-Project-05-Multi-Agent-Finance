# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def money(value: Decimal) -> str:
    return format(value.quantize(Decimal("0.01")), ".2f")


class APIModel(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


class CustomerCreate(APIModel):
    customer_number: str = Field(min_length=1, max_length=64)
    legal_name: str = Field(min_length=1, max_length=255)
    display_name: Optional[str] = Field(default=None, max_length=255)
    status: str = "ACTIVE"
    primary_currency: str = Field(default="USD", min_length=3, max_length=3)
    payment_terms_days: int = Field(default=30, ge=0, le=3650)
    billing_email: Optional[str] = Field(default=None, max_length=320)

    @field_validator("status")
    @classmethod
    def customer_status_valid(cls, value):
        if value not in {"ACTIVE", "INACTIVE", "ON_HOLD", "CLOSED"}:
            raise ValueError("status must be ACTIVE, INACTIVE, ON_HOLD, or CLOSED")
        return value

    @field_validator("primary_currency")
    @classmethod
    def currency_upper(cls, value):
        value = value.upper()
        if not value.isascii() or not value.isalpha():
            raise ValueError("currency must be a 3-letter code")
        return value


class CustomerUpdate(APIModel):
    expected_version: int = Field(ge=1)
    legal_name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    display_name: Optional[str] = Field(default=None, max_length=255)
    status: Optional[str] = None
    primary_currency: Optional[str] = Field(default=None, min_length=3, max_length=3)
    payment_terms_days: Optional[int] = Field(default=None, ge=0, le=3650)
    billing_email: Optional[str] = Field(default=None, max_length=320)

    @field_validator("status")
    @classmethod
    def customer_status_valid(cls, value):
        if value is not None and value not in {"ACTIVE", "INACTIVE", "ON_HOLD", "CLOSED"}:
            raise ValueError("invalid customer status")
        return value

    @field_validator("primary_currency")
    @classmethod
    def currency_valid(cls, value):
        if value is not None:
            value = value.upper()
            if len(value) != 3 or not value.isascii() or not value.isalpha():
                raise ValueError("currency must be a 3-letter code")
        return value


class CustomerResponse(APIModel):
    customer_id: UUID
    customer_number: str
    legal_name: str
    display_name: Optional[str]
    status: str
    primary_currency: str
    payment_terms_days: int
    billing_email: Optional[str]
    external_references: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
    version: int


class InvoiceCreate(APIModel):
    invoice_number: str = Field(min_length=1, max_length=64)
    customer_id: UUID
    issue_date: date
    due_date: date
    currency: str = Field(min_length=3, max_length=3)
    subtotal: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    tax_amount: Decimal = Field(default=Decimal("0.00"), ge=0, max_digits=14, decimal_places=2)

    @field_validator("subtotal", "tax_amount", mode="before")
    @classmethod
    def amounts_must_be_decimal_strings(cls, value):
        if not isinstance(value, (str, Decimal)) or isinstance(value, bool):
            raise ValueError("financial amounts must be JSON decimal strings")
        return value

    @field_validator("currency")
    @classmethod
    def currency_upper(cls, value):
        value = value.upper()
        if not value.isascii() or not value.isalpha():
            raise ValueError("currency must be a 3-letter code")
        return value

    @model_validator(mode="after")
    def dates_ordered(self):
        if self.due_date < self.issue_date:
            raise ValueError("due_date cannot precede issue_date")
        return self


class InvoiceResponse(APIModel):
    invoice_id: UUID
    invoice_number: str
    customer_id: UUID
    issue_date: date
    due_date: date
    currency: str
    subtotal: str
    tax_amount: str
    total_amount: str
    amount_paid: str
    balance_due: str
    status: str
    approval: Optional[dict[str, Any]] = None
    created_at: datetime
    updated_at: datetime
    version: int


class PaymentCreate(APIModel):
    payment_reference: str = Field(min_length=1, max_length=128)
    customer_id: UUID
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    currency: str = Field(min_length=3, max_length=3)
    received_at: datetime
    method: str
    bank_reference: Optional[str] = Field(default=None, max_length=128)

    @field_validator("amount", mode="before")
    @classmethod
    def amount_must_be_decimal_string(cls, value):
        if not isinstance(value, (str, Decimal)) or isinstance(value, bool):
            raise ValueError("financial amounts must be JSON decimal strings")
        return value

    @field_validator("currency")
    @classmethod
    def currency_upper(cls, value):
        value = value.upper()
        if not value.isascii() or not value.isalpha():
            raise ValueError("currency must be a 3-letter code")
        return value

    @field_validator("method")
    @classmethod
    def method_valid(cls, value):
        if value not in {"BANK_TRANSFER", "CARD", "CHECK", "CASH", "OTHER"}:
            raise ValueError("unsupported payment method")
        return value

    @field_validator("received_at")
    @classmethod
    def received_at_must_be_timezone_aware(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("received_at must include a timezone")
        return value.astimezone(timezone.utc)


class PaymentResponse(APIModel):
    payment_id: UUID
    payment_reference: str
    customer_id: UUID
    amount: str
    currency: str
    received_at: datetime
    method: str
    status: str
    bank_reference: Optional[str]
    duplicate_of_payment_id: Optional[UUID]
    created_at: datetime
    updated_at: datetime
    version: int


class InvestigationCreate(APIModel):
    customer_id: UUID
    purpose: str = Field(min_length=1, max_length=500)
    mode: Literal["READ_ONLY"] = "READ_ONLY"
    invoice_ids: list[UUID] = Field(default_factory=list, max_length=100)
    payment_ids: list[UUID] = Field(default_factory=list, max_length=100)

    @field_validator("invoice_ids", "payment_ids")
    @classmethod
    def unique_scope_ids(cls, value):
        if len(value) != len(set(value)):
            raise ValueError("investigation entity IDs must be unique")
        return value


class InvestigationResponse(APIModel):
    investigation_id: UUID
    customer_id: UUID
    purpose: str
    mode: str
    status: str
    initiated_by: str
    entity_refs: dict[str, list[str]]
    findings: list[dict[str, Any]]
    correlation_id: str
    created_at: datetime
    updated_at: datetime
    version: int


class ReconciliationCreate(APIModel):
    investigation_id: UUID
    customer_id: UUID
    invoice_ids: list[UUID] = Field(min_length=1, max_length=100)
    payment_ids: list[UUID] = Field(default_factory=list, max_length=100)
    matching_policy: Literal["EXACT_REFERENCE_ONLY_V1", "EXACT_REFERENCE_THEN_FIFO_V1"] = "EXACT_REFERENCE_ONLY_V1"

    @field_validator("invoice_ids", "payment_ids")
    @classmethod
    def unique_entity_ids(cls, value):
        if len(value) != len(set(value)):
            raise ValueError("reconciliation entity IDs must be unique")
        return value


class AllocationResponse(APIModel):
    payment_id: UUID
    invoice_id: UUID
    amount: str
    currency: str
    match_reason: str
    evidence: dict[str, Any]
    status: str


class ApprovalRequest(APIModel):
    reason: str = Field(min_length=1, max_length=500)
    expected_version: int = Field(ge=1)


class ReconciliationResponse(APIModel):
    reconciliation_id: UUID
    investigation_id: UUID
    customer_id: UUID
    status: str
    currency: str
    invoice_ids: list[UUID]
    payment_ids: list[UUID]
    allocations: list[AllocationResponse]
    unmatched_invoice_amount: str
    unapplied_payment_amount: str
    exceptions: list[dict[str, Any]]
    matching_rule_version: str
    approval: Optional[dict[str, Any]]
    created_at: datetime
    updated_at: datetime
    version: int
