"""Streamlit dashboard for the Dumroo AI multi-agent Hub.

Run with:
    streamlit run dashboard.py
"""

import html
import os
from pathlib import Path
import subprocess
import sys

import streamlit as st

from hub import Hub, SUSPEND_THRESHOLD

DB_PATH = Path(os.environ.get("HUB_DB_PATH", "hub.db"))
MAIN_PY = Path(__file__).with_name("main.py")

PERMISSION_LABELS = {
    "accept_tasks": "Accept tasks",
    "send_message": "Send signed messages",
    "draft_worksheet": "Draft worksheets",
    "verify_answers": "Verify answers",
    "discover": "Discover partners",
    "assign": "Assign tasks",
    "read_brief": "Read task briefs",
    "read_worksheet": "Read worksheets",
}

BLOCKED_ACTIONS = {
    "blocked_by_stop_flag",
    "reject_message",
    "reject_replay",
    "reject_invalid_signature",
    "reject_suspended_recipient",
    "reject_review",
    "reject_duplicate_review",
    "revoke_permission",
    "task_start_blocked_stopped",
    "teamwork_stopped_midway",
    "discover_partner_failed",
    "teamwork_no_eligible_agent",
}

OPERATOR_ACTIONS = {"stop_agent", "resume_agent", "stop_all", "resume_all", "reset_demo_history"}
SUCCESS_ACTIONS = {"approve_and_save_worksheet", "choose_partner", "accept_review"}

CUSTOM_CSS = """
<style>
    /* Global canvas and readable demo typography */
    .stApp {
        background-color: #F4F6FB;
        color: #0F172A;
        font-family: "Inter", "Segoe UI", system-ui, -apple-system, sans-serif;
    }
    .block-container {
        max-width: 1220px;
        padding-top: 2rem;
        padding-bottom: 3rem;
    }
    header[data-testid="stHeader"] {
        background: transparent;
    }

    /* Hero header */
    .hero-card {
        background: linear-gradient(135deg, #0F172A 0%, #1E293B 60%, #312E81 100%);
        color: #FFFFFF;
        border-radius: 20px;
        padding: 2rem 2.25rem;
        margin-bottom: 1.25rem;
        box-shadow: 0 12px 30px rgba(15, 23, 42, 0.14);
    }
    .hero-kicker {
        display: inline-block;
        font-size: 0.78rem;
        font-weight: 700;
        letter-spacing: 0.08em;
        text-transform: uppercase;
        color: #C7D2FE;
        background: rgba(255, 255, 255, 0.1);
        padding: 0.28rem 0.7rem;
        border-radius: 999px;
        margin-bottom: 0.75rem;
    }
    .hero-title {
        font-size: 2.6rem;
        font-weight: 800;
        line-height: 1.1;
        letter-spacing: -0.02em;
        margin: 0 0 0.5rem 0;
        color: #FFFFFF;
    }
    .hero-subtitle {
        font-size: 1.08rem;
        line-height: 1.45;
        color: #E2E8F0;
        margin: 0 0 1.4rem 0;
        max-width: 780px;
    }
    .kpi-grid {
        display: grid;
        grid-template-columns: repeat(3, minmax(0, 1fr));
        gap: 0.9rem;
    }
    .kpi-box {
        background: rgba(255, 255, 255, 0.09);
        border: 1px solid rgba(255, 255, 255, 0.16);
        border-radius: 14px;
        padding: 0.9rem 1.15rem;
    }
    .kpi-label {
        font-size: 0.82rem;
        font-weight: 600;
        color: #CBD5E1;
        text-transform: uppercase;
        letter-spacing: 0.05em;
    }
    .kpi-value {
        font-size: 2rem;
        font-weight: 800;
        color: #FFFFFF;
        font-variant-numeric: tabular-nums;
        line-height: 1.2;
        margin-top: 0.15rem;
    }
    .kpi-value.blocked {
        color: #FCA5A5;
    }
    .kpi-value.verified {
        color: #6EE7B7;
    }

    /* Section headings */
    .section-heading {
        font-size: 1.35rem;
        font-weight: 750;
        color: #0F172A;
        letter-spacing: -0.01em;
        margin: 1.35rem 0 0.65rem 0;
    }

    /* Control bar buttons */
    div.stButton > button {
        border-radius: 10px;
        font-weight: 650;
        font-size: 0.95rem;
        padding: 0.55rem 0.9rem;
        border: 1px solid #CBD5E1;
        transition: all 0.12s ease;
    }
    div.stButton > button[kind="primary"] {
        background-color: #4338CA;
        border-color: #4338CA;
        color: #FFFFFF;
    }
    div.stButton > button[kind="primary"]:hover {
        background-color: #3730A3;
        border-color: #3730A3;
    }
    div.stButton > button:disabled {
        opacity: 0.45;
    }

    /* Agent card styling (wraps Streamlit bordered containers) */
    div[data-testid="stVerticalBlockBorderWrapper"] {
        background: #FFFFFF;
        border: 1px solid #E2E8F0 !important;
        border-radius: 16px !important;
        padding: 1.1rem 1.2rem 0.95rem 1.2rem !important;
        box-shadow: 0 4px 14px rgba(15, 23, 42, 0.05);
        margin-bottom: 0.85rem;
    }
    .agent-head {
        display: flex;
        justify-content: space-between;
        align-items: flex-start;
        gap: 0.75rem;
        margin-bottom: 0.6rem;
    }
    .agent-name {
        font-size: 1.22rem;
        font-weight: 800;
        color: #0F172A;
        line-height: 1.2;
    }
    .agent-owner {
        font-size: 0.88rem;
        color: #475569;
        margin-top: 0.15rem;
    }
    .agent-skills {
        font-size: 0.85rem;
        color: #334155;
        margin: 0.25rem 0 0.5rem 0;
    }
    .skill-chip {
        display: inline-block;
        background: #EEF2FF;
        color: #3730A3;
        border: 1px solid #C7D2FE;
        font-size: 0.76rem;
        font-weight: 650;
        padding: 0.12rem 0.5rem;
        border-radius: 999px;
        margin-right: 0.3rem;
        margin-top: 0.2rem;
    }
    .status-pill {
        display: inline-block;
        font-size: 0.75rem;
        font-weight: 750;
        letter-spacing: 0.05em;
        padding: 0.25rem 0.65rem;
        border-radius: 999px;
        white-space: nowrap;
    }
    .status-active {
        background: #ECFDF5;
        color: #047857;
        border: 1px solid #A7F3D0;
    }
    .status-stopped {
        background: #FEF2F2;
        color: #B91C1C;
        border: 1px solid #FECACA;
    }
    .status-suspended {
        background: #FFFBEB;
        color: #B45309;
        border: 1px solid #FDE68A;
    }

    /* Reputation meter inside card */
    .rep-row {
        display: flex;
        justify-content: space-between;
        align-items: baseline;
        margin: 0.6rem 0 0.28rem 0;
    }
    .rep-score {
        font-size: 1.65rem;
        font-weight: 800;
        color: #0F172A;
        font-variant-numeric: tabular-nums;
    }
    .rep-meta {
        font-size: 0.84rem;
        color: #475569;
        font-variant-numeric: tabular-nums;
    }
    .rep-track {
        width: 100%;
        height: 8px;
        border-radius: 999px;
        background: #E2E8F0;
        overflow: hidden;
        margin-bottom: 0.85rem;
    }
    .rep-fill {
        height: 100%;
        border-radius: 999px;
        background: linear-gradient(90deg, #4338CA 0%, #059669 100%);
    }
    .rep-fill.low {
        background: #DC2626;
    }

    /* Can do / Cannot do lists */
    .perm-grid {
        display: grid;
        grid-template-columns: 1fr 1fr;
        gap: 0.7rem;
        margin-bottom: 0.8rem;
    }
    .perm-box {
        border-radius: 12px;
        padding: 0.65rem 0.75rem;
        font-size: 0.86rem;
        line-height: 1.4;
    }
    .perm-can {
        background: #F0FDF4;
        border: 1px solid #BBF7D0;
    }
    .perm-cannot {
        background: #FEF2F2;
        border: 1px solid #FECACA;
    }
    .perm-title {
        font-size: 0.74rem;
        font-weight: 800;
        letter-spacing: 0.05em;
        text-transform: uppercase;
        margin-bottom: 0.3rem;
    }
    .perm-can .perm-title { color: #166534; }
    .perm-cannot .perm-title { color: #991B1B; }
    .perm-item {
        margin: 0.14rem 0;
        color: #1E293B;
    }

    /* Activity timeline */
    .timeline-item {
        background: #FFFFFF;
        border: 1px solid #E2E8F0;
        border-left: 5px solid #94A3B8;
        border-radius: 12px;
        padding: 0.75rem 1rem;
        margin-bottom: 0.55rem;
        box-shadow: 0 2px 6px rgba(15, 23, 42, 0.03);
    }
    .timeline-item.blocked {
        background: #FEF2F2;
        border-color: #FECACA;
        border-left-color: #DC2626;
    }
    .timeline-item.success {
        background: #F0FDF4;
        border-color: #BBF7D0;
        border-left-color: #059669;
    }
    .timeline-item.operator {
        background: #EEF2FF;
        border-color: #C7D2FE;
        border-left-color: #4338CA;
    }
    .timeline-top {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 0.5rem;
        margin-bottom: 0.28rem;
    }
    .tl-badge {
        font-size: 0.7rem;
        font-weight: 800;
        letter-spacing: 0.05em;
        text-transform: uppercase;
        padding: 0.16rem 0.5rem;
        border-radius: 6px;
        background: #E2E8F0;
        color: #334155;
    }
    .tl-badge.blocked { background: #DC2626; color: #FFFFFF; }
    .tl-badge.success { background: #059669; color: #FFFFFF; }
    .tl-badge.operator { background: #4338CA; color: #FFFFFF; }
    .tl-actor {
        font-weight: 750;
        font-size: 0.94rem;
        color: #0F172A;
    }
    .tl-action {
        font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
        font-size: 0.84rem;
        color: #475569;
    }
    .tl-time {
        margin-left: auto;
        font-size: 0.78rem;
        color: #64748B;
        font-variant-numeric: tabular-nums;
    }
    .tl-reason {
        font-size: 0.92rem;
        line-height: 1.42;
        color: #1E293B;
    }

    @media (max-width: 780px) {
        .kpi-grid, .perm-grid {
            grid-template-columns: 1fr;
        }
        .hero-title {
            font-size: 2rem;
        }
    }
</style>
"""

st.set_page_config(page_title="Agents that earn trust — Dumroo AI Hub", layout="wide")


def get_hub() -> Hub:
    return Hub(str(DB_PATH))


def start_slow_teamwork_process() -> subprocess.Popen:
    env = os.environ.copy()
    env["HUB_DB_PATH"] = str(DB_PATH)
    return subprocess.Popen(
        [sys.executable, str(MAIN_PY), "teamwork-slow"],
        cwd=str(MAIN_PY.parent),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=env,
    )


def get_start_blocker(agents: list[dict]) -> str | None:
    """Return a clear message if stopped agents prevent slow teamwork from starting."""
    by_name = {a["name"]: a for a in agents}
    if not by_name:
        return None
    if by_name.get("planner_lead", {}).get("stopped"):
        return (
            "Cannot start slow teamwork: 'planner_lead' is currently STOPPED. "
            "Click 'Resume' on planner_lead or 'Resume All' first."
        )
    writers = [
        a["name"]
        for a in agents
        if "write_worksheet" in a["skills"] and "draft_worksheet" in a["permissions"]
    ]
    if writers and all(by_name[w]["stopped"] for w in writers):
        return (
            f"Cannot start slow teamwork: all writer agents ({', '.join(writers)}) are STOPPED. "
            "Click 'Resume' on a writer or 'Resume All' first."
        )
    checkers = [
        a["name"]
        for a in agents
        if "verify_math" in a["skills"] and "verify_answers" in a["permissions"]
    ]
    if checkers and all(by_name[c]["stopped"] for c in checkers):
        return (
            f"Cannot start slow teamwork: all checker agents ({', '.join(checkers)}) are STOPPED. "
            "Click 'Resume' on a checker or 'Resume All' first."
        )
    return None


def _perm_label(code: str) -> str:
    return PERMISSION_LABELS.get(code, code.replace("_", " ").capitalize())


def _is_blocked_entry(entry: dict) -> bool:
    return entry["action"] in BLOCKED_ACTIONS


def _entry_kind(entry: dict) -> tuple[str, str]:
    action = entry["action"]
    if action in BLOCKED_ACTIONS:
        return "blocked", "Blocked"
    if action in OPERATOR_ACTIONS:
        return "operator", "Control"
    if action in SUCCESS_ACTIONS or (action == "record_task_result" and entry["details"].get("passed")):
        return "success", "Verified"
    return "neutral", "Log"


def _render_hero(agent_count: int, verified_tasks: int, blocked_count: int) -> None:
    st.markdown(
        f"""
        <div class="hero-card">
            <div class="hero-kicker">Dumroo AI &middot; Local SQLite Hub &middot; Ed25519 Signed</div>
            <h1 class="hero-title">Agents that earn trust</h1>
            <p class="hero-subtitle">
                Every agent signs messages with a one-time nonce and earns reputation strictly from verified task history.
            </p>
            <div class="kpi-grid">
                <div class="kpi-box">
                    <div class="kpi-label">Registered Agents</div>
                    <div class="kpi-value">{agent_count}</div>
                </div>
                <div class="kpi-box">
                    <div class="kpi-label">Verified Tasks</div>
                    <div class="kpi-value verified">{verified_tasks}</div>
                </div>
                <div class="kpi-box">
                    <div class="kpi-label">Blocked Actions</div>
                    <div class="kpi-value blocked">{blocked_count}</div>
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _render_agent_card(agent: dict) -> None:
    bd = agent["reputation_breakdown"]
    rep = float(agent["reputation"])
    fill_pct = max(4, min(100, int(round(rep * 100))))
    low_rep = rep < SUSPEND_THRESHOLD

    if agent["stopped"]:
        status_cls, status_text = "status-stopped", "STOPPED"
    elif low_rep or "accept_tasks" not in agent["permissions"]:
        status_cls, status_text = "status-suspended", "LOW REP / SUSPENDED"
    else:
        status_cls, status_text = "status-active", "ACTIVE"

    can_perms = list(agent["permissions"])
    cannot_perms = [p for p in PERMISSION_LABELS if p not in can_perms]
    skills_html = (
        "".join(
            f'<span class="skill-chip">{html.escape(s.replace("_", " "))}</span>'
            for s in agent["skills"]
        )
        or "<span>None</span>"
    )

    can_html = (
        "".join(f'<div class="perm-item">&#10003; {html.escape(_perm_label(p))}</div>' for p in can_perms)
        or '<div class="perm-item">None</div>'
    )
    cannot_html = (
        "".join(f'<div class="perm-item">&#10007; {html.escape(_perm_label(p))}</div>' for p in cannot_perms)
        or '<div class="perm-item">None</div>'
    )

    with st.container(border=True):
        st.markdown(
            f"""
            <div class="agent-head">
                <div>
                    <div class="agent-name">{html.escape(agent['name'])}</div>
                    <div class="agent-owner">Owner: <strong>{html.escape(agent['owner'])}</strong></div>
                </div>
                <span class="status-pill {status_cls}">{status_text}</span>
            </div>
            <div class="agent-skills"><strong>Skills:</strong> {skills_html}</div>
            <div class="rep-row">
                <span class="rep-score">{rep:.4f}</span>
                <span class="rep-meta">{bd['passes']}p / {bd['fails']}f &middot; rev +{bd['review_pos_weight']:.1f} / -{bd['review_neg_weight']:.1f}</span>
            </div>
            <div class="rep-track">
                <div class="rep-fill {'low' if low_rep else ''}" style="width: {fill_pct}%;"></div>
            </div>
            <div class="perm-grid">
                <div class="perm-box perm-can">
                    <div class="perm-title">Can do</div>
                    {can_html}
                </div>
                <div class="perm-box perm-cannot">
                    <div class="perm-title">Cannot do</div>
                    {cannot_html}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        b1, b2 = st.columns(2)
        with b1:
            if st.button(
                "Stop",
                key=f"stop_{agent['name']}",
                disabled=agent["stopped"],
                width="stretch",
            ):
                h = get_hub()
                try:
                    h.stop_agent(agent["name"], reason="Stopped via Streamlit dashboard.")
                finally:
                    h.close()
                st.rerun()
        with b2:
            if st.button(
                "Resume",
                key=f"resume_{agent['name']}",
                disabled=not agent["stopped"],
                width="stretch",
            ):
                h = get_hub()
                try:
                    h.resume_agent(agent["name"], reason="Resumed via Streamlit dashboard.")
                finally:
                    h.close()
                st.session_state["start_warning"] = ""
                st.rerun()


def render_dashboard_body() -> None:
    hub = get_hub()
    try:
        agents = hub.list_agents()
        logs = hub.get_action_logs()
        verified_tasks = hub.conn.execute("SELECT COUNT(*) FROM tasks WHERE passed = 1").fetchone()[0]
    finally:
        hub.close()

    blocked_count = sum(1 for e in logs if _is_blocked_entry(e))
    _render_hero(len(agents), verified_tasks, blocked_count)

    # Global controls right below the header so Stop All / Resume All stay immediately visible.
    c1, c2, c3, c4 = st.columns([3, 2, 2, 1.5])
    with c1:
        proc = st.session_state.get("slow_proc")
        running = proc is not None and proc.poll() is None
        if st.button(
            "Start Slow Teamwork (2s/step)",
            type="primary",
            disabled=running,
            width="stretch",
        ):
            blocker = get_start_blocker(agents)
            if blocker:
                st.session_state["start_warning"] = blocker
            else:
                st.session_state["start_warning"] = ""
                st.session_state["slow_proc"] = start_slow_teamwork_process()
                st.session_state["last_proc_output"] = ""
            st.rerun()
    with c2:
        if st.button("Stop All", type="secondary", width="stretch"):
            h = get_hub()
            try:
                h.stop_all(reason="Emergency Stop All clicked on dashboard.")
            finally:
                h.close()
            st.rerun()
    with c3:
        if st.button("Resume All", type="secondary", width="stretch"):
            h = get_hub()
            try:
                h.resume_all(reason="Resume All clicked on dashboard.")
            finally:
                h.close()
            st.session_state["start_warning"] = ""
            st.rerun()
    with c4:
        if st.button("Refresh", width="stretch"):
            st.rerun()

    if st.session_state.get("start_warning"):
        st.warning(st.session_state["start_warning"])

    # Live background slow teamwork status banner.
    proc = st.session_state.get("slow_proc")
    if proc is not None:
        code = proc.poll()
        if code is None:
            st.info(
                f"Slow teamwork process is running (PID {proc.pid}, 2s/step). "
                "Use Stop or Stop All to halt it midway."
            )
        else:
            output = ""
            if proc.stdout:
                output = proc.stdout.read()
                proc.stdout.close()
            st.session_state["last_proc_output"] = output
            st.session_state["slow_proc"] = None
            if code == 0:
                st.success("Slow teamwork completed successfully (existing history preserved).")
            elif code == 2:
                st.warning("Slow teamwork was STOPPED by hub.db stop flag.")
            else:
                st.error(f"Slow teamwork exited with code {code}.")

    if st.session_state.get("last_proc_output"):
        with st.expander("Last slow teamwork process output"):
            st.code(st.session_state["last_proc_output"], language="text")

    # Agent cards grid.
    st.markdown('<div class="section-heading">Agent Profiles &amp; Permissions</div>', unsafe_allow_html=True)
    if not agents:
        st.warning(
            "No agents in hub.db yet. Click 'Start Slow Teamwork (2s/step)' or run "
            "`python main.py teamwork`."
        )
    else:
        for i in range(0, len(agents), 2):
            cols = st.columns(2, gap="medium")
            for col, agent in zip(cols, agents[i : i + 2]):
                with col:
                    _render_agent_card(agent)

    # Clear activity timeline with blocked actions highlighted.
    st.markdown('<div class="section-heading">Activity Timeline</div>', unsafe_allow_html=True)
    if not logs:
        st.caption("No logged actions yet.")
    else:
        f1, f2 = st.columns([3, 1.5])
        with f1:
            actor_filter = st.selectbox(
                "Filter by actor",
                ["All"] + sorted({entry["actor"] for entry in logs}),
                key="actor_filter",
                label_visibility="collapsed",
            )
        with f2:
            blocked_only = st.toggle("Show blocked actions only", key="blocked_only")

        filtered = logs if actor_filter == "All" else [e for e in logs if e["actor"] == actor_filter]
        if blocked_only:
            filtered = [e for e in filtered if _is_blocked_entry(e)]

        if not filtered:
            st.caption("No matching activity entries.")
        else:
            items_html: list[str] = []
            for entry in reversed(filtered):
                kind, badge_label = _entry_kind(entry)
                items_html.append(
                    f"""
                    <div class="timeline-item {kind}">
                        <div class="timeline-top">
                            <span class="tl-badge {kind}">{badge_label}</span>
                            <span class="tl-actor">{html.escape(entry['actor'])}</span>
                            <span class="tl-action">{html.escape(entry['action'])}</span>
                            <span class="tl-time">#{entry['id']} &middot; {html.escape(entry['timestamp'])}</span>
                        </div>
                        <div class="tl-reason">{html.escape(entry['reason'])}</div>
                    </div>
                    """
                )
            st.markdown("".join(items_html), unsafe_allow_html=True)


def main() -> None:
    st.markdown(CUSTOM_CSS, unsafe_allow_html=True)

    @st.fragment(run_every="1s")
    def live_panel() -> None:
        render_dashboard_body()

    live_panel()


if __name__ == "__main__":
    main()
