"""Trust Pass viewer: the vendor's view of a pass, and where outcomes close the loop."""
from __future__ import annotations

from datetime import datetime

import streamlit as st

import ui

ui.setup("Trust Pass · TrustPass", link=st.query_params.get("v"))

import sources  # noqa: E402
import store  # noqa: E402
import trust_engine  # noqa: E402

st.title("Trust Pass")

pid = (st.query_params.get("pass") or "").strip().upper()
entered = st.text_input("Pass ID", value=pid, placeholder="TP-XXXX").strip().upper()
if entered and entered != pid:
    st.query_params.from_dict({"pass": entered})  # a typed ID is looked up in this session, not the link's
    st.rerun()

if not pid:
    st.info("Open the pass link or QR code the customer sent, or enter an ID created in this browser session.")
    ui.footer()
    st.stop()

p = store.get_pass(pid)
if not p:
    st.error(f"No Trust Pass found with ID {pid}. An ID works in the browser session that created "
             "it. From anywhere else, open the full link or QR code.")
    ui.footer()
    st.stop()


def outcome(kind: str):
    store.record_outcome(p["id"], kind)
    st.session_state["tp_flash"] = ("Recorded: picked up and paid. Their score has been updated."
                                    if kind == "completed" else
                                    "Recorded: no-show. Their score has been updated.")


def dispute():
    store.add_dispute(p["id"], st.session_state.get("tp_dispute_note", ""))


profile = store.pass_profile(p)
expired = store.is_expired(p)
role_title = trust_engine.ROLES[p["role"]]["title"]
expires = datetime.fromisoformat(p["expires_at"])

if flash := st.session_state.pop("tp_flash", None):
    st.success(flash)
if expired:
    st.warning(f"This pass expired on {expires:%d %b %Y %H:%M}. Ask for a new one.")

left, right = st.columns([1, 2])
with left:
    if p["role"] == "business":
        badges = ui.source_badge(p["inputs"]["company"])
    else:
        demo_names = {c["name"] for c in sources.load_fixtures()["consumers"]}
        badges = ui.badge("demo data") if p["name"] in demo_names else ""
    ui.score_card(p["name"], profile, f"{role_title} · {p['id']}", badges)
    heading = "Recommended terms" if p["role"] == "business" else "Recommended action"
    ui.outcome_box(heading, profile["outcome"], profile["colour"])
    st.caption(f"Issued {datetime.fromisoformat(p['created_at']):%d %b %Y %H:%M} · "
               f"{'expired' if expired else 'expires'} {expires:%d %b %Y %H:%M}")
    if p["role"] == "consumer" and p["inputs"].get("order_desc"):
        st.caption(f"Order: {p['inputs']['order_desc']} (£{p['inputs']['order_value']:,.2f})")
with right:
    ui.signal_table(profile)
    st.markdown("**What this pass does NOT include:** no credit file, no credit check, no bank "
                "account or card details, no income data. "
                + ("It shows a verified phone, a refundable hold and TrustPass pickup history only, "
                   "shared with the customer's consent." if p["role"] == "consumer" else
                   "It shows public Companies House data and TrustPass order history only."))

st.subheader("After the order: record what happened")
st.caption("Your answer is added to this customer's TrustPass history, so reliability "
           "earned here carries to their next order.")
b1, b2, _ = st.columns([1, 1, 2])
b1.button("✅ Picked up and paid", on_click=outcome, args=("completed",), disabled=expired, width="stretch")
b2.button("❌ No-show", on_click=outcome, args=("no_show",), disabled=expired, width="stretch")
if p["outcomes"]:
    st.caption("Recorded on this pass: " + ", ".join(
        ("picked up and paid" if o["kind"] == "completed" else "no-show") for o in p["outcomes"]))

with st.expander("Dispute this pass"):
    if p.get("dispute"):
        st.info(f"Dispute logged {datetime.fromisoformat(p['dispute']['at']):%d %b %H:%M}: "
                "**under review**.")
    else:
        st.text_area("What's wrong?", key="tp_dispute_note",
                     placeholder="e.g. The no-show recorded on my record was wrong.")
        st.button("Submit dispute", on_click=dispute)

ui.footer()
