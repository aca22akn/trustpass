"""Deterministic Trust Score rules. Pure functions: no I/O, no LLM.

Every function returns {"points", "max", "reason"} so each point is traceable.
"""
from __future__ import annotations

import re
from datetime import date

DEAD_STATUSES = {
    "dissolved", "liquidation", "administration", "receivership",
    "insolvency-proceedings", "converted-closed", "voluntary-arrangement", "removed",
}
FREE_WEBMAIL = {
    "gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.uk", "hotmail.com", "hotmail.co.uk",
    "outlook.com", "live.com", "live.co.uk", "msn.com", "icloud.com", "me.com", "aol.com",
    "protonmail.com", "proton.me", "gmx.com", "gmx.co.uk", "mail.com", "yandex.com",
    "btinternet.com", "sky.com", "talktalk.net", "zoho.com",
}
URGENCY_PATTERNS = [
    r"\btoday\b", r"\bto secure\b", r"\bimmediately\b", r"\burgent(ly)?\b", r"\bright now\b",
    r"\bwithin 24 ?h", r"\blimited stock\b", r"\blast (one|unit)s?\b", r"\bbefore it'?s gone\b",
]
COMPANY_SUFFIXES = r"\b(ltd|limited|plc|llp|co|company)\b"


def _result(points: int, max_points: int, reason: str) -> dict:
    return {"points": int(points), "max": int(max_points), "reason": reason}


def _parse_date(value) -> date | None:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def score_status_age(company: dict | None, today: date) -> dict:
    if not company or not company.get("found"):
        return _result(0, 25, "Not found on Companies House")
    status = (company.get("company_status") or "").lower()
    if status in DEAD_STATUSES:
        return _result(0, 25, f"Company status is '{status}'")
    created = _parse_date(company.get("date_of_creation"))
    if created is None:
        return _result(0, 25, "Incorporation date unknown")
    days = (today - created).days
    if days < 91:
        return _result(5, 25, f"Incorporated only {max(days, 0) // 7} weeks ago (under 3 months)")
    if days < 730:
        return _result(15, 25, f"Incorporated {days // 30} months ago (under 2 years)")
    return _result(25, 25, f"{status.capitalize() or 'Registered'} for {days // 365} years")


def score_filing(company: dict | None) -> dict:
    if not company or not company.get("found"):
        return _result(0, 20, "No filing record (company not found)")
    if company.get("has_insolvency_history"):
        return _result(0, 20, "Has insolvency history")
    overdue = []
    if company.get("accounts_overdue"):
        overdue.append("accounts")
    if company.get("confirmation_overdue"):
        overdue.append("confirmation statement")
    if not overdue:
        return _result(20, 20, "Filings up to date")
    return _result(max(0, 20 - 10 * len(overdue)), 20, "Overdue: " + ", ".join(overdue))


def score_business_match(sic_fit: str, sic_codes: list | None) -> dict:
    codes = ", ".join(sic_codes or []) or "none"
    if not sic_codes:
        return _result(5, 10, "No SIC codes on record, so fit is unclear")
    if sic_fit == "yes":
        return _result(10, 10, f"SIC {codes} fits this item")
    if sic_fit == "no":
        return _result(0, 10, f"SIC {codes} does not match selling this item")
    return _result(5, 10, f"SIC {codes}: fit unclear")


def score_price(price, price_range: dict | None) -> dict:
    try:
        price = float(price) if price not in (None, "") else None
    except (TypeError, ValueError):
        price = None
    if price is None or price <= 0:
        return _result(10, 20, "No price given to compare")
    if not price_range or not price_range.get("low"):
        return _result(10, 20, "No reference price for this item")
    low, high = float(price_range["low"]), float(price_range.get("high") or price_range["low"])
    ref = f"typical £{low:,.0f}-£{high:,.0f}"
    if price >= low:
        return _result(20, 20, f"£{price:,.0f} is in line with {ref}")
    below = (low - price) / low
    if below < 0.20:
        return _result(20, 20, f"£{price:,.0f} is close to {ref} ({below:.0%} below)")
    if below <= 0.40:
        return _result(10, 20, f"£{price:,.0f} is {below:.0%} below {ref}")
    return _result(0, 20, f"Too good to be true: £{price:,.0f} is {below:.0%} below {ref}")


def score_payment_terms(terms: str | None) -> dict:
    t = (terms or "").lower()
    if not t.strip():
        return _result(5, 15, "No payment terms given")
    if re.search(r"100\s*%|full payment|payment in full|paid in full|full amount", t):
        points, reason = 0, "Full payment up front: no protection if goods never arrive"
    elif re.search(r"\bcard\b|on delivery|on collection|\bdeposit\b|cash on delivery|\bcod\b", t):
        points, reason = 15, "Protected terms (card, deposit or pay on delivery)"
    elif re.search(r"up ?front|in advance|before dispatch|prior to dispatch", t):
        points, reason = 0, "Full payment up front: no protection if goods never arrive"
    elif re.search(r"invoice|\bnet\b|\d+\s*days", t):
        points, reason = 10, "Invoice / net terms"
    else:
        points, reason = 5, "Payment terms unclear"
    urgency = [p for p in URGENCY_PATTERNS if re.search(p, t)]
    if urgency:
        points = max(0, points - 5)
        reason += "; urgency pressure (-5)"
    return _result(points, 15, reason)


def _norm_name(name: str | None) -> str:
    n = re.sub(r"[^a-z0-9 ]", " ", (name or "").lower())
    n = re.sub(COMPANY_SUFFIXES, " ", n)
    return " ".join(n.split())


def score_contact(email: str | None, payee_name: str | None, registered_name: str | None) -> dict:
    points, parts = 0, []
    domain = (email or "").strip().lower().rpartition("@")[2]
    if not email or "@" not in email or not domain:
        parts.append("no email given")
    elif domain in FREE_WEBMAIL:
        parts.append(f"free webmail ({domain})")
    else:
        points += 5
        parts.append(f"company email domain ({domain})")
    if not payee_name:
        parts.append("payee name not given")
    elif registered_name and _norm_name(payee_name) == _norm_name(registered_name):
        points += 5
        parts.append("payee matches registered name")
    else:
        parts.append(f"payee '{payee_name}' does not match registered name")
    text = "; ".join(parts)
    return _result(points, 10, text[:1].upper() + text[1:])


def band(total: int) -> dict:
    if total >= 70:
        return {"band": "green", "label": "Low risk", "colour": "#1e8e3e"}
    if total >= 40:
        return {"band": "amber", "label": "Check before paying", "colour": "#e8a200"}
    return {"band": "red", "label": "High risk", "colour": "#d93025"}


def score_supplier(company: dict | None, quote: dict, sic_fit: str,
                   price_range: dict | None, today: date) -> dict:
    company = company or {}
    registered = company.get("company_name") if company.get("found") else None
    signals = [
        ("Status & age", score_status_age(company, today)),
        ("Filing health", score_filing(company)),
        ("Business match", score_business_match(sic_fit, company.get("sic_codes"))),
        ("Price sanity", score_price(quote.get("price"), price_range)),
        ("Payment terms", score_payment_terms(quote.get("payment_terms"))),
        ("Contact consistency", score_contact(quote.get("email"), quote.get("payee_name"), registered)),
    ]
    total = sum(s["points"] for _, s in signals)
    return {
        "total": total,
        **band(total),
        "signals": [{"signal": name, **s} for name, s in signals],
    }
