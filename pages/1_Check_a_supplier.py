"""Role 1: buyer checks a supplier before paying."""
from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import streamlit as st

import ui

ui.setup("Check a supplier · TrustPass")

import llm  # noqa: E402
import sources  # noqa: E402
import trust_engine  # noqa: E402

N = 3
FIELDS = ("name", "price", "terms", "email", "payee")


def _k(f: str, i: int) -> str:
    return f"s_{f}_{i}"


def _init_state():
    st.session_state.setdefault("s_item", "Commercial fridge")
    st.session_state.setdefault("s_business", "")
    for i in range(N):
        for f in FIELDS:
            st.session_state.setdefault(_k(f, i), 0.0 if f == "price" else "")
        st.session_state.setdefault(_k("paste", i), "")


def load_demo():
    fx = sources.load_fixtures()
    st.session_state["s_item"] = fx["item"]
    st.session_state["s_business"] = fx["business_name"]
    for i, s in enumerate(fx["suppliers"][:N]):
        q = s["quote"]
        st.session_state[_k("name", i)] = q["name"]
        st.session_state[_k("price", i)] = float(q["price"])
        st.session_state[_k("terms", i)] = q["payment_terms"]
        st.session_state[_k("email", i)] = q["email"]
        st.session_state[_k("payee", i)] = q["payee_name"]
    st.session_state.pop("s_results", None)


def extract_into(i: int):
    data = llm.extract_quote(st.session_state.get(_k("paste", i), ""))
    mapping = {"name": "name", "price": "price", "payment_terms": "terms",
               "email": "email", "payee_name": "payee"}
    for src, dst in mapping.items():
        if src in data:
            st.session_state[_k(dst, i)] = float(data[src]) if dst == "price" else data[src]
    st.session_state[_k("extract_msg", i)] = (
        f"Filled {len(data)} field(s) from the quote." if data
        else "Couldn't extract automatically. Please fill the fields manually.")


def run_checks(item: str, quotes: list[dict]) -> dict:
    today = date.today()
    with ThreadPoolExecutor(max_workers=6) as pool:
        companies = list(pool.map(lambda q: sources.lookup_company(q["name"], today), quotes))
        # A lookup that never happened says nothing about the company, so don't score it.
        unchecked = [(q["name"], c["error"]) for q, c in zip(quotes, companies) if c.get("error")]
        checked = [(q, c) for q, c in zip(quotes, companies) if not c.get("error")]
        fits = list(pool.map(lambda qc: llm.sic_fit(item, qc[1].get("sic_codes") or []), checked))
    prange = llm.price_range(item) if checked else None
    results = [{"name": q["name"], "company": c, "quote": q,
                "result": trust_engine.evaluate_supplier(c, q, fit, prange, today)}
               for (q, c), fit in zip(checked, fits)]
    return {"results": results, "unchecked": unchecked, "price_range": prange,
            "explain": llm.explain(results)}


_init_state()

with st.sidebar:
    st.header("Your purchase")
    st.text_input("Business name", key="s_business")
    st.text_input("Item being bought", key="s_item")
    st.button("Load demo quotes", on_click=load_demo, width="stretch")
    st.caption("Fills three fictional suppliers quoting for a commercial fridge.")
    st.divider()
    st.caption(f"Companies House: {'live' if os.getenv('CH_API_KEY', '').strip() else 'demo data only'}")
    st.caption(f"AI explanations: {'on' if llm.llm_available() else 'off (templated)'}")

st.title("Check a supplier")
st.markdown("**Check a supplier before you pay them.**")
if st.session_state["s_business"]:
    st.caption(f"Checking quotes for **{st.session_state['s_business']}**: {st.session_state['s_item']}")

for i, col in enumerate(st.columns(N)):
    with col:
        st.subheader(f"Supplier {i + 1}")
        st.text_input("Company name", key=_k("name", i), placeholder="e.g. Acme Catering Ltd")
        st.number_input("Quoted price (£)", key=_k("price", i), min_value=0.0, step=10.0)
        st.text_input("Payment terms", key=_k("terms", i), placeholder="e.g. card, or 30% deposit")
        st.text_input("Contact email", key=_k("email", i))
        st.text_input("Payee name on bank details", key=_k("payee", i))
        with st.expander("Paste quote (optional)"):
            st.text_area("Quote text", key=_k("paste", i), height=120, label_visibility="collapsed",
                         placeholder="Paste the quote email or invoice text here")
            st.button("Extract fields", key=_k("extract", i), on_click=extract_into, args=(i,))
            if msg := st.session_state.get(_k("extract_msg", i)):
                st.caption(msg)

quotes = [{"name": st.session_state[_k("name", i)].strip(),
           "price": st.session_state[_k("price", i)] or None,
           "payment_terms": st.session_state[_k("terms", i)],
           "email": st.session_state[_k("email", i)].strip(),
           "payee_name": st.session_state[_k("payee", i)].strip()}
          for i in range(N)]
quotes = [q for q in quotes if q["name"]]

if st.button("Check suppliers", type="primary", width="stretch"):
    if not quotes:
        st.warning("Enter at least one supplier name, or click **Load demo quotes** in the sidebar.")
    else:
        with st.spinner("Checking Companies House and scoring..."):
            st.session_state["s_results"] = run_checks(st.session_state["s_item"], quotes)

out = st.session_state.get("s_results")
if out:
    st.divider()
    for name, error in out["unchecked"]:
        st.warning(f"{name} was not scored. {error}")
    if not out["results"]:
        ui.footer()
        st.stop()
    pr = out["price_range"]
    if pr:
        st.caption(f"Typical UK price for '{st.session_state['s_item']}': "
                   f"£{pr['low']:,.0f}-£{pr['high']:,.0f} ({pr['source']})")
    for col, r in zip(st.columns(len(out["results"])), out["results"]):
        prof, comp = r["result"], r["company"]
        ex = out["explain"]["suppliers"].get(r["name"], {})
        reg = comp.get("company_name") or "Not found on Companies House"
        num = f" · {comp['company_number']}" if comp.get("company_number") else ""
        with col:
            ui.score_card(r["name"], prof, reg + num, ui.source_badge(comp))
            ui.signal_table(prof)
            if ex.get("summary"):
                st.write(ex["summary"])
            if ex.get("action"):
                st.info(f"**Protect yourself:** {ex['action']}")

    best = max(out["results"], key=lambda x: x["result"]["score"])["result"]
    ui.outcome_box("Recommendation", out["explain"]["recommendation"], best["colour"])

ui.footer()
