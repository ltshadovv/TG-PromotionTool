"""
Reusable Streamlit UI components + Global Loading Manager.
"""

import streamlit as st
from typing import List, Dict, Optional


# ─────────────────────────────────────────────
# Global Loading Manager
# ─────────────────────────────────────────────

def _ensure_loading_state():
    if "app_loading" not in st.session_state:
        st.session_state.app_loading = {
            "active": False,
            "title": "",
            "subtitle": "",
            "progress": None,  # 0-100 or None
        }


def start_loading(title: str = "Loading...", subtitle: str = ""):
    """Show a global centered loading state."""
    _ensure_loading_state()
    st.session_state.app_loading = {
        "active": True,
        "title": title,
        "subtitle": subtitle,
        "progress": None,
    }


def update_loading(subtitle: str = None, progress: int = None):
    _ensure_loading_state()
    if subtitle is not None:
        st.session_state.app_loading["subtitle"] = subtitle
    if progress is not None:
        st.session_state.app_loading["progress"] = progress


def stop_loading():
    _ensure_loading_state()
    st.session_state.app_loading = {
        "active": False,
        "title": "",
        "subtitle": "",
        "progress": None,
    }


def render_global_loading():
    """
    Call this near the top of the app.
    If loading is active, it shows a full blocking-style card
    and stops further page rendering.
    """
    _ensure_loading_state()
    state = st.session_state.app_loading

    if not state.get("active"):
        return False

    # Centered loading card
    st.markdown(
        f"""
        <div style="
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            min-height: 55vh;
            text-align: center;
            padding: 40px 20px;
        ">
            <div style="
                background: rgba(255,255,255,0.05);
                border: 1px solid rgba(255,255,255,0.1);
                border-radius: 16px;
                padding: 36px 48px;
                max-width: 420px;
                width: 100%;
            ">
                <div style="font-size: 2.2rem; margin-bottom: 12px;">⏳</div>
                <div style="font-size: 1.25rem; font-weight: 600; margin-bottom: 8px;">
                    {state.get('title') or 'Loading...'}
                </div>
                <div style="color: #a0a0b0; font-size: 0.95rem;">
                    {state.get('subtitle') or ''}
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if state.get("progress") is not None:
        st.progress(min(max(state["progress"], 0), 100) / 100.0)

    return True  # loading is active → caller should stop rendering the rest of the page


# ─────────────────────────────────────────────
# Regular UI helpers
# ─────────────────────────────────────────────

def page_header(title: str, subtitle: str = None):
    st.markdown(f"### {title}")
    if subtitle:
        st.caption(subtitle)
    st.divider()


def metric_row(stats: Dict[str, int]):
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Total", stats.get("total", 0))
    c2.metric("Users", stats.get("users", 0))
    c3.metric("Groups", stats.get("groups", 0))
    c4.metric("Channels", stats.get("channels", 0))
    c5.metric("Selected", stats.get("selected", 0))


def status_badge(status: str) -> str:
    colors = {
        "success": "🟢",
        "failed": "🔴",
        "skipped": "🟡",
        "pending": "⚪",
    }
    return f"{colors.get(status, '⚪')} {status.title()}"


def inject_custom_css():
    st.markdown("""
    <style>
        [data-testid="stSidebar"] {
            background-color: #0f0f13;
        }
        [data-testid="stMetric"] {
            background: rgba(255,255,255,0.04);
            padding: 12px 16px;
            border-radius: 10px;
            border: 1px solid rgba(255,255,255,0.08);
        }
        .stButton > button {
            border-radius: 8px;
        }
        .live-log {
            background: #0d0d12;
            border: 1px solid rgba(255,255,255,0.1);
            border-radius: 10px;
            padding: 12px 16px;
            font-family: monospace;
            font-size: 0.85rem;
            max-height: 320px;
            overflow-y: auto;
            white-space: pre-wrap;
        }
        /* Make selected chips look nice */
        .selected-chip {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            background: rgba(59, 130, 246, 0.15);
            border: 1px solid rgba(59, 130, 246, 0.3);
            border-radius: 999px;
            padding: 4px 10px;
            margin: 3px;
            font-size: 0.85rem;
        }
    </style>
    """, unsafe_allow_html=True)
