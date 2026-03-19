"""Financial correctness tests — the most critical test file.

These tests verify that the reconciliation engine:
1. Correctly computes BALANCED vs NOT BALANCED status
2. Explains 100% of the net difference via impact attribution
3. Never mutates input data
4. Correctly computes totals
"""

from app.data_generator import generate_data
from app.reconciliation_engine import reconcile
from app.models import GeneratedData


class TestStatusDetermination:
    def test_balanced_when_no_gaps(self, clean_data: GeneratedData):
        report = reconcile(
            clean_data.transactions, clean_data.settlements, "2026-02"
        )
        assert report.status == "BALANCED"
        assert abs(report.net_difference) < 0.01

    def test_not_balanced_when_gaps_exist(self, generated_data: GeneratedData):
        report = reconcile(
            generated_data.transactions, generated_data.settlements, "2026-02"
        )
        assert report.status == "NOT BALANCED"
        assert abs(report.net_difference) > 0.01


class TestImpactAttribution:
    def test_total_impact_equals_net_difference(self, generated_data: GeneratedData):
        """The sum of all gap impacts MUST equal the net difference.
        This is the core financial correctness invariant."""
        report = reconcile(
            generated_data.transactions, generated_data.settlements, "2026-02"
        )
        total_impact = sum(g.impact for g in report.gaps_by_cause)
        assert abs(total_impact - report.net_difference) < 0.02, (
            f"Impact attribution gap: total_impact={total_impact:.2f}, "
            f"net_difference={report.net_difference:.2f}, "
            f"unexplained={report.unexplained_difference:.2f}"
        )

    def test_explained_plus_unexplained_equals_net(self, generated_data: GeneratedData):
        report = reconcile(
            generated_data.transactions, generated_data.settlements, "2026-02"
        )
        assert abs(
            (report.explained_difference + report.unexplained_difference)
            - report.net_difference
        ) < 0.01

    def test_all_four_gap_types_detected(self, generated_data: GeneratedData):
        """Engine must find all 4 planted gap types."""
        report = reconcile(
            generated_data.transactions, generated_data.settlements, "2026-02"
        )
        detected_types = {g.gap_type for g in report.gaps_by_cause}
        assert "cross_month_settlement" in detected_types
        assert "rounding_drift" in detected_types
        assert "duplicate_entry" in detected_types
        assert "orphan_refund" in detected_types


class TestTotalsCorrectness:
    def test_platform_total_is_sum_of_month_transactions(self, generated_data: GeneratedData):
        report = reconcile(
            generated_data.transactions, generated_data.settlements, "2026-02"
        )
        expected = sum(
            t.amount for t in generated_data.transactions if t.month_key == "2026-02"
        )
        assert abs(report.platform_total - expected) < 0.01

    def test_bank_total_is_sum_of_month_settlements(self, generated_data: GeneratedData):
        report = reconcile(
            generated_data.transactions, generated_data.settlements, "2026-02"
        )
        expected = sum(
            s.settled_amount for s in generated_data.settlements if s.month_key == "2026-02"
        )
        assert abs(report.bank_total - expected) < 0.01

    def test_net_difference_is_platform_minus_bank(self, generated_data: GeneratedData):
        report = reconcile(
            generated_data.transactions, generated_data.settlements, "2026-02"
        )
        assert abs(
            report.net_difference - (report.platform_total - report.bank_total)
        ) < 0.01


class TestDataIntegrity:
    def test_transaction_count_unchanged(self, generated_data: GeneratedData):
        original_count = len(generated_data.transactions)
        reconcile(
            generated_data.transactions, generated_data.settlements, "2026-02"
        )
        assert len(generated_data.transactions) == original_count

    def test_settlement_count_unchanged(self, generated_data: GeneratedData):
        original_count = len(generated_data.settlements)
        reconcile(
            generated_data.transactions, generated_data.settlements, "2026-02"
        )
        assert len(generated_data.settlements) == original_count

    def test_transaction_amounts_unchanged(self, generated_data: GeneratedData):
        original_amounts = [t.amount for t in generated_data.transactions]
        reconcile(
            generated_data.transactions, generated_data.settlements, "2026-02"
        )
        current_amounts = [t.amount for t in generated_data.transactions]
        assert original_amounts == current_amounts

    def test_settlement_amounts_unchanged(self, generated_data: GeneratedData):
        original_amounts = [s.settled_amount for s in generated_data.settlements]
        reconcile(
            generated_data.transactions, generated_data.settlements, "2026-02"
        )
        current_amounts = [s.settled_amount for s in generated_data.settlements]
        assert original_amounts == current_amounts


class TestGapsPrioritized:
    def test_gaps_sorted_by_absolute_impact(self, generated_data: GeneratedData):
        report = reconcile(
            generated_data.transactions, generated_data.settlements, "2026-02"
        )
        impacts = [abs(g.impact) for g in report.gaps_by_cause]
        assert impacts == sorted(impacts, reverse=True)

    def test_priority_numbers_sequential(self, generated_data: GeneratedData):
        report = reconcile(
            generated_data.transactions, generated_data.settlements, "2026-02"
        )
        priorities = [g.priority for g in report.gaps_by_cause]
        assert priorities == list(range(1, len(priorities) + 1))


class TestExplanationsReadable:
    def test_every_gap_has_explanation(self, generated_data: GeneratedData):
        report = reconcile(
            generated_data.transactions, generated_data.settlements, "2026-02"
        )
        for gap in report.gaps_by_cause:
            assert len(gap.explanation) > 10
            assert gap.cause != ""

    def test_every_detail_has_description(self, generated_data: GeneratedData):
        report = reconcile(
            generated_data.transactions, generated_data.settlements, "2026-02"
        )
        for gap in report.gaps_by_cause:
            for detail in gap.details:
                assert len(detail.description) > 5
