"""TrustPass home page. Run: streamlit run app.py"""
from __future__ import annotations

import streamlit as st

import ui

ui.setup("TrustPass")

st.title("\U0001F6E1️ TrustPass")
st.markdown("### Trust checks for both sides of an order.")
st.write("Before money or goods move, check the other party or prove your own reliability. "
         "Every score is rule-based, and every point is explained.")

FLOWS = [
    ("pages/1_Check_a_supplier.py", "Check a supplier", "🏭",
     "Buying equipment? Score each supplier on Companies House data, price, payment terms and "
     "contact details before you pay."),
    ("pages/2_Check_a_business_buyer.py", "Check a business buyer", "🏢",
     "A business wants to pre-order or pay later? Get recommended terms, from 30-day credit "
     "to prepayment only."),
    ("pages/3_Consumer_pre_order.py", "Consumer pre-order", "🥡",
     "Ordering food ahead? Prove you'll pick up with a verified phone and a small refundable "
     "hold. No credit check."),
]
for col, (page, title, icon, blurb) in zip(st.columns(3), FLOWS):
    with col, st.container(border=True):
        st.markdown(f"#### {icon} {title}")
        st.write(blurb)
        st.page_link(page, label=f"Open {title.lower()}", icon="➡️")

st.write("")
with st.container(border=True):
    st.markdown("#### 🔎 Got a Trust Pass ID?")
    st.write("Vendors can open a pass to see the score and record whether the order was "
             "picked up and paid.")
    st.page_link("pages/4_Trust_Pass.py", label="Open the Trust Pass viewer", icon="➡️")

ui.footer()
