"""All Claude calls. Each returns validated data, or a safe default on any failure.

The LLM never scores: it only extracts, classifies and explains.
"""
from __future__ import annotations

import json
import os
import threading
from datetime import date

try:
    import anthropic
except ImportError:  # app must still run without the SDK
    anthropic = None

TIMEOUT_S = 25
MAX_PROMPT_CHARS = 15000
# shortcut: counted in memory, so a restart resets it; keep a spend limit on the API key too.
DAILY_CALL_LIMIT = 100
_usage = {"day": None, "calls": 0}
_usage_lock = threading.Lock()

# Curated typical UK prices (new, commercial grade). Checked before any LLM call
# so demo results are deterministic.
PRICE_TABLE = {
    "fridge": {"low": 1400, "high": 3500},
    "refrigerator": {"low": 1400, "high": 3500},
    "freezer": {"low": 1200, "high": 3200},
    "coffee machine": {"low": 2000, "high": 8000},
    "espresso": {"low": 2000, "high": 8000},
    "oven": {"low": 1500, "high": 6000},
    "fan": {"low": 80, "high": 400},
}


def _model() -> str:
    return os.getenv("ANTHROPIC_MODEL", "").strip() or "claude-sonnet-5-5"


def llm_available() -> bool:
    return (anthropic is not None and bool(os.getenv("ANTHROPIC_API_KEY", "").strip())
            and not (_usage["day"] == date.today() and _usage["calls"] >= DAILY_CALL_LIMIT))


def _take_call() -> bool:
    """Count one call against the daily limit shared by all visitors. False if none are left."""
    with _usage_lock:
        if _usage["day"] != date.today():
            _usage.update(day=date.today(), calls=0)
        if _usage["calls"] >= DAILY_CALL_LIMIT:
            return False
        _usage["calls"] += 1
        return True


def _call_json(prompt: str, schema: dict, max_tokens: int = 2000) -> dict | None:
    """One structured-output call. Returns parsed JSON or None on any failure."""
    if not llm_available() or not _take_call():
        return None
    try:
        client = anthropic.Anthropic(timeout=TIMEOUT_S, max_retries=1)
        resp = client.messages.create(
            model=_model(),
            max_tokens=max_tokens,
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": schema}},
            messages=[{"role": "user", "content": prompt[:MAX_PROMPT_CHARS]}],
        )
        if resp.stop_reason in ("refusal", "max_tokens"):
            return None
        text = next((b.text for b in resp.content if b.type == "text"), "")
        data = json.loads(text)
        return data if isinstance(data, dict) else None
    except Exception:  # network, auth, schema, parse: always fall back
        return None


# 1. Quote extraction -------------------------------------------------------
QUOTE_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string"},
        "price": {"type": "number"},
        "payment_terms": {"type": "string"},
        "email": {"type": "string"},
        "payee_name": {"type": "string"},
    },
    "required": ["name", "price", "payment_terms", "email", "payee_name"],
    "additionalProperties": False,
}


def extract_quote(text: str) -> dict:
    """Pull supplier fields from pasted quote text. Fallback: {} (user fills form)."""
    if not text or not text.strip():
        return {}
    data = _call_json(
        "Extract the supplier details from this UK supplier quote. Use an empty string "
        "(or 0 for price) for anything not stated. price is the total in GBP as a number. "
        "payee_name is the bank account holder name if given. Copy payment terms verbatim.\n\n"
        f"<quote>\n{text[:6000]}\n</quote>",
        QUOTE_SCHEMA,
    )
    if not data:
        return {}
    out = {}
    for k in ("name", "payment_terms", "email", "payee_name"):
        v = data.get(k)
        if isinstance(v, str) and v.strip():
            out[k] = v.strip()
    try:
        price = float(data.get("price") or 0)
        if price > 0:
            out["price"] = price
    except (TypeError, ValueError):
        pass
    return out


# 2. SIC fit ----------------------------------------------------------------
SIC_SCHEMA = {
    "type": "object",
    "properties": {"fit": {"type": "string", "enum": ["yes", "unclear", "no"]}},
    "required": ["fit"],
    "additionalProperties": False,
}


def sic_fit(item: str, sic_codes: list) -> str:
    """Does a company with these UK SIC codes plausibly sell this item? Fallback 'unclear'."""
    if not item or not sic_codes:
        return "unclear"
    data = _call_json(
        f"A UK small business wants to buy: {item}. The supplier's UK SIC 2007 codes are "
        f"{', '.join(sic_codes)}. Would a company with these SIC codes plausibly sell or supply "
        "this item? Answer 'yes' if clearly consistent (e.g. wholesale/retail of machinery or "
        "appliances), 'no' if the codes describe an unrelated activity or a generic catch-all "
        "like 82990, otherwise 'unclear'.",
        SIC_SCHEMA, max_tokens=500,
    )
    fit = (data or {}).get("fit")
    return fit if fit in ("yes", "unclear", "no") else "unclear"


# 3. Price range ------------------------------------------------------------
PRICE_SCHEMA = {
    "type": "object",
    "properties": {"low": {"type": "number"}, "high": {"type": "number"}},
    "required": ["low", "high"],
    "additionalProperties": False,
}


def price_range(item: str) -> dict | None:
    """Typical UK price range (GBP) for new commercial equipment. None if unknown."""
    key = (item or "").lower()
    for word, rng in PRICE_TABLE.items():
        if word in key:
            return {**rng, "source": "reference table"}
    if not key.strip():
        return None
    data = _call_json(
        f"Typical price range in GBP for a NEW commercial-grade '{item}' bought by a UK "
        "small food business from a legitimate supplier. Give a realistic low and high.",
        PRICE_SCHEMA, max_tokens=500,
    )
    try:
        low, high = float(data["low"]), float(data["high"])
        if 0 < low <= high:
            return {"low": low, "high": high, "source": "AI estimate"}
    except (TypeError, ValueError, KeyError):
        pass
    return None


# 4. Explanation ------------------------------------------------------------
EXPLAIN_SCHEMA = {
    "type": "object",
    "properties": {
        "suppliers": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "summary": {"type": "string"},
                    "action": {"type": "string"},
                },
                "required": ["name", "summary", "action"],
                "additionalProperties": False,
            },
        },
        "recommendation": {"type": "string"},
    },
    "required": ["suppliers", "recommendation"],
    "additionalProperties": False,
}


def _sig_name(s: dict) -> str:
    return s.get("name") or s.get("signal", "")


def _weakest(signals: list) -> list:
    lost = [s for s in signals if s["points"] < s["max"]]
    return sorted(lost, key=lambda s: s["points"] / s["max"])


def _fallback_action(signals: list) -> str:
    by = {_sig_name(s): s for s in signals}
    if by["Payment terms"]["points"] < 15:
        return ("Pay by card or a part deposit with the balance on delivery. Never send 100% "
                "by bank transfer up front.")
    if by["Contact consistency"]["points"] < 10:
        return ("Call the company on a number from its own website and check the payee name "
                "with your bank's Confirmation of Payee before sending money.")
    if by["Status & age"]["points"] < 25 or by["Filing health"]["points"] < 20:
        return "Ask for trade references or a VAT number, and pay by card for chargeback protection."
    if by["Price sanity"]["points"] < 20:
        return "Ask why the price is below market and get the exact model number in writing."
    return "Get a written invoice in the company's name and pay by card where possible."


def _fallback_summary(name: str, r: dict) -> str:
    weak = _weakest(r["signals"])
    first = f"{name} scores {r['total']}/100 ({r['label']})."
    if not weak:
        return first + " Every check passed."
    return first + f" Biggest concern: {_sig_name(weak[0]).lower()} ({weak[0]['reason']})."


def _fallback_recommendation(results: list) -> str:
    best = max(results, key=lambda x: x["result"]["total"])
    r = best["result"]
    if r["band"] == "red":
        return ("Don't pay any of these suppliers yet. All are high risk. "
                "Get another quote from an established supplier.")
    caveat = "" if r["band"] == "green" else " Do the checks above before you pay."
    reds = [x["name"] for x in results if x["result"]["band"] == "red"]
    avoid = f" Avoid {', '.join(reds)}." if reds else ""
    return f"Buy from {best['name']} ({r['total']}/100, {r['label']}).{caveat}{avoid}"


def explain(results: list) -> dict:
    """results: [{"name", "result": score_supplier output}].
    Returns {"suppliers": {name: {"summary", "action"}}, "recommendation", "source"}."""
    fallback = {
        "suppliers": {x["name"]: {"summary": _fallback_summary(x["name"], x["result"]),
                                  "action": _fallback_action(x["result"]["signals"])}
                      for x in results},
        "recommendation": _fallback_recommendation(results) if results else "",
        "source": "template",
    }
    if not results:
        return fallback
    payload = [{"name": x["name"], "score": x["result"]["total"], "band": x["result"]["label"],
                "signals": x["result"]["signals"]} for x in results]
    data = _call_json(
        "You are a UK fraud-prevention adviser helping a small business with no fraud team "
        "choose a supplier. Scores below were computed by fixed rules; do NOT change or "
        "recompute them. For each supplier write a plain-English summary of exactly 2 "
        "sentences, citing the specific signals that drove the score, and one concrete "
        "'protect yourself' action (e.g. pay by card, Confirmation of Payee, call a number "
        "from the official website). Then write a 1-2 sentence overall recommendation that "
        "names exactly one supplier to buy from (the highest score), or says to buy from none "
        "if every supplier is high risk. Use the supplier names exactly as given.\n\n"
        + json.dumps(payload, indent=1),
        EXPLAIN_SCHEMA,
    )
    if not data:
        return fallback
    out = {"suppliers": dict(fallback["suppliers"]), "source": "ai"}
    for s in data.get("suppliers") or []:
        if s.get("name") in out["suppliers"] and s.get("summary") and s.get("action"):
            out["suppliers"][s["name"]] = {"summary": s["summary"].strip(),
                                           "action": s["action"].strip()}
    rec = (data.get("recommendation") or "").strip()
    best = max(results, key=lambda x: x["result"]["total"])
    # Recommendation must agree with the rules: it has to name the top-scoring supplier.
    if best["result"]["band"] != "red" and best["name"].lower() not in rec.lower():
        rec = ""
    out["recommendation"] = rec or fallback["recommendation"]
    return out
