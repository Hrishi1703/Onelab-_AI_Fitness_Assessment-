# Payment Reconciliation System — Implementation Plan

## Goal
Build an explanation-first reconciliation system that answers:
**"Why don't the books balance at month end?"** with quantified impact per cause.

---

## Project Structure
```
payment-recon/
├── PLAN.md
├── PROJECT_CONTEXT.md
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
├── app/
│   ├── __init__.py
│   ├── main.py                      # FastAPI: 3 endpoints + static mount
│   ├── models.py                    # Pydantic models (no ORM)
│   ├── data_generator.py            # Synthetic data with guaranteed gaps
│   ├── reconciliation_engine.py     # 5-phase engine → explanation report
│   └── static/
│       ├── index.html               # Dashboard
│       ├── styles.css
│       └── app.js
└── tests/
    ├── __init__.py
    ├── conftest.py
    ├── test_data_generator.py
    ├── test_reconciliation_engine.py
    └── test_financial_correctness.py
```

---

## Data Models (app/models.py)

### Transaction
- `transaction_ref` (unique ID)
- `amount` (Decimal)
- `currency` (default USD)
- `customer_id`, `merchant_id`
- `transaction_type` (payment | refund)
- `original_transaction_ref` (for refunds → points to original)
- `created_at` (datetime)
- `month_key` (e.g. "2026-02")

### Settlement
- `settlement_ref` (unique ID)
- `transaction_ref` (links to platform)
- `settled_amount` (Decimal)
- `settlement_date` (datetime)
- `bank_batch_id`
- `month_key`

### ReconciliationReport
- `status` — "BALANCED" | "NOT BALANCED"
- `platform_total`, `bank_total`, `net_difference`
- `explained_difference`, `unexplained_difference`
- `pct_explained`
- `gaps_by_cause` — list of GapExplanation (sorted by |impact| desc)

### GapExplanation
- `cause` — human-readable name
- `gap_type` — enum key
- `impact` — $ amount this cause contributes to the difference
- `count` — number of records involved
- `explanation` — human-readable sentence
- `severity` — high | medium | low
- `priority` — investigation order
- `details` — list of individual GapDetail records

### GapDetail
- `transaction_ref`, `settlement_ref`
- `expected_amount`, `actual_amount`, `difference`
- `description`

---

## Data Generator (app/data_generator.py)

### Strategy: Clean Baseline + Explicit Planting
1. Generate N clean transaction-settlement pairs (matched, same amounts)
2. Plant EXACTLY these gaps (not probabilistic):
   - **3 cross-month settlements**: Pick txns from last 2 days of month, move settlement to 1-2 days after month-end
   - **15 rounding errors**: Apply sub-cent diffs with slight positive bias so aggregate ≠ 0
   - **1 duplicate settlement**: Clone a settlement with new ref but same transaction_ref
   - **2 orphan refunds**: Create refund txns pointing to non-existent original_transaction_ref
3. Return `PlantedGaps` metadata — tests verify engine finds exactly what was planted

### Determinism
- `random.Random(seed)` for full reproducibility
- Default seed=42, configurable
- Same inputs always produce identical outputs

---

## Reconciliation Engine (app/reconciliation_engine.py)

### Phase 1: Compute Totals + Status
```
platform_total = sum of all platform txn amounts for the month
bank_total = sum of all settlement amounts for the month
net_difference = platform_total - bank_total
status = BALANCED if |net_difference| < 0.01 else NOT BALANCED
```

### Phase 2: Detect Duplicates (NO mutation)
- Group settlements by transaction_ref
- Where count > 1: flag ALL occurrences
- Impact = sum of extra settlement amounts (count - 1 per group)
- **Critical: do NOT remove duplicates from data**

### Phase 3: Detect Cross-Month Settlements (time-window)
- For each platform txn with no same-month settlement:
  - Check if settlement exists within `settlement_window_days` (default=2) after month-end
  - Uses actual date arithmetic, not just "next month"
- Impact = sum of those transaction amounts (they're in platform total but not bank total for this month)

### Phase 4: Detect Rounding Drift (aggregate-first)
- For matched pairs: compute per-pair diff = settled_amount - amount
- Individual diffs may be < $0.01 (invisible individually)
- Aggregate = sum of all diffs → material, visible
- Report both individual count and aggregate impact

### Phase 5: Detect Orphan Refunds
- Filter txns where type=refund
- Check if original_transaction_ref exists in payment refs
- If not → orphan refund
- Impact = sum of orphan refund amounts

### Phase 6: Build Explanation Report
- Collect all gaps, compute impact per type
- explained_difference = sum of all gap impacts
- unexplained_difference = net_difference - explained_difference
- pct_explained = explained / net * 100
- Sort gaps by |impact| descending (priority order)
- Generate human-readable explanations per cause

---

## API (app/main.py) — 3 Endpoints

| Method | Path | Purpose |
|--------|------|---------|
| POST | `/api/generate` | Generate synthetic data, return data summary |
| POST | `/api/reconcile` | Run reconciliation, return full explanation report |
| GET  | `/api/report` | Return last generated report |

Plus `StaticFiles` mount on `/` for the dashboard.

---

## Dashboard (app/static/)

### Layout
1. **Controls**: Month selector, Generate Data button, Run Reconciliation button
2. **Status Banner**: BALANCED (green) or NOT BALANCED (red) with totals
3. **Explanation Table**: The "WHY?" table — cause, impact, count, explanation
4. **Impact Chart**: Visual breakdown of contribution per gap type
5. **Detail Table**: Individual gap records, filterable by type

---

## Test Strategy

### test_financial_correctness.py (MOST CRITICAL)
- sum(gap.impact) == net_difference (100% explanation)
- Clean data → BALANCED, zero difference
- Planted data → NOT BALANCED

### test_reconciliation_engine.py
- Each gap type detected with correct count
- Cross-month uses time window (2 days), not calendar
- Rounding: individual < $0.01, aggregate > $1
- Duplicates flagged without data mutation
- Orphan refunds: only orphans flagged, valid refunds not

### test_data_generator.py
- Deterministic (same seed = same output)
- All 4 gap types always present
- Planted metadata matches actual data

---

## Deployment Strategy

### Option 1: Docker (Recommended for Demo)
```bash
docker compose up --build
# App available at http://localhost:8000
```

### Option 2: Fly.io (Free Cloud Deploy)
```bash
fly launch --name payment-recon
fly deploy
# App available at https://payment-recon.fly.dev
```

### Option 3: Railway (Zero-Config Cloud)
```bash
# Connect GitHub repo → auto-deploys from Dockerfile
# No CLI needed
```

### Option 4: Local Development
```bash
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

### Production Hardening (Out of Scope)
- Replace in-memory with PostgreSQL
- Add authentication
- Add structured logging
- Add CSV export for audit trail
- Handle batch/net settlements
- Handle multiple currencies + FX

---

## What This Would Get Wrong in Production
1. It assumes 1:1 transaction-to-settlement mapping — real banks do batch/net settlements where one deposit covers hundreds of transactions.
2. It uses a fixed 2-day settlement window — real settlement timing varies by payment method (ACH: 2-3 days, wire: same day, card: 1-2 days).
3. It has no currency conversion handling — cross-border payments would introduce FX rate differences that look like rounding errors but aren't.
