# TrustPass

Trust checks for both sides of an order.

**Live demo:** https://trustpass-demo.streamlit.app (sample data, no sign-in. It may take a minute to wake up.)

Small food businesses lose money in three common ways. Customers pre-order food and don't turn up. Fake suppliers ask for full payment up front, and purchase scams are the most common form of authorised push payment (APP) fraud in the UK. Businesses also extend pre-order or pay-later credit to other businesses without checking them, because they have no fraud or credit team. TrustPass gives each side of an order a score from 0 to 100, explains every point, and recommends what to do before money or goods move.

## What it does

**Check a supplier.** A buyer enters up to three supplier quotes: name, price, payment terms, email and payee name. They can also paste the quote text, and Claude extracts the fields. Each supplier gets a score, a band (green, amber, red), a breakdown of every signal, and a "protect yourself" action. A recommendation box names one supplier to buy from, or none if all are high risk.

**Check a business buyer.** A vendor enters a business that wants to pre-order or pay later, plus the order value, the deposit offered and whether card pre-authorisation is offered. The page looks the company up on Companies House, adds its TrustPass order history, and recommends terms, from standard 30-day terms down to prepayment only.

**Consumer pre-order.** A customer ordering ahead proves they will pay and pick up. They verify their phone with a one-time code (simulated: the code is shown on screen) and place a small refundable card hold. Their pickup history adds to the score. There is no credit check. With consent, they create a Trust Pass: a short ID such as `TP-7K3Q`, plus a link and a QR code to send to the vendor.

**Trust Pass viewer.** The vendor opens the pass link or QR code. The short ID on its own works only in the browser session that created the pass. The viewer shows:
- the score, band and signal breakdown;
- the recommended action or terms;
- an expiry time;
- a note on what the pass does not include.

After the order, the vendor clicks "Picked up and paid" or "No-show". The click is added to that customer's history, and the score recalculates on screen. That history carries to their next order. Every pass has a dispute form, which logs the dispute and marks it "under review".

Each of the three flows has a "Load demo" button that fills in fictional data, marked with a "demo data" badge. Without a Companies House key, every page says it is showing sample data, and only the fictional demo companies can be scored.

## How scoring works

Scores come from fixed rules in `scoring.py` and `trust_engine.py`, never from the LLM. Each signal returns `{name, points, max, reason, source}`, and the score is the sum of the points. Claude is used for the supplier flow only, for three tasks:
- extracting fields from pasted quotes;
- judging whether a supplier's SIC codes fit the item;
- writing plain-English summaries.

Every Claude call has a fixed fallback, so the app works without an API key.

### Supplier (100)

| Signal | Max | Rule |
|---|---|---|
| Status and age | 25 | Dissolved, liquidation or administration 0; under 3 months 5; under 2 years 15; otherwise 25 |
| Filing health | 20 | Minus 10 per overdue item (accounts, confirmation statement); insolvency history 0 |
| Business match | 10 | SIC codes fit the item 10, unclear 5, no 0 |
| Price sanity | 20 | Within range or under 20% below 20; 20-40% below 10; over 40% below 0 ("too good to be true") |
| Payment terms | 15 | Card, deposit or pay on delivery 15; invoice or net terms 10; full payment up front 0; urgency wording minus 5 |
| Contact consistency | 10 | Company email domain 5; payee name matches the registered name 5 |

Bands:

| Score | Band |
|---|---|
| 70+ | Green: Low risk |
| 40-69 | Amber: Check before paying |
| Under 40 | Red: High risk |

Known items (fridge, freezer, fan, coffee machine, oven) use a fixed UK price table. Claude estimates prices for other items if an API key is set; otherwise the signal scores a neutral 10.

### Business buyer (100)

| Signal | Max | Rule |
|---|---|---|
| Status and age | 25 | Same as supplier |
| Filing health | 20 | Same as supplier |
| Order size vs business | 20 | Dormant accounts 0; under 1 year old and order over £5,000 5; accounts type unknown 10; otherwise 20 |
| Platform track record | 20 | No history 10; otherwise 2 per completed order (cap 20), minus 5 per late payment and 10 per no-show; floor 0 |
| Commitment | 15 | Card pre-authorisation or a deposit of 30% or more 15; a smaller deposit 8; none 0 |

Recommended terms:

| Score | Terms |
|---|---|
| 75+ | Offer standard 30-day terms |
| 50-74 | Accept with 30% deposit |
| 30-49 | Accept with 50% deposit or card pre-authorisation |
| Under 30 | Prepayment only |

### Consumer (100)

The consumer scorer reads only four inputs: `phone_verified`, `hold`, `order_value` and `events`. It never uses credit, income or bank data, and a test checks this.

| Signal | Max | Rule |
|---|---|---|
| Verified contact | 20 | Phone verified by one-time code |
| Card hold | 35 | Refundable hold placed: £10 or 20% of the order, whichever is higher |
| Pickup record | 35 | Start at 15, plus 5 per pickup, minus 15 per no-show in the last 90 days; older no-shows ignored; capped at 0-35 |
| Order fit | 10 | Order at or below 3x the average past order 10; no history 5; above that 0 |

Vendor action:

| Score | Action |
|---|---|
| 70+ | Accept: start preparing before arrival |
| 40-69 | Accept: prepare on arrival or take the hold |
| Under 40 | Ask to prepay |

## Run

```powershell
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
.\.venv\Scripts\streamlit.exe run app.py
```

No API keys are needed. Optional settings in `.env`:

| Variable | Effect when set |
|---|---|
| `CH_API_KEY` | Live Companies House lookups. Fictional demo names always use fixture data. Without it, other companies are not scored. |
| `ANTHROPIC_API_KEY` | Claude quote extraction, SIC fit and summaries. `ANTHROPIC_MODEL` defaults to `claude-sonnet-5-5`. Limited to 100 calls a day across all visitors, then the fixed fallbacks take over. |
| `STRIPE_SECRET_KEY` | Card holds use a Stripe test-mode PaymentIntent with manual capture. Only `sk_test_` and `rk_test_` keys are used. Without one, holds are labelled "simulated hold". |
| `TRUSTPASS_BASE_URL` | Base address for pass links and QR codes. Default: the address the app is open at. |
| `TRUSTPASS_DATA_DIR` | Folder for the history files. Default `data/`. |

Run the tests with `.\.venv\Scripts\python.exe -m pytest -q`.

## Deploy

On Streamlit Community Cloud:

| Setting | Value |
|---|---|
| Main file path | `app.py` |
| Python version (Advanced settings) | 3.12 |
| Secrets (Advanced settings) | All optional: `CH_API_KEY`, `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL`, `STRIPE_SECRET_KEY` (test key only), `TRUSTPASS_BASE_URL` |

Enter secrets as top-level TOML, for example `CH_API_KEY = "..."`, not under a `[section]`: the app reads them as environment variables. With no secrets the app runs on sample data. If you set `ANTHROPIC_API_KEY`, also set a spend limit on it in the Claude Console, because a restart resets the daily call count. Storage is temporary, so passes and history are lost when the app restarts.

## Project layout

| File | Purpose |
|---|---|
| `app.py` | Home page |
| `pages/` | The three flows and the Trust Pass viewer |
| `trust_engine.py` | Shared signal and profile model, role configs, and the business buyer and consumer rules |
| `scoring.py` | Supplier rules |
| `sources.py` | Companies House client with fixture fallback |
| `store.py` | JSON store for history, passes and disputes, one file per visitor |
| `holds.py` | Stripe or simulated card hold |
| `llm.py` | Claude calls with fallbacks |
| `ui.py` | Shared page components and footer |
| `fixtures.json` | Fictional demo suppliers, business buyers and consumers |
| `test_scoring.py`, `test_trustpass.py` | Tests |

## Data and privacy

- Each browser session has its own `data/history-<id>.json` with its order outcomes, passes and disputes, so visitors don't see each other's data. It starts from the fixtures. Reload the page to start again. Files unused for 8 days are deleted when a new one is created.
- A pass link contains that ID, so anyone with the link can open the pass and record an outcome.
- Consumer history is stored under a hash of the phone number, not the number itself. The hash is unsalted, so use made-up details on a public demo.
- No card or bank details are stored.
- A consumer pass can't be created until the customer ticks "Share my pickup record and hold status with this vendor."
- Consumer passes expire after 24 hours, business passes after 7 days.

## Limits

- Phone verification is simulated: the code is shown on screen instead of being sent by SMS.
- Holds are simulated unless a Stripe test key is set.
- The JSON store is for demos. It has no locking or user accounts, so history is not shared between vendors.
- Disputes are logged but not reviewed by anyone.

Public Companies House data for businesses. No credit checks on individuals. Advisory only: never blocks a payment. Every point is explained.
