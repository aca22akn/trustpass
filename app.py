"""SupplierCheck: Streamlit UI."""
from __future__ import annotations

import html
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import streamlit as st
from dotenv import load_dotenv

load_dotenv()

import llm  # noqa: E402
import scoring  # noqa: E402
import sources  # noqa: E402

N = 3
FIELDS = ("name", "price", "terms", "email", "payee")

st.set_page_config(page_title="SupplierCheck", page_icon="🛡️", layout="wide")

st.markdown("""
<style>
.sc-card {border-radius: 12px; padding: 16px 18px; border: 1px solid rgba(128,128,128,.25);}
.sc-score {font-size: 56px; font-weight: 800; line-height: 1;}
.sc-band {display:inline-block; padding: 3px 10px; border-radius: 999px; color: #fff;
          font-weight: 700; font-size: 14px; margin-top: 6px;}
.sc-badge {display:inline-block; padding: 1px 8px; border-radius: 6px; font-size: 12px;
           background: rgba(128,128,128,.18); margin-left: 6px;}
.sc-rec {border-radius: 12px; padding: 16px 20px; font-size: 18px;}
</style>""", unsafe_allow_html=True)


# --- state helpers ----------------------------------------------------------
def _init_state():
    st.session_state.setdefault("item", "Commercial fridge")
    st.session_state.setdefault("business", "")
    for i in range(N):
        for f in FIELDS:
            st.session_state.setdefault(f"{f}_{i}", 0.0 if f == "price" else "")
        st.session_state.setdefault(f"paste_{i}", "")


def load_demo():
    fx = sources.load_fixtures()
    st.session_state["item"] = fx["item"]
    st.session_state["business"] = fx["business_name"]
    for i, s in enumerate(fx["suppliers"][:N]):
        q = s["quote"]
        st.session_state[f"name_{i}"] = q["name"]
        st.session_state[f"price_{i}"] = float(q["price"])
        st.session_state[f"terms_{i}"] = q["payment_terms"]
        st.session_state[f"email_{i}"] = q["email"]
        st.session_state[f"payee_{i}"] = q["payee_name"]
    st.session_state.pop("results", None)


def extract_into(i: int):
    data = llm.extract_quote(st.session_state.get(f"paste_{i}", ""))
    mapping = {"name": "name", "price": "price", "payment_terms": "terms",
               "email": "email", "payee_name": "payee"}
    for src, dst in mapping.items():
        if src in data:
            st.session_state[f"{dst}_{i}"] = float(data[src]) if dst == "price" else data[src]
    st.session_state[f"extract_msg_{i}"] = (
        f"Filled {len(data)} field(s) from the quote." if data
        else "Couldn't extract automatically. Please fill the fields manually.")


# --- pipeline ---------------------------------------------------------------
def run_checks(item: str, quotes: list[dict]) -> dict:
    today = date.today()
    with ThreadPoolExecutor(max_workers=6) as pool:
        companies = list(pool.map(lambda q: sources.lookup_company(q["name"], today), quotes))
        fits = list(pool.map(lambda c: llm.sic_fit(item, c.get("sic_codes") or []), companies))
    prange = llm.price_range(item)
    results = []
    for q, c, fit in zip(quotes, companies, fits):
        results.append({"name": q["name"], "company": c, "quote": q,
                        "result": scoring.score_supplier(c, q, fit, prange, today)})
    return {"results": results, "price_range": prange, "explain": llm.explain(results)}


# --- UI ---------------------------------------------------------------------
_init_state()

with st.sidebar:
    st.header("Your purchase")
    st.text_input("Business name", key="business")
    st.text_input("Item being bought", key="item")
    st.button("Load demo quotes", on_click=load_demo, width="stretch", type="secondary")
    st.caption("Fills three fictional suppliers quoting for a commercial fridge.")
    st.divider()
    st.caption(f"Companies House: {'live' if os.getenv('CH_API_KEY', '').strip() else 'demo data only'}")
    st.caption(f"AI explanations: {'on' if llm.llm_available() else 'off (templated)'}")

st.title("🛡️ SupplierCheck")
st.markdown("**Check a supplier before you pay them.**")
if st.session_state["business"]:
    st.caption(f"Checking quotes for **{st.session_state['business']}**: {st.session_state['item']}")

cols = st.columns(N)
for i, col in enumerate(cols):
    with col:
        st.subheader(f"Supplier {i + 1}")
        st.text_input("Company name", key=f"name_{i}", placeholder="e.g. Acme Catering Ltd")
        st.number_input("Quoted price (£)", key=f"price_{i}", min_value=0.0, step=10.0)
        st.text_input("Payment terms", key=f"terms_{i}", placeholder="e.g. card, or 30% deposit")
        st.text_input("Contact email", key=f"email_{i}")
        st.text_input("Payee name on bank details", key=f"payee_{i}")
        with st.expander("Paste quote (optional)"):
            st.text_area("Quote text", key=f"paste_{i}", height=120, label_visibility="collapsed",
                         placeholder="Paste the quote email or invoice text here")
            st.button("Extract fields", key=f"extract_{i}", on_click=extract_into, args=(i,))
            if msg := st.session_state.get(f"extract_msg_{i}"):
                st.caption(msg)

quotes = [{"name": st.session_state[f"name_{i}"].strip(),
           "price": st.session_state[f"price_{i}"] or None,
           "payment_terms": st.session_state[f"terms_{i}"],
           "email": st.session_state[f"email_{i}"].strip(),
           "payee_name": st.session_state[f"payee_{i}"].strip()}
          for i in range(N)]
quotes = [q for q in quotes if q["name"]]

if st.button("Check suppliers", type="primary", width="stretch"):
    if not quotes:
        st.warning("Enter at least one supplier name, or click **Load demo quotes** in the sidebar.")
    else:
        with st.spinner("Checking Companies House and scoring..."):
            st.session_state["results"] = run_checks(st.session_state["item"], quotes)

out = st.session_state.get("results")
if out:
    st.divider()
    pr = out["price_range"]
    if pr:
        st.caption(f"Typical UK price for '{st.session_state['item']}': "
                   f"£{pr['low']:,.0f}-£{pr['high']:,.0f} ({pr['source']})")
    rcols = st.columns(len(out["results"]))
    for col, r in zip(rcols, out["results"]):
        res, comp = r["result"], r["company"]
        ex = out["explain"]["suppliers"].get(r["name"], {})
        badge = '<span class="sc-badge">demo data</span>' if comp.get("source") == "demo" else \
                '<span class="sc-badge">live Companies House</span>'
        reg = comp.get("company_name") or "Not found on Companies House"
        num = f" · {comp['company_number']}" if comp.get("company_number") else ""
        with col:
            st.markdown(f"""
<div class="sc-card" style="border-top: 6px solid {res['colour']};">
  <div><b>{html.escape(r['name'])}</b>{badge}</div>
  <div style="opacity:.7;font-size:13px;">{html.escape(reg)}{html.escape(num)}</div>
  <div class="sc-score" style="color:{res['colour']}; margin-top:10px;">{res['total']}<span style="font-size:20px;opacity:.6;">/100</span></div>
  <div class="sc-band" style="background:{res['colour']};">{res['label']}</div>
</div>""", unsafe_allow_html=True)
            if comp.get("error"):
                st.caption(f"Note: {comp['error']}")
            with st.expander("Signal breakdown", expanded=True):
                st.dataframe(
                    [{"Signal": s["signal"], "Points": f"{s['points']}/{s['max']}",
                      "Reason": s["reason"]} for s in res["signals"]],
                    hide_index=True, width="stretch")
            if ex.get("summary"):
                st.write(ex["summary"])
            if ex.get("action"):
                st.info(f"**Protect yourself:** {ex['action']}")

    best = max(out["results"], key=lambda x: x["result"]["total"])["result"]
    st.markdown(f"""
<div class="sc-rec" style="border-left: 6px solid {best['colour']}; background: rgba(128,128,128,.08); margin-top: 18px;">
<b>Recommendation</b><br>{html.escape(out['explain']['recommendation'])}
</div>""", unsafe_allow_html=True)

st.divider()
st.caption("Uses public Companies House data only. Advisory: never blocks a payment. "
           "Does not store bank details. Scores are rule-based and every point is explained.")
