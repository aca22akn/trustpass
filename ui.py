"""Shared Streamlit UI pieces for every TrustPass page."""
from __future__ import annotations

import html
import os
from urllib.parse import urlsplit

import streamlit as st
from dotenv import load_dotenv

import store

load_dotenv()

FOOTER = ("Public Companies House data for businesses. No credit checks on individuals. "
          "Advisory only: never blocks a payment. Every point is explained.")

CSS = """
<style>
.tp-card {border-radius: 12px; padding: 16px 18px; border: 1px solid rgba(128,128,128,.25);}
.tp-score {font-size: 56px; font-weight: 800; line-height: 1;}
.tp-band {display:inline-block; padding: 3px 10px; border-radius: 999px; color: #fff;
          font-weight: 700; font-size: 14px; margin-top: 6px;}
.tp-badge {display:inline-block; padding: 1px 8px; border-radius: 6px; font-size: 12px;
           background: rgba(128,128,128,.18); margin-left: 6px;}
.tp-box {border-radius: 12px; padding: 16px 20px; font-size: 18px; background: rgba(128,128,128,.08);}
.tp-passid {font-size: 64px; font-weight: 800; letter-spacing: 4px; font-family: monospace;}
</style>"""


def setup(title: str, link: str | None = None) -> None:
    """link: visitor token from a pass link. Only the pass viewer passes one."""
    st.set_page_config(page_title=title, page_icon="\U0001F6E1️", layout="wide")
    st.markdown(CSS, unsafe_allow_html=True)
    st.session_state["tp_link"] = store.link_visitor(link)
    if not os.getenv("CH_API_KEY", "").strip():
        st.info("**Sample data.** Live Companies House lookups are off. "
                "The demo companies and customers are fictional.")


def badge(text: str) -> str:
    return f'<span class="tp-badge">{html.escape(text)}</span>'


def source_badge(company: dict | None) -> str:
    return badge("live Companies House") if (company or {}).get("source") == "live" else badge("demo data")


def score_card(name: str, profile: dict, subtitle: str = "", badges: str = "") -> None:
    st.markdown(f"""
<div class="tp-card" style="border-top: 6px solid {profile['colour']};">
  <div><b>{html.escape(name)}</b>{badges}</div>
  <div style="opacity:.7;font-size:13px;">{html.escape(subtitle)}</div>
  <div class="tp-score" style="color:{profile['colour']}; margin-top:10px;">{profile['score']}<span style="font-size:20px;opacity:.6;">/100</span></div>
  <div class="tp-band" style="background:{profile['colour']};">{html.escape(profile['label'])}</div>
</div>""", unsafe_allow_html=True)


def signal_table(profile: dict, expanded: bool = True) -> None:
    with st.expander("Signal breakdown", expanded=expanded):
        st.dataframe(
            [{"Signal": s["name"], "Points": f"{s['points']}/{s['max']}", "Reason": s["reason"],
              "Source": s["source"]} for s in profile["signals"]],
            hide_index=True, width="stretch")


def outcome_box(heading: str, text: str, colour: str) -> None:
    st.markdown(f"""
<div class="tp-box" style="border-left: 6px solid {colour}; margin-top: 12px;">
<b>{html.escape(heading)}</b><br>{html.escape(text)}
</div>""", unsafe_allow_html=True)


def pass_path(pass_id: str) -> str:
    return f"Trust_Pass?pass={pass_id}&v={store.visitor()}"


def pass_url(pass_id: str) -> str:
    base = os.getenv("TRUSTPASS_BASE_URL", "").strip().rstrip("/")
    if not base:
        here = urlsplit(st.context.url or "http://localhost:8501")
        base = f"{here.scheme}://{here.netloc}"
    return f"{base}/{pass_path(pass_id)}"


def footer() -> None:
    st.divider()
    st.caption(FOOTER)
