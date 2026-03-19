"""FastAPI app — 3 endpoints + static dashboard."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse

from app.data_generator import generate_data
from app.models import (
    GenerateRequest,
    GenerateSummary,
    ReconcileRequest,
    ReconciliationReport,
)
from app.reconciliation_engine import reconcile

app = FastAPI(
    title="Payment Reconciliation System",
    description="Explanation-first reconciliation: why don't the books balance?",
    version="1.0.0",
)

# In-memory store (no database needed)
_store: dict = {
    "transactions": [],
    "settlements": [],
    "planted": None,
    "last_report": None,
}


@app.post("/api/generate", response_model=GenerateSummary)
def generate_synthetic_data(req: GenerateRequest) -> GenerateSummary:
    """Generate synthetic transaction + settlement data with planted gaps."""
    data = generate_data(
        month_key=req.month_key,
        num_transactions=req.num_transactions,
        seed=req.seed,
    )
    _store["transactions"] = data.transactions
    _store["settlements"] = data.settlements
    _store["planted"] = data.planted

    return GenerateSummary(
        month_key=req.month_key,
        num_transactions=len(data.transactions),
        num_settlements=len(data.settlements),
        planted_gaps={
            "cross_month": len(data.planted.cross_month_refs),
            "rounding": len(data.planted.rounding_refs),
            "duplicates": len(data.planted.duplicate_refs),
            "orphan_refunds": len(data.planted.orphan_refund_refs),
        },
    )


@app.post("/api/reconcile", response_model=ReconciliationReport)
def run_reconciliation(req: ReconcileRequest) -> ReconciliationReport:
    """Run reconciliation engine and return explanation report."""
    report = reconcile(
        transactions=_store["transactions"],
        settlements=_store["settlements"],
        month_key=req.month_key,
        settlement_window_days=req.settlement_window_days,
    )
    _store["last_report"] = report
    return report


@app.get("/api/report", response_model=ReconciliationReport | None)
def get_last_report():
    """Return the last generated reconciliation report."""
    return _store["last_report"]


# Serve static dashboard
static_dir = Path(__file__).parent / "static"
app.mount("/", StaticFiles(directory=str(static_dir), html=True), name="static")
