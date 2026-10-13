# TrustPass

**Trust checks for both sides of an order.** It started as SupplierCheck.

Before money or goods move, every party in an order can be checked, or can prove their own reliability. Scores are rule-based (0-100), and every point is shown with its reason and source.

| Flow | Who is checked | Outcome |
|---|---|---|
| Check a supplier | A supplier quoting you for equipment | Recommendation and a "protect yourself" action |
| Check a business buyer | A business asking to pre-order or pay later | Recommended terms, from 30-day credit to prepayment only |
| Consumer pre-order | A person ordering food ahead | Vendor action, based on a verified phone, a refundable hold and pickup record. **No credit check.** |
| Trust Pass | Any business buyer or consumer | A shareable pass (`TP-XXXX`, `?pass=ID`). The vendor records the outcome and the score updates live. |

## Run

```powershell
pip install -r requirements.txt
.\.venv\Scripts\streamlit.exe run app.py
pytest -q
```

Every page has a **Load demo** button with fictional data. No API keys are needed. Optional `.env` keys:

- `CH_API_KEY`: live Companies House lookups
- `ANTHROPIC_API_KEY` / `ANTHROPIC_MODEL`: supplier quote extraction and explanations
- `STRIPE_SECRET_KEY`: real Stripe test-mode holds. Without it, holds are labelled "simulated hold".
- `TRUSTPASS_BASE_URL`: base of the pass links and QR codes (default `http://localhost:8501`)

## Architecture

- `trust_engine.py`: one shared model.
  - Signal = `{name, points, max, reason, source}`.
  - Profile = `{role, signals, score, band, outcome}`.
  - Role configs hold the signals, maxima and outcome tiers.
- `scoring.py`: the original supplier rules. `trust_engine` reuses them unchanged.
- `sources.py`: Companies House client. Fictional fixture names never go live.
- `store.py`: `data/history.json` holds platform history, passes and disputes. It is seeded from `fixtures.json` on first run; delete it to reset the demo.
- `holds.py`: refundable card hold, via Stripe (manual capture) or simulated.
- `llm.py`: Claude for supplier quote extraction and explanations only. It never scores.
- `app.py` is the home page. The flows live in `pages/`, and `ui.py` holds the shared components.

## Rules

**Business buyer** (100 points):

| Signal | Max | Rule |
|---|---|---|
| Status & age | 25 | Same rules as for suppliers |
| Filing health | 20 | Same rules as for suppliers |
| Order size vs business | 20 | Dormant accounts: 0. Under 1 year old and ordering over £5k: 5. Accounts type unknown: 10. Otherwise: 20. |
| Platform track record | 20 | No history: 10. Otherwise 2 per completed order (cap 20), minus 5 per late payment and 10 per no-show. |
| Commitment | 15 | Card pre-authorisation or a deposit of 30% or more: 15. Smaller deposit: 8. None: 0. |

Terms by score:

| Score | Terms |
|---|---|
| 75+ | Offer standard 30-day terms |
| 50-74 | Accept with 30% deposit |
| 30-49 | Accept with 50% deposit or card pre-authorisation |
| Under 30 | Prepayment only |

**Consumer** (100 points). The engine reads only `phone_verified`, `hold`, `order_value` and `events`, and never credit, income or bank data.

| Signal | Max | Rule |
|---|---|---|
| Verified contact | 20 | Phone verified by a one-time code (simulated) |
| Card hold | 35 | Refundable hold of £10 or 20% of the order, whichever is higher |
| Pickup record | 35 | 15, plus 5 per pickup, minus 15 per no-show in the last 90 days. Older no-shows are ignored. |
| Order fit | 10 | Order at or below 3x the average past order: 10. No history: 5. |

Vendor action by score:

| Score | Action |
|---|---|
| 70+ | Accept: start preparing before arrival |
| 40-69 | Accept: prepare on arrival or take the hold |
| Under 40 | Ask to prepay |

Consumer passes require explicit consent. Passes expire after 24 hours for consumers and 7 days for businesses. Every pass has a dispute link.

Public Companies House data for businesses. No credit checks on individuals. Advisory only: never blocks a payment. Every point is explained.
