"""
LT Message Automation – Streamlit entry point
Phase 1 + Phase 2 (Campaign page)
"""

import streamlit as st
import time
from pathlib import Path
from typing import Optional

from config import APP_TITLE, APP_ICON, VERSION, API_ID, API_HASH, TEMPLATES_DIR
from database import (
    init_db, ensure_default_template, get_recipient_stats, get_all_recipients,
    search_recipients, set_selected, clear_all_selected, get_selected_count,
    get_setting, set_setting, add_log, get_logs,
    get_templates, get_template, save_template, delete_template,
    get_collections, create_collection, rename_collection, delete_collection,
    save_selection_to_collection, load_collection_to_selection,
    get_collection_chat_ids, snapshot_selection, get_selection_history,
    restore_selection_from_history, query_recipients_for_builder,
)
from telegram_client import tg
from sender import Sender, build_jobs_from_selected, SendState
from ui import (
    page_header, metric_row, inject_custom_css,
    start_loading, stop_loading, render_global_loading, update_loading
)

# ─────────────────────────────────────────────
# Page config
# ─────────────────────────────────────────────
st.set_page_config(
    page_title=APP_TITLE,
    page_icon=APP_ICON,
    layout="wide",
    initial_sidebar_state="expanded",
)

inject_custom_css()
init_db()
ensure_default_template()

# Global loading gate – if active, show loading UI and stop
if render_global_loading():
    st.stop()


# ─────────────────────────────────────────────
# Session state defaults
# ─────────────────────────────────────────────
def _init_state():
    defaults = {
        "logged_in": False,
        "phone_code_hash": None,
        "login_phone": "",
        "me": None,
        "campaign_message": "",
        "campaign_media_path": None,
        "live_log": [],
        "send_progress": None,
        "is_sending": False,
        "last_result": None,
        "sender_instance": None,
        "template_version": 0,
        "recip_show_limit": 80,
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v

_init_state()

# Load default template into editor on first run
if not st.session_state.campaign_message:
    default = get_template("Default Promo")
    if default:
        st.session_state.campaign_message = default["content"]


# ─────────────────────────────────────────────
# Sidebar
# ─────────────────────────────────────────────
with st.sidebar:
    st.title(f"{APP_ICON} {APP_TITLE}")
    st.caption(f"v{VERSION}")

    if st.session_state.logged_in and st.session_state.me:
        me = st.session_state.me
        st.success(f"Logged in as **{me.get('first_name', '')}**")
        if me.get("username"):
            st.caption(f"@{me['username']}")

    st.divider()

    page = st.radio(
        "Navigation",
        options=[
            "🏠 Dashboard",
            "👥 Recipients",
            "🤖 Automation",
            "📢 Campaign",
            "📅 Scheduler",
            "📜 Logs",
            "⚙️ Settings",
        ],
        label_visibility="collapsed",
    )

    st.divider()
    if st.session_state.logged_in:
        if st.button("Logout", use_container_width=True):
            try:
                tg.logout()
            except Exception:
                pass
            st.session_state.logged_in = False
            st.session_state.me = None
            st.rerun()


# ─────────────────────────────────────────────
# Helper: ensure connected
# ─────────────────────────────────────────────

def relative_time(iso_str: str) -> str:
    """Return a short human-readable relative time."""
    if not iso_str:
        return ""
    try:
        from datetime import datetime, timezone
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        diff = now - dt
        seconds = int(diff.total_seconds())
        if seconds < 60:
            return "just now"
        if seconds < 3600:
            return f"{seconds // 60} min ago"
        if seconds < 86400:
            hours = seconds // 3600
            return f"{hours} hour{'s' if hours != 1 else ''} ago"
        if seconds < 86400 * 2:
            return "Yesterday"
        if seconds < 86400 * 7:
            days = seconds // 86400
            return f"{days} days ago"
        return dt.strftime("%d %b")
    except Exception:
        return ""


def ensure_connected() -> bool:
    if st.session_state.logged_in and tg.is_ready:
        return True

    if API_ID and API_HASH:
        try:
            connected = tg.connect()
            if connected:
                me = tg.get_me()
                st.session_state.logged_in = True
                st.session_state.me = me
                return True
        except Exception:
            pass
    return False


def maybe_auto_sync():
    """
    Automatically sync if:
    - User is logged in
    - Last sync was more than 30 minutes ago (or never)
    - We haven't already tried auto-sync this session
    """
    if not st.session_state.get("logged_in") or not tg.is_ready:
        return
    if st.session_state.get("_auto_sync_done"):
        return

    from datetime import datetime, timedelta
    last = get_setting("last_sync_iso")
    should_sync = False

    if not last:
        should_sync = True
    else:
        try:
            last_dt = datetime.fromisoformat(last)
            if datetime.utcnow() - last_dt > timedelta(minutes=30):
                should_sync = True
        except Exception:
            should_sync = True

    if should_sync:
        st.session_state._auto_sync_done = True
        try:
            count = tg.sync_dialogs()
            now = datetime.utcnow()
            set_setting("last_sync_iso", now.isoformat())
            set_setting("last_sync_at", now.strftime("%d %b %H:%M"))
            add_log("info", f"Auto-synced {count} chats")
        except Exception as e:
            add_log("error", "Auto-sync failed", str(e))


# ─────────────────────────────────────────────
# PAGE: Dashboard
# ─────────────────────────────────────────────
if page == "🏠 Dashboard":
    page_header("Dashboard", "Overview of your automation tool")

    if not ensure_connected():
        st.info("👉 Go to **Settings** and log in with your Telegram account first.")
    else:
        # Quiet auto-sync if needed (max once per session, only if >30 min old)
        maybe_auto_sync()
        stats = get_recipient_stats()
        metric_row(stats)

        st.subheader("Overview")
        c1, c2, c3 = st.columns(3)
        with c1:
            selected = get_selected_count()
            st.metric("Ready to send", selected)
        with c2:
            st.metric("Status", "Online" if tg.is_ready else "Offline")
        with c3:
            last = get_setting("last_sync_at", "Never")
            st.metric("Last sync", last if last != "Never" else "Never")


# ─────────────────────────────────────────────
# PAGE: Recipients
# ─────────────────────────────────────────────
elif page == "👥 Recipients":
    page_header("Recipients", "Search, filter and manage who receives messages")

    if not ensure_connected():
        st.warning("Please log in first (Settings page).")
        st.stop()

    # ── Toolbar ──
    col1, col2, col3 = st.columns([2.0, 1.0, 1.2])
    with col1:
        search_q = st.text_input(
            "Search",
            placeholder="Search name, username or ID...",
            label_visibility="collapsed",
            key="recip_search"
        )
    with col2:
        filter_type = st.selectbox(
            "Type",
            ["All", "user", "group", "channel", "bot"],
            label_visibility="collapsed",
            key="recip_type"
        )
    with col3:
        sort_by = st.selectbox(
            "Sort by",
            options=[
                "newest",
                "oldest",
                "name_asc",
                "name_desc",
                "selected_first",
                "imported",
                "type",
            ],
            format_func=lambda x: {
                "newest": "⭐ Newest Activity",
                "oldest": "Oldest Activity",
                "name_asc": "Name A–Z",
                "name_desc": "Name Z–A",
                "selected_first": "Selected first",
                "imported": "Recently Imported",
                "type": "Type",
            }[x],
            label_visibility="collapsed",
            key="recip_sort"
        )

    st.divider()

    # ── Two panels: Results + Selected ──
    left, right = st.columns([1.3, 1])

    with left:
        st.subheader("Results")

        with st.spinner("Loading..."):
            if search_q:
                results = search_recipients(search_q)
                # Apply sort in Python for search results
                if sort_by == "newest":
                    results = sorted(
                        results,
                        key=lambda r: r.get("last_message_at") or "",
                        reverse=True,
                    )
                elif sort_by == "oldest":
                    results = sorted(
                        results,
                        key=lambda r: r.get("last_message_at") or "9999",
                    )
                elif sort_by == "name_desc":
                    results = sorted(results, key=lambda r: (r.get("name") or "").lower(), reverse=True)
                elif sort_by == "name_asc":
                    results = sorted(results, key=lambda r: (r.get("name") or "").lower())
                elif sort_by == "type":
                    results = sorted(results, key=lambda r: (r.get("type") or "", (r.get("name") or "").lower()))
                elif sort_by == "selected_first":
                    results = sorted(results, key=lambda r: (0 if r.get("selected") else 1, (r.get("name") or "").lower()))
                elif sort_by == "imported":
                    results = sorted(results, key=lambda r: r.get("last_synced") or "", reverse=True)
            else:
                chat_type = None if filter_type == "All" else filter_type
                results = get_all_recipients(chat_type=chat_type, sort_by=sort_by)

        limit = st.session_state.get("recip_show_limit", 80)
        shown = results[:limit]
        st.caption(f"Showing {len(shown)} of {len(results)}")

        if not shown:
            st.info("No results. Try a different search or sync your chats.")
        else:
            for r in shown:
                c1, c2, c3 = st.columns([0.55, 0.25, 0.2])
                name = r.get("name") or "—"
                uname = f"@{r['username']}" if r.get("username") else (r.get("type") or "").title()
                activity = relative_time(r.get("last_message_at"))
                c1.write(f"**{name}**")
                c1.caption(uname)
                c2.caption(activity if activity else (r.get("type") or "").title())

                already = bool(r.get("selected"))
                btn_label = "✓" if already else "+"
                if c3.button(btn_label, key=f"add_{r['chat_id']}", help="Add or remove"):
                    set_selected([r["chat_id"]], selected=not already)
                    st.rerun()

        if len(results) > limit:
            remaining = len(results) - limit
            st.caption(f"… and {remaining} more")
            if st.button(f"Show more (+80)", key="show_more_recip"):
                st.session_state.recip_show_limit = limit + 80
                st.rerun()

    with right:
        st.subheader("Selected")
        selected = get_all_recipients(selected_only=True)
        st.caption(f"{len(selected)} chats selected")

        if not selected:
            st.info("Nothing selected yet. Use the + buttons on the left.")
        else:
            for r in selected[:60]:
                c1, c2 = st.columns([0.82, 0.18])
                name = r.get("name") or "—"
                c1.write(f"**{name}**")
                c1.caption(r.get("type", "").title())
                if c2.button("×", key=f"rm_{r['chat_id']}", help="Remove"):
                    set_selected([r["chat_id"]], selected=False)
                    st.rerun()

            if len(selected) > 60:
                st.caption(f"… and {len(selected) - 60} more")

            st.write("")
            if st.button("Clear All Selected", use_container_width=True):
                clear_all_selected()
                st.rerun()

elif page == "🤖 Automation":
    page_header("Automation", "Selection builder · Collections · Undo")

    if not ensure_connected():
        st.warning("Please log in first (Settings page).")
        st.stop()

    # ═══════════════════════════════════════════
    # 📂 COLLECTIONS
    # ═══════════════════════════════════════════
    st.subheader("📂 Collections")

    collections = get_collections()
    if collections:
        for c in collections:
            c1, c2, c3, c4 = st.columns([0.45, 0.2, 0.15, 0.2])
            c1.write(f"**{c['name']}**")
            c1.caption(f"{c.get('member_count', 0)} chats")
            if c2.button("Load", key=f"col_load_{c['id']}"):
                snapshot_selection("Before load collection")
                n = load_collection_to_selection(c["id"], replace=True)
                st.success(f"Loaded {n} chats from “{c['name']}”")
                st.rerun()
            if c3.button("Save→", key=f"col_save_{c['id']}", help="Overwrite with current selection"):
                save_selection_to_collection(c["id"])
                st.success("Saved current selection into collection")
                st.rerun()
            if c4.button("Delete", key=f"col_del_{c['id']}"):
                delete_collection(c["id"])
                st.rerun()
    else:
        st.caption("No collections yet.")

    cc1, cc2 = st.columns(2)
    with cc1:
        new_col_name = st.text_input("New collection name", placeholder="VIP Clients", label_visibility="collapsed")
        if st.button("+ Create Collection") and new_col_name.strip():
            create_collection(new_col_name.strip())
            st.rerun()
    with cc2:
        if st.button("💾 Save Current Selection as New"):
            name = new_col_name.strip() if new_col_name else None
            if not name:
                from datetime import datetime
                name = f"Selection {datetime.now().strftime('%d %b %H:%M')}"
            cid = create_collection(name)
            save_selection_to_collection(cid)
            st.success(f"Saved as “{name}”")
            st.rerun()

    st.divider()

    # ═══════════════════════════════════════════
    # ⚙ SELECTION BUILDER
    # ═══════════════════════════════════════════
    st.subheader("⚙ Selection Builder")

    # Source
    st.markdown("**Source**")
    source = st.radio(
        "Source",
        ["Entire Database", "Current Selection", "Collection"],
        horizontal=True,
        label_visibility="collapsed",
        key="auto_source",
    )

    source_collection_id = None
    if source == "Collection":
        col_options = {c["name"]: c["id"] for c in collections}
        if col_options:
            chosen = st.selectbox("Collection", list(col_options.keys()), key="auto_source_col")
            source_collection_id = col_options[chosen]
        else:
            st.warning("No collections available. Create one first.")

    # Rules – Type
    st.markdown("**Chat Type**")
    t1, t2, t3, t4 = st.columns(4)
    type_users = t1.checkbox("Users", value=True, key="auto_type_user")
    type_groups = t2.checkbox("Groups", value=True, key="auto_type_group")
    type_channels = t3.checkbox("Channels", value=True, key="auto_type_channel")
    type_bots = t4.checkbox("Bots", value=False, key="auto_type_bot")

    selected_types = []
    if type_users: selected_types.append("user")
    if type_groups: selected_types.append("group")
    if type_channels: selected_types.append("channel")
    if type_bots: selected_types.append("bot")

    # Search
    st.markdown("**Search**")
    contains = st.text_input("Contains", placeholder="e.g. india, crypto, support", key="auto_contains", label_visibility="collapsed")

    # Quantity
    st.markdown("**Quantity**")
    q1, q2 = st.columns(2)
    with q1:
        amount_mode = st.selectbox(
            "Mode",
            ["All", "First", "Last", "Random", "Maximum"],
            key="auto_amount_mode",
        )
    with q2:
        amount_n = st.number_input("N", min_value=1, value=100, step=10, key="auto_amount_n",
                                   disabled=(amount_mode == "All"))

    # Operation
    st.markdown("**Operation**")
    operation = st.selectbox(
        "Operation",
        ["Replace Selection", "Add to Selection", "Remove from Selection", "Invert Selection"],
        key="auto_operation",
        label_visibility="collapsed",
    )

    st.divider()

    # ═══════════════════════════════════════════
    # Build dry-run result set
    # ═══════════════════════════════════════════
    source_ids = None
    if source == "Current Selection":
        source_ids = [r["chat_id"] for r in get_all_recipients(selected_only=True)]
    elif source == "Collection" and source_collection_id:
        source_ids = get_collection_chat_ids(source_collection_id)

    limit_mode_map = {
        "All": "all",
        "First": "first",
        "Last": "last",
        "Random": "random",
        "Maximum": "maximum",
    }
    limit_mode = limit_mode_map.get(amount_mode, "all")
    limit_n = int(amount_n) if amount_mode != "All" else None

    matches = query_recipients_for_builder(
        types=selected_types or None,
        contains=contains or None,
        source_chat_ids=source_ids,
        limit_mode=limit_mode,
        limit_n=limit_n,
    )

    # Counts
    users_n = sum(1 for r in matches if r["type"] == "user")
    groups_n = sum(1 for r in matches if r["type"] == "group")
    channels_n = sum(1 for r in matches if r["type"] == "channel")
    bots_n = sum(1 for r in matches if r["type"] == "bot")
    total_n = len(matches)

    # ═══════════════════════════════════════════
    # 👁 PREVIEW
    # ═══════════════════════════════════════════
    st.subheader("👁 Preview")
    p1, p2, p3, p4, p5 = st.columns(5)
    p1.metric("Users", users_n)
    p2.metric("Groups", groups_n)
    p3.metric("Channels", channels_n)
    p4.metric("Bots", bots_n)
    p5.metric("Total", total_n)

    st.divider()

    # ═══════════════════════════════════════════
    # 📊 SIMULATION
    # ═══════════════════════════════════════════
    st.subheader("📊 Simulation")
    avg_delay = float(get_setting("default_delay", 5) or 5)
    est_seconds = total_n * avg_delay
    est_min = int(est_seconds // 60)
    est_sec = int(est_seconds % 60)

    if total_n == 0:
        risk = "—"
        risk_color = "⚪"
    elif total_n < 50:
        risk, risk_color = "Low", "🟢"
    elif total_n < 200:
        risk, risk_color = "Medium", "🟡"
    else:
        risk, risk_color = "Higher", "🟠"

    s1, s2, s3, s4 = st.columns(4)
    s1.metric("Would select", total_n)
    s2.metric("Est. send time", f"{est_min}m {est_sec}s" if total_n else "—")
    s3.metric("Avg delay", f"{avg_delay:.0f}s")
    s4.metric("FloodWait risk", f"{risk_color} {risk}")

    st.divider()

    # ═══════════════════════════════════════════
    # ✅ APPLY
    # ═══════════════════════════════════════════
    if st.button("✅ Apply Selection", type="primary", use_container_width=True, disabled=(total_n == 0 and operation != "Invert Selection")):
        snapshot_selection(f"Before: {operation}")

        match_ids = [r["chat_id"] for r in matches]

        if operation == "Replace Selection":
            clear_all_selected()
            if match_ids:
                set_selected(match_ids, selected=True)
        elif operation == "Add to Selection":
            if match_ids:
                set_selected(match_ids, selected=True)
        elif operation == "Remove from Selection":
            if match_ids:
                set_selected(match_ids, selected=False)
        elif operation == "Invert Selection":
            # Invert relative to current source universe
            if source == "Entire Database":
                all_ids = [r["chat_id"] for r in get_all_recipients()]
            else:
                all_ids = source_ids or []
            currently = {r["chat_id"] for r in get_all_recipients(selected_only=True)}
            to_select = [cid for cid in all_ids if cid not in currently]
            to_deselect = [cid for cid in all_ids if cid in currently]
            if to_deselect:
                set_selected(to_deselect, selected=False)
            if to_select:
                set_selected(to_select, selected=True)

        new_count = get_selected_count()
        st.success(f"Applied. Now selected: **{new_count}** chats")
        st.rerun()

    st.divider()

    # ═══════════════════════════════════════════
    # 🕒 SELECTION HISTORY (Undo)
    # ═══════════════════════════════════════════
    st.subheader("🕒 Selection History")
    history = get_selection_history(limit=8)
    if not history:
        st.caption("No history yet. Every Apply creates a restore point.")
    else:
        for h in history:
            hc1, hc2 = st.columns([0.75, 0.25])
            hc1.write(f"**{h.get('label') or h['count']} chats**")
            hc1.caption(h.get("created_at", ""))
            if hc2.button("Restore", key=f"hist_{h['id']}"):
                snapshot_selection("Before restore")
                n = restore_selection_from_history(h["id"])
                st.success(f"Restored {n} chats")
                st.rerun()


elif page == "📢 Campaign":
    page_header("Campaign", "Compose message and send to selected recipients")

    if not ensure_connected():
        st.warning("Please log in first (Settings page).")
        st.stop()

    # ── Stats bar ──
    stats = get_recipient_stats()
    selected_count = stats["selected"]
    selected_list = get_all_recipients(selected_only=True)
    users_sel = sum(1 for r in selected_list if r["type"] == "user")
    groups_sel = sum(1 for r in selected_list if r["type"] == "group")

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Selected", selected_count)
    c2.metric("Users", users_sel)
    c3.metric("Groups", groups_sel)
    c4.metric("Status", "Ready" if selected_count > 0 else "No recipients")

    st.divider()

    # ── Two column layout ──
    left, right = st.columns([1.2, 1])

    with left:
        st.subheader("📝 Message")

        templates = get_templates()
        template_names = [t["name"] for t in templates]

        tcol1, tcol2, tcol3 = st.columns([2, 1, 1])
        with tcol1:
            selected_template = st.selectbox(
                "Load template", ["—"] + template_names, label_visibility="collapsed"
            )
        with tcol2:
            if st.button("📂 Load") and selected_template != "—":
                tmpl = get_template(selected_template)
                if tmpl:
                    st.session_state.campaign_message = tmpl["content"]
                    # Restore photo if the template has one
                    if tmpl.get("has_media") and tmpl.get("media_path"):
                        st.session_state.campaign_media_path = tmpl["media_path"]
                    else:
                        st.session_state.campaign_media_path = None
                    st.session_state.template_version = st.session_state.get("template_version", 0) + 1
                    st.rerun()
        with tcol3:
            if st.button("🗑 Delete") and selected_template != "—":
                delete_template(selected_template)
                st.rerun()

        message = st.text_area(
            "Message content",
            value=st.session_state.get("campaign_message", ""),
            height=220,
            key=f"msg_editor_{st.session_state.get('template_version', 0)}",
            label_visibility="collapsed",
            placeholder="Write your message here..."
        )
        st.session_state.campaign_message = message
        st.caption(f"{len(message)} characters")

        with st.expander("💾 Save as template"):
            new_name = st.text_input("Template name", placeholder="My Campaign")
            include_photo = st.checkbox(
                "Also save current photo with this template",
                value=bool(st.session_state.get("campaign_media_path")),
                disabled=not st.session_state.get("campaign_media_path")
            )
            if st.button("Save Template") and new_name.strip():
                media = st.session_state.get("campaign_media_path") if include_photo else None
                save_template(
                    new_name.strip(),
                    message,
                    has_media=bool(media),
                    media_path=media
                )
                st.success(f'Saved as "{new_name.strip()}"' + (" (with photo)" if media else ""))
                st.rerun()

        st.subheader("🖼 Media (optional)")
        uploaded = st.file_uploader(
            "Upload photo", type=["jpg", "jpeg", "png", "webp"], label_visibility="collapsed"
        )
        if uploaded:
            media_path = TEMPLATES_DIR / f"upload_{uploaded.name}"
            media_path.write_bytes(uploaded.getvalue())
            st.session_state.campaign_media_path = str(media_path)
            st.image(uploaded, width=200)
            if st.button("Remove photo"):
                st.session_state.campaign_media_path = None
                st.rerun()
        elif st.session_state.get("campaign_media_path"):
            st.image(st.session_state.campaign_media_path, width=200)
            if st.button("Remove photo"):
                st.session_state.campaign_media_path = None
                st.rerun()

    with right:
        st.subheader("👁 Live Preview")
        if message:
            st.markdown(message.replace("\n", "  \n"))
        else:
            st.caption("Nothing to preview")

        if st.session_state.get("campaign_media_path"):
            st.image(st.session_state.campaign_media_path, width=260)

        st.divider()
        st.subheader("⏱ Delay")

        delay_mode = st.radio("Mode", ["Fixed", "Random"], horizontal=True, label_visibility="collapsed")

        if delay_mode == "Fixed":
            delay_choice = st.selectbox("Seconds", [3, 5, 8, 10, 15, 20, 30], index=1)
            delay_value = float(delay_choice)
            random_range = None
        else:
            range_choice = st.selectbox(
                "Range", ["3–7 sec", "5–10 sec", "8–15 sec", "10–20 sec", "15–30 sec"]
            )
            mapping = {
                "3–7 sec": (3, 7),
                "5–10 sec": (5, 10),
                "8–15 sec": (8, 15),
                "10–20 sec": (10, 20),
                "15–30 sec": (15, 30),
            }
            random_range = mapping[range_choice]
            delay_value = 5.0

        st.divider()
        st.subheader("🚀 Send")

        if selected_count == 0:
            st.warning("No recipients selected. Go to **Recipients** page first.")
        else:
            # Test Send
            if st.button("🧪 Test Send (to Saved Messages)", use_container_width=True):
                try:
                    media = st.session_state.get("campaign_media_path")
                    async def _test():
                        if media:
                            await tg.client.send_file("me", media, caption=message or None)
                        else:
                            await tg.client.send_message("me", message)
                    tg._run(_test())
                    st.success("Test message sent to Saved Messages ✓")
                except Exception as e:
                    st.error(f"Test failed: {e}")

            st.write("")

            # Start Campaign
            if st.button("🚀 Start Campaign", type="primary", use_container_width=True,
                         disabled=st.session_state.get("is_sending", False)):

                if not message.strip():
                    st.error("Message is empty")
                else:
                    jobs = build_jobs_from_selected(
                        message=message,
                        media_path=st.session_state.get("campaign_media_path")
                    )

                    if not jobs:
                        st.error("No selected recipients")
                    else:
                        st.session_state.is_sending = True
                        log_lines = [f"Starting campaign → {len(jobs)} recipients"]

                        def progress_cb(current, total, name, success, failed, remaining):
                            pass  # no Streamlit calls from background thread

                        def log_cb(line):
                            log_lines.append(line)

                        try:
                            with st.spinner(f"Sending to {len(jobs)} recipients... (this may take a while)"):
                                async def _run_campaign():
                                    sender = Sender(tg.client)
                                    return await sender.run(
                                        jobs=jobs,
                                        delay=delay_value,
                                        random_range=random_range,
                                        progress_callback=progress_cb,
                                        log_callback=log_cb,
                                    )

                                result = tg._run(_run_campaign())

                            log_lines.append(
                                f"\n✅ Finished  •  Success: {result.success}  "
                                f"Failed: {result.failed}  Skipped: {result.skipped}"
                            )
                            st.session_state.live_log = log_lines
                            st.session_state.last_result = result
                            st.success(
                                f"Campaign finished — ✓ {result.success}   ✗ {result.failed}"
                            )
                        except Exception as e:
                            log_lines.append(f"❌ Error: {e}")
                            st.session_state.live_log = log_lines
                            st.error(f"Campaign error: {e}")
                            add_log("error", "Campaign failed", str(e))
                        finally:
                            st.session_state.is_sending = False

    # Show previous log if exists
    if st.session_state.get("live_log"):
        st.divider()
        st.subheader("📜 Last Campaign Log")
        st.code("\n".join(st.session_state.live_log[-50:]), language=None)


elif page == "📅 Scheduler":
    page_header("Scheduler", "Schedule messages (Phase 3)")
    st.info("Coming in Phase 3.")


# ─────────────────────────────────────────────
# PAGE: Logs
# ─────────────────────────────────────────────
elif page == "📜 Logs":
    page_header("Logs", "Recent activity")
    logs = get_logs(limit=150)
    if not logs:
        st.info("No logs yet.")
    else:
        for log in logs:
            level = log["level"].upper()
            icon = {"INFO": "ℹ️", "ERROR": "❌", "WARNING": "⚠️"}.get(level, "•")
            st.markdown(f"{icon} `{log['created_at']}` — **{level}** — {log['message']}")
            if log.get("details"):
                st.caption(log["details"])


# ─────────────────────────────────────────────
# PAGE: Settings
# ─────────────────────────────────────────────
elif page == "⚙️ Settings":
    page_header("Settings", "Login & configuration")

    st.subheader("1. Telegram Credentials")
    st.markdown(
        "Get your **API_ID** and **API_HASH** from "
        "[my.telegram.org](https://my.telegram.org) → API development tools."
    )

    if API_ID and API_HASH:
        st.success("API credentials found in `.env`")
    else:
        st.warning("API_ID / API_HASH missing. Create a `.env` file from `.env.example`.")

    st.divider()
    st.subheader("2. Login")

    if st.session_state.logged_in:
        me = st.session_state.me or {}
        st.success(f"Already logged in as **{me.get('first_name', '')}** (@{me.get('username', '')})")
        if st.button("Force Reconnect"):
            try:
                tg.connect()
                st.session_state.me = tg.get_me()
                st.rerun()
            except Exception as e:
                st.error(str(e))
    else:
        phone = st.text_input("Phone number", placeholder="+91XXXXXXXXXX", value=st.session_state.login_phone)
        if st.button("Send Code", type="primary"):
            if not phone:
                st.error("Enter phone number")
            elif not API_ID or not API_HASH:
                st.error("API_ID and API_HASH missing in .env")
            else:
                try:
                    tg.connect()
                    phone_code_hash = tg.start_login(phone)
                    st.session_state.phone_code_hash = phone_code_hash
                    st.session_state.login_phone = phone
                    st.success("Code sent! Check your Telegram app / SMS.")
                    st.rerun()
                except Exception as e:
                    st.error(f"Failed to send code: {e}")

        if st.session_state.phone_code_hash:
            code = st.text_input("Login code", placeholder="12345")
            password = st.text_input("2FA Password (if enabled)", type="password")
            if st.button("Complete Login"):
                try:
                    ok = tg.complete_login(
                        st.session_state.login_phone,
                        code,
                        st.session_state.phone_code_hash,
                        password or None
                    )
                    if ok:
                        st.session_state.logged_in = True
                        st.session_state.me = tg.get_me()
                        st.session_state.phone_code_hash = None
                        st.success("Login successful!")
                        st.rerun()
                    else:
                        st.error("Login failed")
                except Exception as e:
                    st.error(f"Login error: {e}")

    st.divider()
    st.subheader("3. Sync Recipients")
    last = get_setting("last_sync_at", "Never")
    st.caption(f"Last sync: **{last}**")
    st.write("Chats are auto-synced when you open the Dashboard (if older than 30 minutes). You can also sync manually here.")

    if st.button("🔄 Sync Now", type="primary", use_container_width=True):
        if not ensure_connected():
            st.error("Not logged in")
        else:
            with st.spinner("Syncing all dialogs from Telegram…"):
                try:
                    from datetime import datetime
                    count = tg.sync_dialogs()
                    now = datetime.utcnow()
                    set_setting("last_sync_iso", now.isoformat())
                    set_setting("last_sync_at", now.strftime("%d %b %H:%M"))
                    st.success(f"✅ Synced {count} chats")
                    st.rerun()
                except Exception as e:
                    st.error(f"Sync failed: {e}")

    st.divider()
    st.subheader("4. Default Settings")
    delay = st.number_input("Default delay between messages (seconds)", min_value=1.0, value=3.0, step=0.5)
    if st.button("Save Defaults"):
        set_setting("default_delay", delay)
        st.success("Saved")
