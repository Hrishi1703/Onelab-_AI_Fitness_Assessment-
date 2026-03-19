import pytest

from app.data_generator import generate_data
from app.models import GeneratedData


@pytest.fixture
def generated_data() -> GeneratedData:
    """Deterministic test data with all 4 gap types planted."""
    return generate_data(month_key="2026-02", num_transactions=100, seed=42)


@pytest.fixture
def clean_data() -> GeneratedData:
    """Clean data with NO gaps — used to test BALANCED status."""
    from datetime import datetime, timedelta
    from app.models import Transaction, Settlement, TransactionType, PlantedGaps

    transactions = []
    settlements = []
    for i in range(50):
        ref = f"CLEAN-TXN-{i:04d}"
        amount = round(100.0 + i * 1.5, 2)
        created = datetime(2026, 2, 10, 12, 0) + timedelta(hours=i)
        transactions.append(
            Transaction(
                transaction_ref=ref,
                amount=amount,
                customer_id="CUST-0001",
                merchant_id="MERCH-001",
                transaction_type=TransactionType.PAYMENT,
                created_at=created,
                month_key="2026-02",
            )
        )
        settlements.append(
            Settlement(
                settlement_ref=f"CLEAN-STL-{i:04d}",
                transaction_ref=ref,
                settled_amount=amount,
                settlement_date=created + timedelta(days=1),
                bank_batch_id="BATCH-20260211",
                month_key="2026-02",
            )
        )

    planted = PlantedGaps(
        cross_month_refs=[],
        rounding_refs=[],
        rounding_diffs=[],
        duplicate_refs=[],
        orphan_refund_refs=[],
    )
    return GeneratedData(transactions=transactions, settlements=settlements, planted=planted)
