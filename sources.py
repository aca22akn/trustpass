"""Companies House client with fixture fallback."""
from __future__ import annotations

import json
import os
from datetime import date, timedelta
from pathlib import Path

import requests

CH_BASE = "https://api.company-information.service.gov.uk"
TIMEOUT = 5
FIXTURES_PATH = Path(__file__).with_name("fixtures.json")


def load_fixtures() -> dict:
    return json.loads(FIXTURES_PATH.read_text(encoding="utf-8"))


def _fixture_company(raw: dict, today: date) -> dict:
    c = dict(raw)
    c["date_of_creation"] = (today - timedelta(days=c.pop("incorporated_days_ago"))).isoformat()
    c.update(found=True, source="demo")
    return c


def _not_found(name: str, source: str, error: str = "") -> dict:
    return {"found": False, "source": source, "company_name": None, "query": name,
            "sic_codes": [], "error": error}


def _fixture_lookup(name: str, today: date) -> dict | None:
    key = name.strip().lower()
    fx = load_fixtures()
    entries = [(s["quote"]["name"], s["company"]) for s in fx["suppliers"]]
    entries += [(b["order"]["name"], b["company"]) for b in fx.get("business_buyers", [])]
    for display, company in entries:
        if key in (display.lower(), company["company_name"].lower()):
            return _fixture_company(company, today)
    return None


def _live_lookup(name: str, api_key: str) -> dict:
    auth = (api_key, "")
    r = requests.get(f"{CH_BASE}/search/companies", params={"q": name, "items_per_page": 5},
                     auth=auth, timeout=TIMEOUT)
    r.raise_for_status()
    items = r.json().get("items") or []
    if not items:
        return _not_found(name, "live")
    number = items[0]["company_number"]
    p = requests.get(f"{CH_BASE}/company/{number}", auth=auth, timeout=TIMEOUT)
    p.raise_for_status()
    d = p.json()
    return {
        "found": True,
        "source": "live",
        "company_name": d.get("company_name"),
        "company_number": d.get("company_number", number),
        "company_status": d.get("company_status"),
        "date_of_creation": d.get("date_of_creation"),
        "accounts_overdue": bool((d.get("accounts") or {}).get("overdue")),
        "confirmation_overdue": bool((d.get("confirmation_statement") or {}).get("overdue")),
        "has_insolvency_history": bool(d.get("has_insolvency_history")),
        "sic_codes": d.get("sic_codes") or [],
        "previous_company_names": [x.get("name") for x in d.get("previous_company_names") or []],
        "last_accounts_type": ((d.get("accounts") or {}).get("last_accounts") or {}).get("type"),
    }


def lookup_company(name: str, today: date | None = None) -> dict:
    """Fixture names always use demo data (they are fictional); otherwise try live CH."""
    today = today or date.today()
    if not name or not name.strip():
        return _not_found(name, "demo", "no name given")
    fixture = _fixture_lookup(name, today)
    if fixture:
        return fixture
    api_key = os.getenv("CH_API_KEY", "").strip()
    if not api_key:
        return _not_found(name, "demo", "Live Companies House lookups are off, so only the "
                          "fictional demo companies can be checked.")
    try:
        return _live_lookup(name, api_key)
    except (requests.RequestException, ValueError, KeyError) as e:
        return _not_found(name, "demo", f"Companies House lookup failed ({type(e).__name__}). Try again later.")
