"""Synthetic data generator with deterministic, explicitly planted gap types."""

from __future__ import annotations

import random
from calendar import monthrange
from datetime import datetime, timedelta

from app.models import (
    GeneratedData,
    PlantedGaps,
    Settlement,
    Transaction,
    TransactionType,
)

MERCHANTS = ["MERCH-001", "MERCH-002", "MERCH-003"]
BATCH_PREFIX = "BATCH"


def _parse_month(month_key: str) -> tuple[int, int]:
    year, month = month_key.split("-")
    return int(year), int(month)


def _month_start(year: int, month: int) -> datetime:
    return datetime(year, month, 1)


def _month_end(year: int, month: int) -> datetime:
    _, last_day = monthrange(year, month)
    return datetime(year, month, last_day, 23, 59, 59)


def _next_month_key(month_key: str) -> str:
    year, month = _parse_month(month_key)
    if month == 12:
        return f"{year + 1}-01"
    return f"{year}-{month + 1:02d}"


def generate_data(
    month_key: str = "2026-02",
    num_transactions: int = 500,
    seed: int = 42,
) -> GeneratedData:
    """Generate synthetic transaction + settlement data with planted gaps.

    Gaps are planted explicitly (not probabilistically) to guarantee
    all 4 required gap types are always present in the output.
    """
    rng = random.Random(seed)
    year, month = _parse_month(month_key)
    m_start = _month_start(year, month)
    m_end = _month_end(year, month)
    month_days = (m_end - m_start).days + 1

    transactions: list[Transaction] = []
    settlements: list[Settlement] = []

    # --- Step 1: Generate clean baseline (matched pairs) ---
    for i in range(num_transactions):
        txn_ref = f"TXN-{i:04d}"
        amount = round(rng.uniform(10.0, 500.0), 2)
        day_offset = rng.randint(0, month_days - 1)
        created_at = m_start + timedelta(days=day_offset, hours=rng.randint(0, 23))
        customer_id = f"CUST-{rng.randint(1, 200):04d}"
        merchant_id = rng.choice(MERCHANTS)

        txn = Transaction(
            transaction_ref=txn_ref,
            amount=amount,
            customer_id=customer_id,
            merchant_id=merchant_id,
            transaction_type=TransactionType.PAYMENT,
            created_at=created_at,
            month_key=month_key,
        )
        transactions.append(txn)

        # Settlement arrives 1-2 days later
        settle_delay = rng.randint(1, 2)
        settle_date = created_at + timedelta(days=settle_delay)
        batch_day = settle_date.strftime("%Y%m%d")

        stl = Settlement(
            settlement_ref=f"STL-{i:04d}",
            transaction_ref=txn_ref,
            settled_amount=amount,  # exact match in baseline
            settlement_date=settle_date,
            bank_batch_id=f"{BATCH_PREFIX}-{batch_day}",
            month_key=month_key,
        )
        settlements.append(stl)

    # --- Step 2: Plant Gap Type 1 — Cross-month settlements ---
    # Pick 3 transactions from the last 2 days of the month
    # Move their settlements to 1-2 days after month-end
    cross_month_candidates = [
        (i, t)
        for i, t in enumerate(transactions)
        if t.created_at >= m_end - timedelta(days=2)
    ]
    # If not enough candidates near month-end, pick from last 5 days
    if len(cross_month_candidates) < 3:
        cross_month_candidates = [
            (i, t)
            for i, t in enumerate(transactions)
            if t.created_at >= m_end - timedelta(days=5)
        ]
    # Still not enough? Force some transactions to month-end
    while len(cross_month_candidates) < 3:
        idx = rng.randint(0, num_transactions - 1)
        t = transactions[idx]
        t.created_at = m_end - timedelta(hours=rng.randint(1, 48))
        cross_month_candidates.append((idx, t))

    rng.shuffle(cross_month_candidates)
    cross_month_picks = cross_month_candidates[:3]
    cross_month_refs: list[str] = []

    next_mk = _next_month_key(month_key)
    for idx, txn in cross_month_picks:
        # Move settlement to 1-2 days after month-end
        delay = rng.randint(1, 2)
        new_settle_date = m_end + timedelta(days=delay, hours=rng.randint(1, 12))
        settlements[idx].settlement_date = new_settle_date
        settlements[idx].month_key = next_mk  # now in next month
        cross_month_refs.append(txn.transaction_ref)

    # --- Step 3: Plant Gap Type 2 — Rounding drift ---
    # Apply sub-cent diffs to 15 settlements
    # Use a slight positive bias so aggregate drift is nonzero and material
    rounding_candidates = [
        i
        for i in range(num_transactions)
        if i not in {idx for idx, _ in cross_month_picks}
    ]
    rng.shuffle(rounding_candidates)
    rounding_picks = rounding_candidates[:15]
    rounding_refs: list[str] = []
    rounding_diffs: list[float] = []

    for idx in rounding_picks:
        # Bias: more positive diffs than negative → net positive drift in bank
        if rng.random() < 0.7:
            diff = round(rng.uniform(0.001, 0.009), 3)
        else:
            diff = round(rng.uniform(-0.009, -0.001), 3)

        original = settlements[idx].settled_amount
        # Round to 2 decimal places — this is where the penny shows up
        new_amount = round(original + diff, 2)
        actual_diff = round(new_amount - original, 2)

        if actual_diff != 0:
            settlements[idx].settled_amount = new_amount
            rounding_refs.append(transactions[idx].transaction_ref)
            rounding_diffs.append(actual_diff)

    # --- Step 4: Plant Gap Type 3 — Duplicate bank entry ---
    # Clone 1 settlement with a new settlement_ref
    dup_candidates = [
        i
        for i in range(num_transactions)
        if i not in {idx for idx, _ in cross_month_picks}
        and i not in set(rounding_picks)
    ]
    dup_idx = rng.choice(dup_candidates)
    original_stl = settlements[dup_idx]
    duplicate_stl = Settlement(
        settlement_ref=f"{original_stl.settlement_ref}-DUP",
        transaction_ref=original_stl.transaction_ref,
        settled_amount=original_stl.settled_amount,
        settlement_date=original_stl.settlement_date,
        bank_batch_id=original_stl.bank_batch_id,
        month_key=original_stl.month_key,
    )
    settlements.append(duplicate_stl)
    duplicate_refs = [original_stl.transaction_ref]

    # --- Step 5: Plant Gap Type 4 — Orphan refunds ---
    # Create 2 refund transactions pointing to non-existent originals
    orphan_refs: list[str] = []
    for j in range(2):
        ref = f"TXN-REFUND-ORPHAN-{j:02d}"
        ghost_ref = f"TXN-GHOST-{j:02d}"
        amount = -round(rng.uniform(20.0, 100.0), 2)
        day_offset = rng.randint(5, month_days - 5)

        txn = Transaction(
            transaction_ref=ref,
            amount=amount,
            customer_id=f"CUST-{rng.randint(1, 200):04d}",
            merchant_id=rng.choice(MERCHANTS),
            transaction_type=TransactionType.REFUND,
            original_transaction_ref=ghost_ref,
            created_at=m_start + timedelta(days=day_offset),
            month_key=month_key,
        )
        transactions.append(txn)
        orphan_refs.append(ref)

    planted = PlantedGaps(
        cross_month_refs=cross_month_refs,
        rounding_refs=rounding_refs,
        rounding_diffs=rounding_diffs,
        duplicate_refs=duplicate_refs,
        orphan_refund_refs=orphan_refs,
    )

    return GeneratedData(
        transactions=transactions,
        settlements=settlements,
        planted=planted,
    )
