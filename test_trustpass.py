from datetime import date, timedelta
from pathlib import Path

import pytest

import holds
import llm
import sources
import store
import trust_engine
import ui

TODAY = date.today()
FX = sources.load_fixtures()
VISITOR = "a" * 32
REAL_VISITOR = store.visitor


@pytest.fixture(autouse=True)
def tmp_store(tmp_path, monkeypatch):
    monkeypatch.setenv("TRUSTPASS_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("CH_API_KEY", "")
    monkeypatch.setenv("STRIPE_SECRET_KEY", "")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.setenv("TRUSTPASS_BASE_URL", "")
    monkeypatch.setattr(store, "visitor", lambda: VISITOR)
    return tmp_path


def _business(name):
    b = next(x for x in FX["business_buyers"] if x["order"]["name"] == name)
    company = sources.lookup_company(name, TODAY)
    events = store.events_for(store.business_party_id(name, company))
    return trust_engine.evaluate_business(company, b["order"], events, TODAY)


def _consumer_inputs(name, hold=None):
    c = next(x for x in FX["consumers"] if x["name"] == name)
    if hold is None:
        hold = c["hold_placed"]
    return {"phone_verified": c["phone_verified"],
            "hold": {"placed": True, "amount": 10.0, "mode": "simulated hold"} if hold else None,
            "order_value": c["order_value"],
            "events": store.events_for(store.consumer_party_id(c["name"], c["phone"]))}


# --- fixtures land on their stated outcomes -------------------------------------
@pytest.mark.parametrize("name,outcome", [
    ("Amira's Kitchen Ltd", "Offer standard 30-day terms"),
    ("QuickBite Events Ltd", "Accept with 50% deposit or card pre-authorisation"),
    ("Brightline Trading Ltd", "Prepayment only"),
])
def test_business_fixture_outcomes(name, outcome):
    p = _business(name)
    assert p["outcome"] == outcome, (p["score"], p["signals"])


@pytest.mark.parametrize("name,outcome", [
    ("Sam", "Accept: start preparing before arrival"),
    ("Priya", "Accept: prepare on arrival or take the hold"),
    ("Jordan", "Ask to prepay"),
])
def test_consumer_fixture_outcomes(name, outcome):
    p = trust_engine.evaluate_consumer(_consumer_inputs(name), TODAY)
    assert p["outcome"] == outcome, (p["score"], p["signals"])


def test_priya_hold_lifts_her_to_start_preparing():
    before = trust_engine.evaluate_consumer(_consumer_inputs("Priya"), TODAY)
    after = trust_engine.evaluate_consumer(_consumer_inputs("Priya", hold=True), TODAY)
    assert (before["score"], after["score"]) == (40, 75)
    assert after["outcome"] == "Accept: start preparing before arrival"


def test_supplier_scores_unchanged_on_engine():
    import scoring
    got = {}
    for s in FX["suppliers"]:
        c = sources.lookup_company(s["quote"]["name"], TODAY)
        got[s["quote"]["name"]] = scoring.score_supplier(c, s["quote"], "unclear", {"low": 1400, "high": 3500}, TODAY)["total"]
    assert list(got.values()) == [95, 60, 30]


# --- no-show decay ------------------------------------------------------------------
def _ev(kind, days_ago, value=20):
    return {"kind": kind, "value": value, "date": (TODAY - timedelta(days=days_ago)).isoformat()}


def test_no_show_decay_ignores_events_older_than_90_days():
    old = trust_engine.score_pickup_record([_ev("completed", 10), _ev("no_show", 100)], TODAY)
    recent = trust_engine.score_pickup_record([_ev("completed", 10), _ev("no_show", 30)], TODAY)
    assert old["points"] == 20 and "older no-show" in old["reason"]
    assert recent["points"] == 5
    edge = trust_engine.score_pickup_record([_ev("no_show", 90)], TODAY)
    assert edge["points"] == 0  # exactly 90 days still counts


def test_pickup_record_caps_and_floors():
    assert trust_engine.score_pickup_record([], TODAY)["points"] == 15
    assert trust_engine.score_pickup_record([_ev("completed", 5)] * 9, TODAY)["points"] == 35
    assert trust_engine.score_pickup_record([_ev("no_show", 5)] * 3, TODAY)["points"] == 0


# --- consumer score never reads credit data ----------------------------------------
class RecordingDict(dict):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.read = set()

    def get(self, key, default=None):
        self.read.add(key)
        return super().get(key, default)

    def __getitem__(self, key):
        self.read.add(key)
        return super().__getitem__(key)


def test_consumer_score_never_reads_credit_fields():
    base = _consumer_inputs("Sam")
    poisoned = RecordingDict({**base, "credit_score": 300, "credit_file": {"ccjs": 3},
                              "income": 0, "bank_balance": -500, "experian_score": 1})
    p = trust_engine.evaluate_consumer(poisoned, TODAY)
    assert poisoned.read <= set(trust_engine.CONSUMER_FIELDS)
    assert not any(k in poisoned.read for k in ("credit_score", "credit_file", "income",
                                                "bank_balance", "experian_score"))
    assert p["score"] == trust_engine.evaluate_consumer(base, TODAY)["score"]


# --- closing the loop: outcomes update the score ------------------------------------
def _priya_pass():
    inputs = _consumer_inputs("Priya")
    inputs.pop("events")
    c = next(x for x in FX["consumers"] if x["name"] == "Priya")
    return store.create_pass("consumer", store.consumer_party_id("Priya", c["phone"]), "Priya",
                             inputs, consent=True)


def test_outcomes_update_score():
    pid = _priya_pass()
    start = store.pass_profile(store.get_pass(pid))["score"]
    store.record_outcome(pid, "no_show")
    after_noshow = store.pass_profile(store.get_pass(pid))["score"]
    assert after_noshow < start
    store.record_outcome(pid, "completed")
    after_pickup = store.pass_profile(store.get_pass(pid))["score"]
    assert after_pickup > after_noshow


def test_consent_required_for_consumer_pass():
    with pytest.raises(PermissionError):
        store.create_pass("consumer", "consumer:x", "X", {"phone_verified": True}, consent=False)


def test_pass_expiry_and_id_format():
    pid = _priya_pass()
    p = store.get_pass(pid)
    assert pid.startswith("TP-") and len(pid) == 7
    from datetime import datetime
    hours = (datetime.fromisoformat(p["expires_at"]) - datetime.fromisoformat(p["created_at"])).total_seconds() / 3600
    assert hours == 24 and not store.is_expired(p)


def test_dispute_marks_under_review():
    pid = _priya_pass()
    store.add_dispute(pid, "wrong no-show")
    assert store.get_pass(pid)["dispute"]["status"] == "under review"


def test_viewer_no_show_button_lowers_score_live():
    from streamlit.testing.v1 import AppTest

    pid = _priya_pass()
    page = str(Path(__file__).with_name("pages") / "4_Trust_Pass.py")
    at = AppTest.from_file(page, default_timeout=30)
    at.query_params["pass"] = pid
    at.run()
    assert not at.exception
    before = store.pass_profile(store.get_pass(pid))["score"]
    assert any(f">{before}<" in m.value for m in at.markdown)
    next(b for b in at.button if "No-show" in b.label).click().run()
    assert not at.exception
    after = store.pass_profile(store.get_pass(pid))["score"]
    assert after < before
    assert any(f">{after}<" in m.value for m in at.markdown)


# --- public deployment: no keys, many visitors ---------------------------------------
def _app(page, **query):
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(Path(__file__).parent / page), default_timeout=30)
    for k, v in query.items():
        at.query_params[k] = v
    at.run()
    assert not at.exception
    return at


def _click(at, label):
    next(b for b in at.button if label in b.label).click().run()
    assert not at.exception


def test_every_page_runs_without_keys_and_is_labelled_sample_data():
    for page in ["app.py", *sorted(str(p.relative_to(Path(__file__).parent))
                                   for p in Path(__file__).with_name("pages").glob("*.py"))]:
        assert any("Sample data" in i.value for i in _app(page).info), page


def test_supplier_demo_is_scored_but_unknown_company_is_not():
    at = _app("pages/1_Check_a_supplier.py")
    _click(at, "Load demo")
    _click(at, "Check suppliers")
    assert sum("tp-score" in m.value and "demo data" in m.value for m in at.markdown) == 3
    for i, name in enumerate(["Some Real Trader Ltd", "", ""]):
        at.text_input(key=f"s_name_{i}").set_value(name)
    _click(at, "Check suppliers")
    assert "was not scored" in at.warning[0].value
    assert not any('class="tp-score"' in m.value for m in at.markdown)


def test_business_unknown_company_is_not_scored():
    at = _app("pages/2_Check_a_business_buyer.py")
    at.text_input(key="b_name").set_value("Some Real Trader Ltd")
    _click(at, "Check business")
    assert "was not scored" in at.warning[0].value
    assert not any('class="tp-score"' in m.value for m in at.markdown)


def test_visitors_are_isolated_but_pass_link_works(monkeypatch):
    monkeypatch.setattr(store, "visitor", REAL_VISITOR)
    at = _app("pages/3_Consumer_pre_order.py")
    _click(at, "Load demo")
    at.checkbox(key="c_consent").check().run()
    _click(at, "Create Trust Pass")
    pid, owner = at.session_state["c_pass"], at.session_state["tp_visitor"]

    assert "No Trust Pass found" in _app("pages/4_Trust_Pass.py", **{"pass": pid}).error[0].value
    assert "No Trust Pass found" in _app("pages/4_Trust_Pass.py", **{"pass": pid, "v": "../x"}).error[0].value
    vendor = _app("pages/4_Trust_Pass.py", **{"pass": pid, "v": owner})
    assert any(pid in m.value for m in vendor.markdown)
    _click(vendor, "No-show")
    assert "Recorded: no-show" in vendor.success[0].value
    # A link token is honoured by the viewer only, so nobody can be steered into another store.
    assert _app("pages/3_Consumer_pre_order.py", v=owner).session_state["tp_link"] is None


def test_old_visitor_files_are_deleted(tmp_path):
    import os
    old = tmp_path / "history-old.json"
    old.write_text("{}")
    os.utime(old, (0, 0))
    _priya_pass()
    assert [f.name for f in tmp_path.iterdir()] == [f"history-{VISITOR}.json"]


def test_pass_url_uses_base_url(monkeypatch):
    monkeypatch.setenv("TRUSTPASS_BASE_URL", "https://example.test/")
    assert ui.pass_url("TP-ABCD") == f"https://example.test/Trust_Pass?pass=TP-ABCD&v={VISITOR}"


@pytest.mark.parametrize("key,mode,calls", [
    ("sk_test_x", "Stripe test-mode hold", 1), ("rk_test_x", "Stripe test-mode hold", 1),
    ("sk_live_x", "simulated hold", 0), ("rk_live_x", "simulated hold", 0), ("junk", "simulated hold", 0),
])
def test_only_stripe_test_keys_are_used(monkeypatch, key, mode, calls):
    import stripe
    from types import SimpleNamespace

    made = []
    monkeypatch.setattr(stripe.PaymentIntent, "create", lambda **kw: made.append(kw) or
                        SimpleNamespace(status="requires_capture", id="pi_x"))
    monkeypatch.setenv("STRIPE_SECRET_KEY", key)
    assert holds.place_hold(10)["mode"] == mode
    assert len(made) == calls


def test_claude_calls_stop_at_daily_limit(monkeypatch):
    monkeypatch.setattr(llm, "DAILY_CALL_LIMIT", 2)
    monkeypatch.setattr(llm, "_usage", {"day": None, "calls": 0})
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    made = []

    class FakeClient:
        def __init__(self, **kw):
            self.messages = self

        def create(self, **kw):
            made.append(kw["messages"][0]["content"])
            raise RuntimeError("offline")

    monkeypatch.setattr(llm.anthropic, "Anthropic", FakeClient)
    for _ in range(5):
        assert llm.extract_quote("quote") == {}
        llm.price_range("x" * 99999)
    assert len(made) == 2 and max(map(len, made)) <= llm.MAX_PROMPT_CHARS
    assert not llm.llm_available()
