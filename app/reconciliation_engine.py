"""Reconciliation engine: 5-phase analysis + explanation layer.

Core principle: NEVER mutate input data. Analyze as-is.
Core output: Quantified explanation of why totals don't match.
"""

from __future__ import annotations

from calendar import monthrange
from datetime import UTC, datetime, timedelta

from app.models import (
    GapDetail,
    GapExplanation,
    GapType,
    ReconciliationReport,
    Settlement,
    Severity,
    Transaction,
    TransactionType,
)


def _month_end(month_key: str) -> datetime:
    year, month = month_key.split("-")
    y, m = int(year), int(month)
    _, last_day = monthrange(y, m)
    return datetime(y, m, last_day, 23, 59, 59)


def reconcile(
    transactions: list[Transaction],
    settlements: list[Settlement],
    month_key: str,
    settlement_window_days: int = 2,
) -> ReconciliationReport:
    """Run full reconciliation for a given month.

    Returns an explanation report with quantified impact per gap type.
    The sum of all gap impacts must equal the net difference (100% explanation).
    """

    # ===== Phase 1: Compute Totals + Status =====
    month_txns = [t for t in transactions if t.month_key == month_key]
    month_stls = [s for s in settlements if s.month_key == month_key]

    # All settlements (including next month) for cross-month detection
    all_settlements = settlements

    platform_total = sum(t.amount for t in month_txns)
    bank_total = sum(s.settled_amount for s in month_stls)
    net_difference = round(platform_total - bank_total, 2)

    # Build lookup indexes (without mutating originals)
    txn_by_ref: dict[str, Transaction] = {t.transaction_ref: t for t in month_txns}
    payment_refs: set[str] = {
        t.transaction_ref
        for t in month_txns
        if t.transaction_type == TransactionType.PAYMENT
    }

    # Group settlements by transaction_ref (for duplicate detection)
    stl_by_txn_ref: dict[str, list[Settlement]] = {}
    for s in month_stls:
        stl_by_txn_ref.setdefault(s.transaction_ref, []).append(s)

    gaps: list[GapExplanation] = []

    # ===== Phase 2: Detect Duplicates (NO mutation) =====
    duplicate_details: list[GapDetail] = []
    duplicate_impact = 0.0

    for txn_ref, stl_list in stl_by_txn_ref.items():
        if len(stl_list) > 1:
            extra_count = len(stl_list) - 1
            for extra_stl in stl_list[1:]:
                duplicate_impact += extra_stl.settled_amount
                duplicate_details.append(
                    GapDetail(
                        gap_type=GapType.DUPLICATE,
                        transaction_ref=txn_ref,
                        settlement_ref=extra_stl.settlement_ref,
                        expected_amount=0.0,
                        actual_amount=extra_stl.settled_amount,
                        difference=extra_stl.settled_amount,
                        description=(
                            f"Duplicate settlement {extra_stl.settlement_ref} "
                            f"for transaction {txn_ref} — bank overstated "
                            f"by ${extra_stl.settled_amount:.2f}"
                        ),
                    )
                )

    if duplicate_details:
        duplicate_impact = round(duplicate_impact, 2)
        gaps.append(
            GapExplanation(
                cause="Duplicate bank entries",
                gap_type=GapType.DUPLICATE,
                # Duplicates inflate bank_total → negative impact on (platform - bank)
                impact=round(-duplicate_impact, 2),
                count=len(duplicate_details),
                explanation=(
                    f"{len(duplicate_details)} duplicate settlement(s) caused bank "
                    f"to overstate by ${duplicate_impact:.2f}"
                ),
                severity=Severity.HIGH,
                priority=1,
                details=duplicate_details,
            )
        )

    # ===== Phase 3: Detect Cross-Month Settlements (time-window) =====
    m_end = _month_end(month_key)
    window_end = m_end + timedelta(days=settlement_window_days)

    # Build set of transaction_refs that HAVE a settlement in this month
    # (use first occurrence only for matching — duplicates already flagged)
    settled_in_month: set[str] = set(stl_by_txn_ref.keys())

    # Build index of all settlements (any month) by transaction_ref
    all_stl_by_ref: dict[str, list[Settlement]] = {}
    for s in all_settlements:
        all_stl_by_ref.setdefault(s.transaction_ref, []).append(s)

    cross_month_details: list[GapDetail] = []
    cross_month_impact = 0.0
    missing_settlement_details: list[GapDetail] = []
    missing_settlement_impact = 0.0

    for txn_ref, txn in txn_by_ref.items():
        if txn_ref in settled_in_month:
            continue  # has a settlement this month

        # Check if settlement exists in the window after month-end
        next_month_stls = all_stl_by_ref.get(txn_ref, [])
        found_in_window = False

        for s in next_month_stls:
            if m_end < s.settlement_date <= window_end + timedelta(hours=23, minutes=59):
                found_in_window = True
                cross_month_impact += txn.amount
                cross_month_details.append(
                    GapDetail(
                        gap_type=GapType.CROSS_MONTH,
                        transaction_ref=txn_ref,
                        settlement_ref=s.settlement_ref,
                        expected_amount=txn.amount,
                        actual_amount=s.settled_amount,
                        difference=round(txn.amount - s.settled_amount, 2),
                        description=(
                            f"Timing difference: {txn_ref} (${txn.amount:.2f}) "
                            f"expected in {txn.created_at.strftime('%b')} but "
                            f"settled {s.settlement_date.strftime('%b %d')}"
                        ),
                    )
                )
                break

        if not found_in_window and txn_ref not in settled_in_month:
            # Check it's not an orphan refund (handled in Phase 5)
            if txn.transaction_type != TransactionType.REFUND:
                missing_settlement_impact += txn.amount
                missing_settlement_details.append(
                    GapDetail(
                        gap_type=GapType.MISSING_SETTLEMENT,
                        transaction_ref=txn_ref,
                        expected_amount=txn.amount,
                        actual_amount=0.0,
                        difference=txn.amount,
                        description=(
                            f"Transaction {txn_ref} (${txn.amount:.2f}) has no "
                            f"matching settlement in any period"
                        ),
                    )
                )

    if cross_month_details:
        cross_month_impact = round(cross_month_impact, 2)
        gaps.append(
            GapExplanation(
                cause="Cross-month settlements",
                gap_type=GapType.CROSS_MONTH,
                # These txns are in platform_total but their settlements are NOT
                # in this month's bank_total → positive impact on (platform - bank)
                impact=round(cross_month_impact, 2),
                count=len(cross_month_details),
                explanation=(
                    f"Timing difference: {len(cross_month_details)} transaction(s) "
                    f"totaling ${cross_month_impact:.2f} expected in "
                    f"{month_key} but settled in the following month "
                    f"(within {settlement_window_days}-day settlement window)"
                ),
                severity=Severity.MEDIUM,
                priority=2,
                details=cross_month_details,
            )
        )

    if missing_settlement_details:
        missing_settlement_impact = round(missing_settlement_impact, 2)
        gaps.append(
            GapExplanation(
                cause="Missing settlements",
                gap_type=GapType.MISSING_SETTLEMENT,
                impact=round(missing_settlement_impact, 2),
                count=len(missing_settlement_details),
                explanation=(
                    f"{len(missing_settlement_details)} transaction(s) totaling "
                    f"${missing_settlement_impact:.2f} have no matching settlement"
                ),
                severity=Severity.HIGH,
                priority=1,
                details=missing_settlement_details,
            )
        )

    # ===== Phase 4: Detect Rounding Drift (aggregate-first) =====
    rounding_details: list[GapDetail] = []
    aggregate_rounding = 0.0

    for txn_ref, stl_list in stl_by_txn_ref.items():
        if txn_ref not in txn_by_ref:
            continue
        txn = txn_by_ref[txn_ref]
        stl = stl_list[0]  # use first settlement for comparison

        diff = round(stl.settled_amount - txn.amount, 2)
        if diff != 0.0 and abs(diff) <= 0.05:  # sub-nickel = rounding territory
            aggregate_rounding += diff
            rounding_details.append(
                GapDetail(
                    gap_type=GapType.ROUNDING,
                    transaction_ref=txn_ref,
                    settlement_ref=stl.settlement_ref,
                    expected_amount=txn.amount,
                    actual_amount=stl.settled_amount,
                    difference=diff,
                    description=(
                        f"Rounding: {txn_ref} expected ${txn.amount:.2f}, "
                        f"bank settled ${stl.settled_amount:.2f} "
                        f"(diff: {'+' if diff > 0 else ''}{diff:.2f})"
                    ),
                )
            )

    if rounding_details:
        aggregate_rounding = round(aggregate_rounding, 2)
        rounding_impact = round(-aggregate_rounding, 2)
        if rounding_impact < 0:
            direction = "bank settled higher overall"
        elif rounding_impact > 0:
            direction = "platform recorded higher overall"
        else:
            direction = "net zero"
        gaps.append(
            GapExplanation(
                cause="Rounding drift",
                gap_type=GapType.ROUNDING,
                # Positive diff means bank settled MORE → negative impact on (platform - bank)
                impact=rounding_impact,
                count=len(rounding_details),
                explanation=(
                    f"{len(rounding_details)} transaction(s) have sub-cent rounding "
                    f"differences. Net rounding drift: "
                    f"{'+' if rounding_impact > 0 else ''}"
                    f"${rounding_impact:.2f} ({direction})"
                ),
                severity=Severity.LOW if abs(aggregate_rounding) < 1.0 else Severity.MEDIUM,
                priority=4,
                details=rounding_details,
            )
        )

    # ===== Phase 5: Detect Orphan Refunds =====
    orphan_details: list[GapDetail] = []
    orphan_impact = 0.0

    refund_txns = [
        t for t in month_txns if t.transaction_type == TransactionType.REFUND
    ]
    for refund in refund_txns:
        orig_ref = refund.original_transaction_ref
        if orig_ref and orig_ref not in payment_refs:
            orphan_impact += refund.amount  # negative amount
            orphan_details.append(
                GapDetail(
                    gap_type=GapType.ORPHAN_REFUND,
                    transaction_ref=refund.transaction_ref,
                    expected_amount=0.0,
                    actual_amount=refund.amount,
                    difference=refund.amount,
                    description=(
                        f"Refund {refund.transaction_ref} (${refund.amount:.2f}) "
                        f"references non-existent payment {orig_ref}"
                    ),
                )
            )

    if orphan_details:
        orphan_impact = round(orphan_impact, 2)
        gaps.append(
            GapExplanation(
                cause="Orphan refunds",
                gap_type=GapType.ORPHAN_REFUND,
                # Orphan refunds are negative amounts in platform_total
                # They reduce platform_total with no corresponding bank entry
                impact=round(orphan_impact, 2),
                count=len(orphan_details),
                explanation=(
                    f"{len(orphan_details)} refund(s) totaling "
                    f"${abs(orphan_impact):.2f} reference payments that don't exist"
                ),
                severity=Severity.HIGH,
                priority=2,
                details=orphan_details,
            )
        )

    # ===== Phase 6: Build Explanation Report =====
    explained_difference = round(sum(g.impact for g in gaps), 2)
    unexplained_difference = round(net_difference - explained_difference, 2)
    pct_explained = (
        round((explained_difference / net_difference) * 100, 1)
        if abs(net_difference) > 0.001
        else 100.0
    )

    # Count matched (settled in month, non-duplicate, non-rounding)
    matched_count = sum(
        1
        for ref in settled_in_month
        if ref in txn_by_ref
    )

    # Sort gaps by absolute impact (highest first)
    gaps.sort(key=lambda g: abs(g.impact), reverse=True)

    # Assign priority based on sorted order
    for i, gap in enumerate(gaps):
        gap.priority = i + 1

    status = "BALANCED" if abs(net_difference) < 0.01 else "NOT BALANCED"

    # Build 1-line summary
    if status == "BALANCED":
        summary = "All transactions are fully reconciled. No discrepancies found."
    else:
        cause_names = [g.cause.lower() for g in gaps]
        if abs(unexplained_difference) < 0.01:
            summary = (
                f"All discrepancies are fully explained by "
                f"{', '.join(cause_names[:-1])}, and {cause_names[-1]}."
                if len(cause_names) > 1
                else f"All discrepancies are explained by {cause_names[0]}."
            )
        else:
            summary = (
                f"Partial explanation: {pct_explained}% of the ${abs(net_difference):.2f} "
                f"difference is attributed to {', '.join(cause_names)}. "
                f"${abs(unexplained_difference):.2f} remains unexplained."
            )

    # Fix #5: count payments vs refunds for clarity
    payment_count = sum(
        1 for t in month_txns if t.transaction_type == TransactionType.PAYMENT
    )
    refund_count = sum(
        1 for t in month_txns if t.transaction_type == TransactionType.REFUND
    )

    return ReconciliationReport(
        status=status,
        month_key=month_key,
        run_at=datetime.now(UTC),
        platform_total=round(platform_total, 2),
        bank_total=round(bank_total, 2),
        net_difference=net_difference,
        explained_difference=explained_difference,
        unexplained_difference=unexplained_difference,
        pct_explained=pct_explained,
        total_transactions=len(month_txns),
        total_settlements=len(month_stls),
        matched_count=matched_count,
        summary=summary,
        gaps_by_cause=gaps,
    )
