"""Role 2: vendor checks a business placing a pre-order or asking for pay-later."""
from __future__ import annotations

from datetime import date

import streamlit as st

import ui

ui.setup("Check a business buyer · TrustPass")

import sources  # noqa: E402
import store  # noqa: E402
import trust_engine  # noqa: E402

FX = sources.load_fixtures()["business_buyers"]
DEMO_NAMES = [b["order"]["name"] for b in FX]

st.session_state.setdefault("b_name", "")
st.session_state.setdefault("b_value", 0.0)
st.session_state.setdefault("b_deposit", 0)
st.session_state.setdefault("b_preauth", False)


def check():
    name = st.session_state["b_name"].strip()
    st.session_state["b_unchecked"] = None
    if not name:
        st.session_state["b_result"] = None
        return
    today = date.today()
    company = sources.lookup_company(name, today)
    if company.get("error"):  # a lookup that never happened says nothing about the company
        st.session_state["b_result"] = None
        st.session_state["b_unchecked"] = f"{name} was not scored. {company['error']}"
        return
    order = {"order_value": float(st.session_state["b_value"] or 0),
             "deposit_pct": int(st.session_state["b_deposit"]),
             "card_preauth": bool(st.session_state["b_preauth"])}
    party = store.business_party_id(name, company)
    profile = trust_engine.evaluate_business(company, order, store.events_for(party), today)
    st.session_state["b_result"] = {"name": name, "company": company, "order": order,
                                    "party_id": party, "profile": profile}
    st.session_state.pop("b_pass", None)


def load_demo():
    b = FX[DEMO_NAMES.index(st.session_state["b_demo"])]["order"]
    st.session_state["b_name"] = b["name"]
    st.session_state["b_value"] = float(b["order_value"])
    st.session_state["b_deposit"] = int(b["deposit_pct"])
    st.session_state["b_preauth"] = bool(b["card_preauth"])
    check()


def make_pass():
    r = st.session_state["b_result"]
    st.session_state["b_pass"] = store.create_pass(
        "business", r["party_id"], r["name"], {"company": r["company"], "order": r["order"]},
        consent=st.session_state.get("b_consent", False))


with st.sidebar:
    st.header("Demo")
    st.selectbox("Fictional business buyer", DEMO_NAMES, key="b_demo")
    st.button("Load demo", on_click=load_demo, width="stretch")

st.title("Check a business buyer")
st.markdown("**A business wants to pre-order or pay later. Decide what terms to offer.**")

c1, c2 = st.columns(2)
with c1:
    st.text_input("Business name (as registered)", key="b_name", placeholder="e.g. Acme Events Ltd")
    st.number_input("Order value (£)", key="b_value", min_value=0.0, step=100.0)
with c2:
    st.slider("Deposit offered (%)", 0, 100, key="b_deposit", step=5)
    st.checkbox("Card pre-authorisation offered", key="b_preauth")
st.button("Check business", type="primary", on_click=check, width="stretch")

if msg := st.session_state.get("b_unchecked"):
    st.warning(msg)

r = st.session_state.get("b_result")
if r:
    prof, comp = r["profile"], r["company"]
    st.divider()
    left, right = st.columns([1, 2])
    with left:
        reg = comp.get("company_name") or "Not found on Companies House"
        num = f" · {comp['company_number']}" if comp.get("company_number") else ""
        ui.score_card(r["name"], prof, reg + num, ui.source_badge(comp))
        ui.outcome_box("Recommended terms", prof["outcome"], prof["colour"])
    with right:
        ui.signal_table(prof)

    st.subheader("Trust Pass")
    st.checkbox("The business agrees to share its Companies House record and TrustPass "
                "history with this vendor.", key="b_consent")
    st.button("Generate Trust Pass", on_click=make_pass,
              disabled=not st.session_state.get("b_consent"))
    if pid := st.session_state.get("b_pass"):
        st.markdown(f'<div class="tp-passid">{pid}</div>', unsafe_allow_html=True)
        st.caption("Valid for 7 days. Share the link with the supplier.")
        st.code(ui.pass_url(pid), language=None)
        st.markdown(f"🔎 [Open pass {pid}]({ui.pass_path(pid)})")

ui.footer()
