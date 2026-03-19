from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import Enum
from pydantic import BaseModel, Field


class TransactionType(str, Enum):
    PAYMENT = "payment"
    REFUND = "refund"


class GapType(str, Enum):
    CROSS_MONTH = "cross_month_settlement"
    ROUNDING = "rounding_drift"
    DUPLICATE = "duplicate_entry"
    ORPHAN_REFUND = "orphan_refund"
    MISSING_SETTLEMENT = "missing_settlement"


class Severity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


# --- Core Data Models ---


class Transaction(BaseModel):
    transaction_ref: str
    amount: float
    currency: str = "USD"
    customer_id: str
    merchant_id: str
    transaction_type: TransactionType
    original_transaction_ref: str | None = None
    created_at: datetime
    month_key: str  # e.g. "2026-02"


class Settlement(BaseModel):
    settlement_ref: str
    transaction_ref: str
    settled_amount: float
    settlement_date: datetime
    bank_batch_id: str
    month_key: str


# --- Reconciliation Output Models ---


class GapDetail(BaseModel):
    gap_type: GapType
    transaction_ref: str | None = None
    settlement_ref: str | None = None
    expected_amount: float | None = None
    actual_amount: float | None = None
    difference: float | None = None
    description: str


class GapExplanation(BaseModel):
    cause: str  # human-readable name e.g. "Cross-month settlements"
    gap_type: GapType
    impact: float  # $ contribution to total difference
    count: int
    explanation: str  # e.g. "3 transactions from Feb 27-28 settled Mar 1-2"
    severity: Severity
    priority: int  # 1 = investigate first
    details: list[GapDetail] = Field(default_factory=list)


class ReconciliationReport(BaseModel):
    status: str  # "BALANCED" | "NOT BALANCED"
    month_key: str
    run_at: datetime
    platform_total: float
    bank_total: float
    net_difference: float
    explained_difference: float
    unexplained_difference: float
    pct_explained: float  # 0-100
    total_transactions: int
    total_settlements: int
    matched_count: int
    summary: str  # 1-line human-readable summary of findings
    gaps_by_cause: list[GapExplanation]  # sorted by |impact| desc


# --- Data Generator Metadata ---


class PlantedGaps(BaseModel):
    cross_month_refs: list[str]
    rounding_refs: list[str]
    rounding_diffs: list[float]
    duplicate_refs: list[str]
    orphan_refund_refs: list[str]


class GeneratedData(BaseModel):
    transactions: list[Transaction]
    settlements: list[Settlement]
    planted: PlantedGaps


# --- API Request/Response Models ---


class GenerateRequest(BaseModel):
    month_key: str = "2026-02"
    num_transactions: int = 500
    seed: int = 42


class ReconcileRequest(BaseModel):
    month_key: str = "2026-02"
    settlement_window_days: int = 2


class GenerateSummary(BaseModel):
    month_key: str
    num_transactions: int
    num_settlements: int
    planted_gaps: dict[str, int]
