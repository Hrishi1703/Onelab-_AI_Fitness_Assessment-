# Project Context: Payment Reconciliation System

## Problem Statement
A payments company's books don't balance at month end. They know every transaction
their platform processed. They know what the bank says actually arrived. The two
should match. They don't. **Find out why. Show them where the gaps are.**

## Domain
- **Platform transactions**: Recorded instantly when a customer pays
- **Bank settlements**: Batched and settled 1–2 days later
- **Reconciliation**: At month-end, every transaction should have a matching settlement

## Architecture: Explanation-First
This is NOT a CRUD app. The core output is a **reconciliation explanation report**
that answers: "Why don't the totals match?" with quantified impact per cause.

## Gap Types Detected
1. **Cross-month settlements** — Transactions near month-end that settle in the next month (within 1-2 day window)
2. **Rounding drift** — Sub-cent differences per transaction that accumulate to material aggregate drift
3. **Duplicate bank entries** — Same settlement recorded twice (flagged, never mutated)
4. **Orphan refunds** — Refunds referencing non-existent original transactions

## Key Design Principles
- **Never mutate financial data** — analyze as-is, flag don't fix
- **Impact attribution** — every gap type reports its $ contribution to the total difference
- **100% explanation** — sum of all gap impacts must equal net difference; unexplained remainder is surfaced
- **Deterministic test data** — gaps are planted explicitly, not probabilistically
- **Lean architecture** — no database, no ORM; in-memory Pydantic models only

## Tech Stack
- Python 3.12 + FastAPI
- Pandas for reconciliation logic
- Pydantic for data models
- Vanilla HTML/CSS/JS dashboard
- pytest for testing
- Docker for deployment

## Core Output Format
```
RECONCILIATION STATUS: NOT BALANCED

Platform Total:   $48,723.45
Bank Total:       $48,891.12
Net Difference:   -$167.67

WHY?
| Cause                   | Impact   | Explanation                        |
|-------------------------|----------|------------------------------------|
| Cross-month settlements | -$125.50 | 3 txns settled after month-end     |
| Duplicate bank entries  | +$45.00  | 1 settlement recorded twice        |
| Rounding drift          | -$2.17   | Sub-cent diffs across 15 txns      |
| Orphan refunds          | -$85.00  | 2 refunds with no original payment |
| TOTAL EXPLAINED         | -$167.67 | 100% of difference accounted for   |
```

## Assumptions
- Currency: USD
- 1:1 transaction-to-settlement mapping (not batch/net)
- Fixed 2-day settlement window
- No currency conversion / FX handling
- Transaction refs are shared between platform and bank
- Refunds are negative amounts on the platform side
