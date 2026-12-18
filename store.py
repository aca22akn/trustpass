"""JSON-file store for TrustPass platform history, passes and disputes.

One file per visitor: data/history-<visitor>.json (override the folder with
TRUSTPASS_DATA_DIR). Seeded from fixtures.json. Stores outcomes and pass inputs only: no bank
or card details.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
from datetime import date, datetime, timedelta
from pathlib import Path

import streamlit as st

import sources
import trust_engine

PASS_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L
KEEP_DAYS = 8  # longer than the longest pass


def visitor() -> str:
    """Whose file to use: the pass link being viewed, else this browser session's own."""
    return (st.session_state.get("tp_link")
            or st.session_state.setdefault("tp_visitor", secrets.token_hex(16)))


def link_visitor(token: str | None) -> str | None:
    """Visitor token from a pass link. Checked because it becomes part of a file name."""
    return token if re.fullmatch(r"[0-9a-f]{32}", token or "") else None


def _path() -> Path:
    base = os.getenv("TRUSTPASS_DATA_DIR", "").strip() or Path(__file__).with_name("data")
    return Path(base) / f"history-{visitor()}.json"


def _now() -> datetime:
    return datetime.now().replace(microsecond=0)


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")


def consumer_party_id(name: str, phone: str) -> str:
    """Keyed by a hash of the phone number, so the history file never holds raw numbers."""
    digits = re.sub(r"\D", "", phone or "")
    key = digits or slug(name)
    return "consumer:" + hashlib.sha256(key.encode()).hexdigest()[:12]


def business_party_id(name: str, company: dict | None = None) -> str:
    number = (company or {}).get("company_number") if (company or {}).get("found") else None
    return f"business:{number or slug(name)}"


def _seed() -> dict:
    fx = sources.load_fixtures()
    today = date.today()
    events = []

    def add(party_id, role, history):
        for h in history:
            events.append({"party_id": party_id, "role": role, "kind": h["kind"],
                           "value": h.get("value"), "seed": True,
                           "date": (today - timedelta(days=h["days_ago"])).isoformat()})

    for b in fx.get("business_buyers", []):
        add(business_party_id(b["order"]["name"], {**b["company"], "found": True}), "business", b["history"])
    for c in fx.get("consumers", []):
        add(consumer_party_id(c["name"], c["phone"]), "consumer", c["history"])
    return {"events": events, "passes": {}, "disputes": []}


def load() -> dict:
    path = _path()
    if not path.exists():
        return _seed()
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _seed()


def save(data: dict) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        _delete_old(path.parent)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    tmp.replace(path)


def _delete_old(folder: Path) -> None:
    cutoff = (datetime.now() - timedelta(days=KEEP_DAYS)).timestamp()
    for f in folder.glob("history-*.json"):
        try:
            if f.stat().st_mtime < cutoff:
                f.unlink()
        except OSError:  # another visitor's request deleted it first
            pass


def reset() -> None:
    save(_seed())


def events_for(party_id: str) -> list[dict]:
    return [e for e in load()["events"] if e["party_id"] == party_id]


# --- passes -------------------------------------------------------------------
def _new_id(existing: dict) -> str:
    while True:
        pid = "TP-" + "".join(secrets.choice(PASS_ALPHABET) for _ in range(4))
        if pid not in existing:
            return pid


def create_pass(role: str, party_id: str, display_name: str, inputs: dict, consent: bool) -> str:
    """inputs: everything except history (business: company+order; consumer: phone_verified, hold, order_value)."""
    if role == "consumer" and not consent:
        raise PermissionError("Consumer consent is required before a pass is shared")
    data = load()
    pid = _new_id(data["passes"])
    created = _now()
    data["passes"][pid] = {
        "id": pid, "role": role, "party_id": party_id, "name": display_name,
        "inputs": inputs, "consent": bool(consent),
        "created_at": created.isoformat(),
        "expires_at": (created + timedelta(hours=trust_engine.ROLES[role]["pass_hours"])).isoformat(),
        "outcomes": [], "dispute": None,
    }
    save(data)
    return pid


def get_pass(pass_id: str) -> dict | None:
    return load()["passes"].get((pass_id or "").strip().upper())


def is_expired(p: dict, now: datetime | None = None) -> bool:
    return (now or _now()) > datetime.fromisoformat(p["expires_at"])


def pass_profile(p: dict, today: date | None = None) -> dict:
    """Recompute live from stored inputs + current platform history."""
    today = today or date.today()
    events = events_for(p["party_id"])
    if p["role"] == "consumer":
        return trust_engine.evaluate_consumer({**p["inputs"], "events": events}, today)
    return trust_engine.evaluate_business(p["inputs"]["company"], p["inputs"]["order"], events, today)


def record_outcome(pass_id: str, kind: str) -> None:
    """Vendor closes the loop: 'completed' or 'no_show'. Appends to platform history."""
    if kind not in ("completed", "no_show", "late"):
        raise ValueError(kind)
    data = load()
    p = data["passes"][pass_id]
    value = (p["inputs"].get("order_value") if p["role"] == "consumer"
             else p["inputs"]["order"].get("order_value"))
    at = _now().isoformat()
    data["events"].append({"party_id": p["party_id"], "role": p["role"], "kind": kind,
                           "value": value, "date": date.today().isoformat(), "pass_id": pass_id})
    p["outcomes"].append({"kind": kind, "at": at})
    save(data)


def add_dispute(pass_id: str, note: str = "") -> None:
    data = load()
    entry = {"pass_id": pass_id, "note": note, "status": "under review", "at": _now().isoformat()}
    data["disputes"].append(entry)
    data["passes"][pass_id]["dispute"] = entry
    save(data)
