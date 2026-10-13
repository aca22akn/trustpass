"""TrustPass shared trust model. Pure functions: no I/O, no LLM.

Signal  = {name, points, max, reason, source}
Profile = {role, signals, score, band, label, colour, outcome}
Every role is a list of signals plus outcome tiers; the score is the sum of signal points.
"""
from __future__ import annotations

from datetime import date, timedelta

import scoring

COLOURS = {"green": "#1e8e3e", "amber": "#e8a200", "orange": "#e8710a", "red": "#d93025"}

# Outcome tiers per role: (min score, band, label, outcome). First match wins.
ROLES = {
    "supplier": {
        "title": "Supplier",
        "signals": {"Status & age": 25, "Filing health": 20, "Business match": 10,
                    "Price sanity": 20, "Payment terms": 15, "Contact consistency": 10},
        "tiers": [(70, "green", "Low risk", "Low risk: safe to buy with normal precautions"),
                  (40, "amber", "Check before paying", "Check before paying"),
                  (0, "red", "High risk", "High risk: do not pay up front")],
    },
    "business": {
        "title": "Business buyer",
        "signals": {"Status & age": 25, "Filing health": 20, "Order size vs business": 20,
                    "Platform track record": 20, "Commitment": 15},
        "tiers": [(75, "green", "Low risk", "Offer standard 30-day terms"),
                  (50, "amber", "Moderate risk", "Accept with 30% deposit"),
                  (30, "orange", "Elevated risk", "Accept with 50% deposit or card pre-authorisation"),
                  (0, "red", "High risk", "Prepayment only")],
        "pass_hours": 24 * 7,
    },
    "consumer": {
        "title": "Consumer pre-order",
        "signals": {"Verified contact": 20, "Card hold": 35, "Pickup record": 35, "Order fit": 10},
        "tiers": [(70, "green", "Reliable", "Accept: start preparing before arrival"),
                  (40, "amber", "Some risk", "Accept: prepare on arrival or take the hold"),
                  (0, "red", "Unproven", "Ask to prepay")],
        "pass_hours": 24,
    },
}

# The only consumer inputs the engine may read. No credit, income or bank data exists here.
CONSUMER_FIELDS = ("phone_verified", "hold", "order_value", "events")
NO_SHOW_WINDOW_DAYS = 90


def signal(name: str, rule: dict, source: str) -> dict:
    return {"name": name, "points": rule["points"], "max": rule["max"],
            "reason": rule["reason"], "source": source}


def _rule(points: int, max_points: int, reason: str) -> dict:
    return {"points": int(points), "max": int(max_points), "reason": reason}


def make_profile(role: str, signals: list[dict]) -> dict:
    cfg = ROLES[role]
    assert [s["name"] for s in signals] == list(cfg["signals"]), "signals must match role config"
    assert all(s["max"] == cfg["signals"][s["name"]] for s in signals), "max must match role config"
    score = sum(s["points"] for s in signals)
    band, label, outcome = next((b, l, o) for m, b, l, o in cfg["tiers"] if score >= m)
    return {"role": role, "signals": signals, "score": score, "total": score,
            "band": band, "label": label, "colour": COLOURS[band], "outcome": outcome}


def _company_source(company: dict | None) -> str:
    src = (company or {}).get("source")
    return "Companies House (live)" if src == "live" else "Companies House (demo data)"


def _event_date(e: dict) -> date | None:
    return scoring._parse_date(e.get("date"))


# --- Supplier -----------------------------------------------------------------
def evaluate_supplier(company: dict | None, quote: dict, sic_fit: str,
                      price_range: dict | None, today: date) -> dict:
    company = company or {}
    registered = company.get("company_name") if company.get("found") else None
    ch = _company_source(company)
    fit_src = "AI classification of SIC codes" if sic_fit in ("yes", "no") else "SIC codes (no AI verdict)"
    price_src = f"Quote vs {price_range.get('source', 'reference')}" if price_range else "Quote"
    return make_profile("supplier", [
        signal("Status & age", scoring.score_status_age(company, today), ch),
        signal("Filing health", scoring.score_filing(company), ch),
        signal("Business match", scoring.score_business_match(sic_fit, company.get("sic_codes")), fit_src),
        signal("Price sanity", scoring.score_price(quote.get("price"), price_range), price_src),
        signal("Payment terms", scoring.score_payment_terms(quote.get("payment_terms")), "Quote"),
        signal("Contact consistency",
               scoring.score_contact(quote.get("email"), quote.get("payee_name"), registered),
               "Quote + Companies House"),
    ])


# --- Business buyer -------------------------------------------------------------
def score_order_size(company: dict | None, order_value, today: date) -> dict:
    if not company or not company.get("found"):
        return _rule(10, 20, "Size unknown (company not found)")
    value = float(order_value or 0)
    acc_type = (company.get("last_accounts_type") or "").lower()
    created = scoring._parse_date(company.get("date_of_creation"))
    age_days = (today - created).days if created else None
    if acc_type == "dormant":
        return _rule(0, 20, f"Dormant accounts (no trading) but ordering £{value:,.0f}")
    if age_days is not None and age_days < 365 and value > 5000:
        return _rule(5, 20, f"Under 1 year old and ordering £{value:,.0f} (over £5,000)")
    if not acc_type:
        return _rule(10, 20, "Size unknown (no accounts filed yet)")
    return _rule(20, 20, f"'{acc_type}' accounts: £{value:,.0f} order is proportionate")


def score_business_track(events: list[dict]) -> dict:
    if not events:
        return _rule(10, 20, "No TrustPass history yet (neutral)")
    done = sum(e.get("kind") == "completed" for e in events)
    late = sum(e.get("kind") == "late" for e in events)
    noshow = sum(e.get("kind") == "no_show" for e in events)
    points = max(0, min(20, 2 * done) - 5 * late - 10 * noshow)
    return _rule(points, 20, f"{done} completed (+2 each, cap 20), {late} late (-5), {noshow} no-show (-10)")


def score_commitment(deposit_pct, card_preauth: bool) -> dict:
    pct = float(deposit_pct or 0)
    if card_preauth:
        return _rule(15, 15, "Card pre-authorisation offered")
    if pct >= 30:
        return _rule(15, 15, f"{pct:.0f}% deposit")
    if pct > 0:
        return _rule(8, 15, f"{pct:.0f}% deposit (under 30%)")
    return _rule(0, 15, "No deposit or card pre-authorisation")


def evaluate_business(company: dict | None, order: dict, events: list[dict], today: date) -> dict:
    ch = _company_source(company)
    return make_profile("business", [
        signal("Status & age", scoring.score_status_age(company, today), ch),
        signal("Filing health", scoring.score_filing(company), ch),
        signal("Order size vs business", score_order_size(company, order.get("order_value"), today),
               f"{ch} + order"),
        signal("Platform track record", score_business_track(events), "TrustPass history"),
        signal("Commitment", score_commitment(order.get("deposit_pct"), bool(order.get("card_preauth"))),
               "Order terms"),
    ])


# --- Consumer -------------------------------------------------------------------
def score_verified_contact(verified: bool) -> dict:
    return _rule(20, 20, "Phone verified by one-time code") if verified else \
        _rule(0, 20, "Phone not verified")


def score_card_hold(hold: dict | None) -> dict:
    if hold and hold.get("placed"):
        return _rule(35, 35, f"£{float(hold.get('amount', 0)):,.2f} refundable hold placed "
                             f"({hold.get('mode', 'simulated hold')})")
    return _rule(0, 35, "No card hold placed")


def score_pickup_record(events: list[dict], today: date) -> dict:
    if not events:
        return _rule(15, 35, "No pickup history yet (neutral)")
    done = sum(e.get("kind") == "completed" for e in events)
    cutoff = today - timedelta(days=NO_SHOW_WINDOW_DAYS)
    noshows = [e for e in events if e.get("kind") == "no_show"]
    recent = [e for e in noshows if (_event_date(e) or date.min) >= cutoff]
    ignored = len(noshows) - len(recent)
    points = max(0, min(35, 15 + 5 * done - 15 * len(recent)))
    reason = f"{done} pickups (+5 each), {len(recent)} no-shows in last 90 days (-15 each)"
    if ignored:
        reason += f"; {ignored} older no-show(s) ignored"
    return _rule(points, 35, reason)


def score_order_fit(order_value, events: list[dict]) -> dict:
    values = [float(e["value"]) for e in events if e.get("value")]
    if not values:
        return _rule(5, 10, "No past orders to compare (neutral)")
    try:
        value = float(order_value)
    except (TypeError, ValueError):
        return _rule(5, 10, "Order value unknown")
    avg = sum(values) / len(values)
    if value <= 3 * avg:
        return _rule(10, 10, f"£{value:,.2f} is in line with average past order £{avg:,.2f}")
    return _rule(0, 10, f"£{value:,.2f} is over 3x average past order £{avg:,.2f}")


def evaluate_consumer(data: dict, today: date) -> dict:
    """Reads ONLY CONSUMER_FIELDS. No credit, income or bank data is ever used."""
    verified, hold, order_value, events = (data.get(k) for k in CONSUMER_FIELDS)
    events = events or []
    hold_src = (hold or {}).get("mode") or "Card hold"
    return make_profile("consumer", [
        signal("Verified contact", score_verified_contact(bool(verified)), "One-time code (simulated SMS)"),
        signal("Card hold", score_card_hold(hold), hold_src),
        signal("Pickup record", score_pickup_record(events, today), "TrustPass history"),
        signal("Order fit", score_order_fit(order_value, events), "TrustPass history"),
    ])


def hold_amount(order_value) -> float:
    try:
        return round(max(10.0, 0.2 * float(order_value or 0)), 2)
    except (TypeError, ValueError):
        return 10.0
