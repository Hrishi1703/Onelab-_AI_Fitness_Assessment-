"""Tests for reconciliation engine — gap detection per type."""

from datetime import datetime, timedelta

from app.models import (
    GapType,
    PlantedGaps,
    Settlement,
    Transaction,
    TransactionType,
    GeneratedData,
)
from app.reconciliation_engine import reconcile


class TestDuplicateDetection:
    def test_detects_duplicate_settlement(self):
        txn = Transaction(
            transaction_ref="TXN-001", amount=100.0,
            customer_id="C1", merchant_id="M1",
            transaction_type=TransactionType.PAYMENT,
            created_at=datetime(2026, 2, 10), month_key="2026-02",
        )
        stl1 = Settlement(
            settlement_ref="STL-001", transaction_ref="TXN-001",
            settled_amount=100.0, settlement_date=datetime(2026, 2, 11),
            bank_batch_id="B1", month_key="2026-02",
        )
        stl2 = Settlement(
            settlement_ref="STL-001-DUP", transaction_ref="TXN-001",
            settled_amount=100.0, settlement_date=datetime(2026, 2, 11),
            bank_batch_id="B1", month_key="2026-02",
        )
        report = reconcile([txn], [stl1, stl2], "2026-02")
        dup_gaps = [g for g in report.gaps_by_cause if g.gap_type == GapType.DUPLICATE]
        assert len(dup_gaps) == 1
        assert dup_gaps[0].count == 1
        assert dup_gaps[0].impact == -100.0  # extra $100 in bank

    def test_settlement_data_not_mutated(self):
        txn = Transaction(
            transaction_ref="TXN-001", amount=100.0,
            customer_id="C1", merchant_id="M1",
            transaction_type=TransactionType.PAYMENT,
            created_at=datetime(2026, 2, 10), month_key="2026-02",
        )
        stl1 = Settlement(
            settlement_ref="STL-001", transaction_ref="TXN-001",
            settled_amount=100.0, settlement_date=datetime(2026, 2, 11),
            bank_batch_id="B1", month_key="2026-02",
        )
        stl2 = Settlement(
            settlement_ref="STL-001-DUP", transaction_ref="TXN-001",
            settled_amount=100.0, settlement_date=datetime(2026, 2, 11),
            bank_batch_id="B1", month_key="2026-02",
        )
        settlements = [stl1, stl2]
        reconcile([txn], settlements, "2026-02")
        assert len(settlements) == 2  # not modified


class TestCrossMonthDetection:
    def test_detects_settlement_in_next_month(self):
        txn = Transaction(
            transaction_ref="TXN-001", amount=250.0,
            customer_id="C1", merchant_id="M1",
            transaction_type=TransactionType.PAYMENT,
            created_at=datetime(2026, 2, 27), month_key="2026-02",
        )
        stl = Settlement(
            settlement_ref="STL-001", transaction_ref="TXN-001",
            settled_amount=250.0, settlement_date=datetime(2026, 3, 1),
            bank_batch_id="B1", month_key="2026-03",
        )
        report = reconcile([txn], [stl], "2026-02", settlement_window_days=2)
        cross = [g for g in report.gaps_by_cause if g.gap_type == GapType.CROSS_MONTH]
        assert len(cross) == 1
        assert cross[0].impact == 250.0

    def test_settlement_beyond_window_is_missing(self):
        txn = Transaction(
            transaction_ref="TXN-001", amount=250.0,
            customer_id="C1", merchant_id="M1",
            transaction_type=TransactionType.PAYMENT,
            created_at=datetime(2026, 2, 15), month_key="2026-02",
        )
        stl = Settlement(
            settlement_ref="STL-001", transaction_ref="TXN-001",
            settled_amount=250.0, settlement_date=datetime(2026, 3, 10),
            bank_batch_id="B1", month_key="2026-03",
        )
        report = reconcile([txn], [stl], "2026-02", settlement_window_days=2)
        cross = [g for g in report.gaps_by_cause if g.gap_type == GapType.CROSS_MONTH]
        missing = [g for g in report.gaps_by_cause if g.gap_type == GapType.MISSING_SETTLEMENT]
        assert len(cross) == 0
        assert len(missing) == 1


class TestRoundingDetection:
    def test_detects_penny_rounding(self):
        txn = Transaction(
            transaction_ref="TXN-001", amount=100.00,
            customer_id="C1", merchant_id="M1",
            transaction_type=TransactionType.PAYMENT,
            created_at=datetime(2026, 2, 10), month_key="2026-02",
        )
        stl = Settlement(
            settlement_ref="STL-001", transaction_ref="TXN-001",
            settled_amount=100.01, settlement_date=datetime(2026, 2, 11),
            bank_batch_id="B1", month_key="2026-02",
        )
        report = reconcile([txn], [stl], "2026-02")
        rounding = [g for g in report.gaps_by_cause if g.gap_type == GapType.ROUNDING]
        assert len(rounding) == 1
        assert rounding[0].count == 1

    def test_aggregate_rounding_drift(self):
        """Multiple sub-cent diffs accumulate to material difference."""
        txns = []
        stls = []
        for i in range(100):
            ref = f"TXN-{i:04d}"
            amount = 100.00
            txns.append(Transaction(
                transaction_ref=ref, amount=amount,
                customer_id="C1", merchant_id="M1",
                transaction_type=TransactionType.PAYMENT,
                created_at=datetime(2026, 2, 10), month_key="2026-02",
            ))
            stls.append(Settlement(
                settlement_ref=f"STL-{i:04d}", transaction_ref=ref,
                settled_amount=100.01,  # +$0.01 each
                settlement_date=datetime(2026, 2, 11),
                bank_batch_id="B1", month_key="2026-02",
            ))
        report = reconcile(txns, stls, "2026-02")
        rounding = [g for g in report.gaps_by_cause if g.gap_type == GapType.ROUNDING]
        assert len(rounding) == 1
        assert rounding[0].count == 100
        assert abs(rounding[0].impact - (-1.00)) < 0.1  # ~$1.00 aggregate

    def test_rounding_reports_drift_direction(self):
        txn = Transaction(
            transaction_ref="TXN-001", amount=100.00,
            customer_id="C1", merchant_id="M1",
            transaction_type=TransactionType.PAYMENT,
            created_at=datetime(2026, 2, 10), month_key="2026-02",
        )
        stl = Settlement(
            settlement_ref="STL-001", transaction_ref="TXN-001",
            settled_amount=100.01, settlement_date=datetime(2026, 2, 11),
            bank_batch_id="B1", month_key="2026-02",
        )
        report = reconcile([txn], [stl], "2026-02")
        rounding = [g for g in report.gaps_by_cause if g.gap_type == GapType.ROUNDING]
        assert "bank settled higher" in rounding[0].explanation


class TestOrphanRefundDetection:
    def test_detects_refund_without_original(self):
        refund = Transaction(
            transaction_ref="TXN-REF-001", amount=-50.0,
            customer_id="C1", merchant_id="M1",
            transaction_type=TransactionType.REFUND,
            original_transaction_ref="TXN-GHOST-001",
            created_at=datetime(2026, 2, 15), month_key="2026-02",
        )
        report = reconcile([refund], [], "2026-02")
        orphans = [g for g in report.gaps_by_cause if g.gap_type == GapType.ORPHAN_REFUND]
        assert len(orphans) == 1
        assert orphans[0].impact == -50.0

    def test_valid_refund_not_flagged(self):
        payment = Transaction(
            transaction_ref="TXN-001", amount=100.0,
            customer_id="C1", merchant_id="M1",
            transaction_type=TransactionType.PAYMENT,
            created_at=datetime(2026, 2, 10), month_key="2026-02",
        )
        refund = Transaction(
            transaction_ref="TXN-REF-001", amount=-50.0,
            customer_id="C1", merchant_id="M1",
            transaction_type=TransactionType.REFUND,
            original_transaction_ref="TXN-001",
            created_at=datetime(2026, 2, 15), month_key="2026-02",
        )
        stl = Settlement(
            settlement_ref="STL-001", transaction_ref="TXN-001",
            settled_amount=100.0, settlement_date=datetime(2026, 2, 11),
            bank_batch_id="B1", month_key="2026-02",
        )
        report = reconcile([payment, refund], [stl], "2026-02")
        orphans = [g for g in report.gaps_by_cause if g.gap_type == GapType.ORPHAN_REFUND]
        assert len(orphans) == 0
