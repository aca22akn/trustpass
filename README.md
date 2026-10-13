# SupplierCheck

**Check a supplier before you pay them.**

Purchase scams and fake suppliers are the most common form of APP fraud in the UK, and small businesses don't have a fraud team. SupplierCheck gives each supplier quote a transparent 0-100 **Trust Score**, explains every point, recommends which supplier to buy from, and tells you how to pay safely.

## Run

```powershell
pip install -r requirements.txt
streamlit run app.py
```

In the app, click **Load demo quotes** and then **Check suppliers**. You'll see Northgate in green, ChillPro in amber and FrostDeal in red.

Optional settings in `.env` (the app works without any of them):

```
CH_API_KEY=          # Companies House REST API key (free). Blank = demo data only
ANTHROPIC_API_KEY=   # enables quote extraction, SIC fit and plain-English explanations
ANTHROPIC_MODEL=claude-sonnet-5-5
```

Tests: `pytest -q`

## How it works

| File | Role |
|---|---|
| `scoring.py` | Pure deterministic rules. **The score is never produced by the LLM.** |
| `sources.py` | Companies House search, then a company profile lookup (5s timeout). Falls back to `fixtures.json`. |
| `llm.py` | Claude calls with JSON-schema output. Each one has a hard-coded fallback. |
| `app.py` | Streamlit UI |

### Trust Score (100 points)

| Signal | Max | Rule |
|---|---|---|
| Status & age | 25 | Dissolved, liquidation or administration: 0. Under 3 months: 5. Under 2 years: 15. Older: 25. |
| Filing health | 20 | Lose 10 per overdue item (accounts, confirmation statement). Any insolvency history: 0. |
| Business match | 10 | SIC codes fit the item: 10. Unclear: 5. No fit: 0. |
| Price sanity | 20 | Within range or less than 20% below: 20. 20-40% below: 10. More than 40% below: 0 ("too good to be true"). |
| Payment terms | 15 | Card, deposit or pay on delivery: 15. Invoice or net terms: 10. Full payment up front: 0. Urgency language: minus 5. |
| Contact consistency | 10 | Company email domain: 5. Payee name matches the registered name: 5. |

Bands: **70 and above** is green (Low risk). **40-69** is amber (Check before paying). **Under 40** is red (High risk).

### Notes

- The demo suppliers are **fictional**. Their names always resolve to fixture data and are never looked up live, and the app marks them with a "demo data" badge. Any other name goes to live Companies House when `CH_API_KEY` is set.
- Fixture incorporation dates are stored as "days ago", so FrostDeal is always 4 weeks old and ChillPro about 18 months old.
- Known items (fridge, freezer, fan, coffee machine, oven) use a curated UK price table. Other items use a Claude estimate, or no price check if Claude isn't available.
- If Claude isn't available, explanations fall back to templates built from the score breakdown. If Claude's recommendation doesn't name the top-scoring supplier, the template is used instead.

Uses public Companies House data only. Advisory: never blocks a payment. Does not store bank details.
