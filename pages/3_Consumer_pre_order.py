"""Role 3: a person pre-ordering proves they'll pay and pick up. No credit checks."""
from __future__ import annotations

import io
import secrets
from datetime import date

import streamlit as st

import ui

ui.setup("Consumer pre-order · TrustPass")

import holds  # noqa: E402
import sources  # noqa: E402
import store  # noqa: E402
import trust_engine  # noqa: E402

FX = sources.load_fixtures()["consumers"]
DEMO_NAMES = [c["name"] for c in FX]

for k, v in {"c_name": "", "c_phone": "", "c_order": "", "c_value": 0.0,
             "c_verified_phone": None, "c_hold": None, "c_otp": None}.items():
    st.session_state.setdefault(k, v)


def _reset_pass():
    st.session_state.pop("c_pass", None)
    st.session_state["c_consent"] = False


def load_demo():
    c = FX[DEMO_NAMES.index(st.session_state["c_demo"])]
    st.session_state.update(c_name=c["name"], c_phone=c["phone"], c_order=c["order"],
                            c_value=float(c["order_value"]), c_otp=None, c_otp_msg="")
    st.session_state["c_verified_phone"] = c["phone"] if c["phone_verified"] else None
    st.session_state["c_hold"] = (holds.place_hold(trust_engine.hold_amount(c["order_value"]))
                                  if c["hold_placed"] else None)
    _reset_pass()


def send_code():
    st.session_state["c_otp"] = f"{secrets.randbelow(10**6):06d}"
    st.session_state["c_otp_msg"] = ""


def verify_code():
    if st.session_state.get("c_otp") and st.session_state.get("c_otp_input", "").strip() == st.session_state["c_otp"]:
        st.session_state["c_verified_phone"] = st.session_state["c_phone"]
        st.session_state["c_otp"] = None
        st.session_state["c_otp_msg"] = ""
    else:
        st.session_state["c_otp_msg"] = "That code doesn't match. Try again."


def place_hold():
    st.session_state["c_hold"] = holds.place_hold(trust_engine.hold_amount(st.session_state["c_value"]))


def inputs() -> dict:
    return {"phone_verified": bool(st.session_state["c_phone"])
            and st.session_state["c_verified_phone"] == st.session_state["c_phone"],
            "hold": st.session_state["c_hold"],
            "order_value": float(st.session_state["c_value"] or 0),
            "order_desc": st.session_state["c_order"]}


def create_pass():
    party = store.consumer_party_id(st.session_state["c_name"], st.session_state["c_phone"])
    st.session_state["c_pass"] = store.create_pass(
        "consumer", party, st.session_state["c_name"] or "Customer", inputs(),
        consent=st.session_state.get("c_consent", False))


with st.sidebar:
    st.header("Demo")
    st.selectbox("Fictional customer", DEMO_NAMES, key="c_demo")
    st.button("Load demo", on_click=load_demo, width="stretch")

st.title("Consumer pre-order")
st.markdown("**Ordering ahead? Prove you'll pay and pick up, with no credit check.**")
st.caption("This is a demo: use made-up details, not your real name or number.")

left, right = st.columns([3, 2])
with left:
    a, b = st.columns(2)
    a.text_input("Your first name", key="c_name")
    b.text_input("Mobile number", key="c_phone", placeholder="07700 900000")
    a.text_input("Your order", key="c_order", placeholder="e.g. 2x jerk chicken boxes")
    b.number_input("Order value (£)", key="c_value", min_value=0.0, step=1.0)

    data = inputs()
    st.markdown("##### 1. Verify your phone")
    if data["phone_verified"]:
        st.success(f"✅ {st.session_state['c_phone']} verified")
    else:
        st.button("Send code", on_click=send_code, disabled=not st.session_state["c_phone"])
        if st.session_state["c_otp"]:
            st.info(f"📱 Simulated SMS to {st.session_state['c_phone']}: your TrustPass code is "
                    f"**{st.session_state['c_otp']}**")
            st.text_input("Enter the 6-digit code", key="c_otp_input", max_chars=6)
            st.button("Verify", on_click=verify_code)
        if st.session_state.get("c_otp_msg"):
            st.error(st.session_state["c_otp_msg"])

    st.markdown("##### 2. Place a refundable card hold")
    hold = st.session_state["c_hold"]
    if hold and hold.get("placed"):
        st.success(f"✅ £{hold['amount']:,.2f} hold placed ({hold['mode']}, ref {hold['ref']}). "
                   "Released when you collect.")
        if hold.get("note"):
            st.caption(hold["note"])
    else:
        amt = trust_engine.hold_amount(st.session_state["c_value"])
        st.button(f"Place £{amt:,.2f} hold", on_click=place_hold)
        st.caption("The higher of £10 or 20% of the order. Nothing is charged unless you don't turn up.")

party = store.consumer_party_id(st.session_state["c_name"], st.session_state["c_phone"])
profile = trust_engine.evaluate_consumer({**data, "events": store.events_for(party)}, date.today())
with right:
    ui.score_card(st.session_state["c_name"] or "Your score", profile,
                  st.session_state["c_order"], ui.badge("demo data")
                  if st.session_state["c_name"] in DEMO_NAMES else "")
    ui.outcome_box("What the vendor will see", profile["outcome"], profile["colour"])
    ui.signal_table(profile, expanded=False)

st.markdown("##### 3. Create your Trust Pass")
st.checkbox("Share my pickup record and hold status with this vendor.", key="c_consent")
st.button("Create Trust Pass", type="primary", on_click=create_pass,
          disabled=not st.session_state.get("c_consent"))
st.caption("Nothing is shared unless you tick the box. No credit file, income or bank data is used.")

if pid := st.session_state.get("c_pass"):
    import qrcode

    url = ui.pass_url(pid)
    buf = io.BytesIO()
    qrcode.make(url, box_size=8, border=2).save(buf, format="PNG")
    st.divider()
    q1, q2 = st.columns([2, 1])
    with q1:
        st.markdown("**Send the link or QR code to the restaurant.**")
        st.markdown(f'<div class="tp-passid">{pid}</div>', unsafe_allow_html=True)
        st.code(url, language=None)
        st.caption("Valid for 24 hours.")
        st.markdown(f"🔎 [Open pass {pid}]({ui.pass_path(pid)})")
    with q2:
        st.image(buf.getvalue(), caption=pid, width=220)

ui.footer()
