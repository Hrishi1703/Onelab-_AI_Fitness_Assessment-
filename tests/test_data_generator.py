"""Tests for the synthetic data generator."""

from app.data_generator import generate_data
from app.models import TransactionType


class TestDeterminism:
    def test_same_seed_produces_identical_data(self):
        d1 = generate_data(seed=42, num_transactions=50)
        d2 = generate_data(seed=42, num_transactions=50)
        assert len(d1.transactions) == len(d2.transactions)
        assert len(d1.settlements) == len(d2.settlements)
        for t1, t2 in zip(d1.transactions, d2.transactions):
            assert t1.transaction_ref == t2.transaction_ref
            assert t1.amount == t2.amount

    def test_different_seed_produces_different_data(self):
        d1 = generate_data(seed=42, num_transactions=50)
        d2 = generate_data(seed=99, num_transactions=50)
        amounts1 = [t.amount for t in d1.transactions[:10]]
        amounts2 = [t.amount for t in d2.transactions[:10]]
        assert amounts1 != amounts2


class TestGapTypesAlwaysPresent:
    def test_cross_month_gaps_planted(self):
        data = generate_data(num_transactions=100, seed=42)
        assert len(data.planted.cross_month_refs) == 3

    def test_rounding_gaps_planted(self):
        data = generate_data(num_transactions=100, seed=42)
        assert len(data.planted.rounding_refs) > 0
        assert len(data.planted.rounding_diffs) > 0

    def test_duplicate_gaps_planted(self):
        data = generate_data(num_transactions=100, seed=42)
        assert len(data.planted.duplicate_refs) == 1

    def test_orphan_refund_gaps_planted(self):
        data = generate_data(num_transactions=100, seed=42)
        assert len(data.planted.orphan_refund_refs) == 2


class TestCrossMonthData:
    def test_cross_month_settlements_in_next_month(self):
        data = generate_data(month_key="2026-02", num_transactions=100, seed=42)
        cross_refs = set(data.planted.cross_month_refs)
        for s in data.settlements:
            if s.transaction_ref in cross_refs:
                assert s.month_key == "2026-03", (
                    f"Cross-month settlement {s.settlement_ref} should be in 2026-03"
                )


class TestRoundingData:
    def test_rounding_diffs_are_sub_cent(self):
        data = generate_data(num_transactions=100, seed=42)
        for diff in data.planted.rounding_diffs:
            assert abs(diff) <= 0.01, f"Rounding diff {diff} exceeds 1 cent"


class TestDuplicateData:
    def test_duplicate_shares_transaction_ref(self):
        data = generate_data(num_transactions=100, seed=42)
        dup_ref = data.planted.duplicate_refs[0]
        matching = [s for s in data.settlements if s.transaction_ref == dup_ref]
        assert len(matching) == 2, (
            f"Expected 2 settlements for {dup_ref}, got {len(matching)}"
        )

    def test_duplicate_has_different_settlement_ref(self):
        data = generate_data(num_transactions=100, seed=42)
        dup_ref = data.planted.duplicate_refs[0]
        matching = [s for s in data.settlements if s.transaction_ref == dup_ref]
        assert matching[0].settlement_ref != matching[1].settlement_ref


class TestOrphanRefundData:
    def test_orphan_refunds_reference_nonexistent_payments(self):
        data = generate_data(num_transactions=100, seed=42)
        payment_refs = {
            t.transaction_ref
            for t in data.transactions
            if t.transaction_type == TransactionType.PAYMENT
        }
        for orphan_ref in data.planted.orphan_refund_refs:
            orphan = next(t for t in data.transactions if t.transaction_ref == orphan_ref)
            assert orphan.original_transaction_ref not in payment_refs, (
                f"Orphan refund {orphan_ref} should reference a non-existent payment"
            )

    def test_orphan_refunds_are_refund_type(self):
        data = generate_data(num_transactions=100, seed=42)
        for orphan_ref in data.planted.orphan_refund_refs:
            orphan = next(t for t in data.transactions if t.transaction_ref == orphan_ref)
            assert orphan.transaction_type == TransactionType.REFUND

    def test_orphan_refunds_have_negative_amounts(self):
        data = generate_data(num_transactions=100, seed=42)
        for orphan_ref in data.planted.orphan_refund_refs:
            orphan = next(t for t in data.transactions if t.transaction_ref == orphan_ref)
            assert orphan.amount < 0
