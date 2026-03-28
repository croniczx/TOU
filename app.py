from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "tou_app_premium.db"
SEED_PATH = BASE_DIR / "tou_webapp_seed.json"
UTC_NOW = lambda: datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

GANG_OPTIONS = [
    "-", "Ufaseles", "Gencorp", "Sinners MC", "Insidious", "Nomads MC",
    "Triads", "MEOC", "Vandals", "Santos Cartel", "Notorious", "La Fuerza",
    "Lowkey Thieves", "Wraiths MC", "DOJ", "Gang Staff", "CMD", "Outcasts",
]
SECTION_ORDER = ["COMMAND", "SUPERVISORS", "OPERATORS", "TRAINEES"]
TABLE_CONFIG = {
    "members": {"title": "Members & Gang Affiliations", "description": "Member-linked roster with gangs stored on the person record.", "pk": "callsign"},
    "raids": {"title": "Raid Log", "description": "Operational raid history, leads, locations, and outcomes.", "pk": "id"},
    "actions": {"title": "Action Tracker", "description": "Officer notices, actions, and administrative follow-up.", "pk": "id"},
    "trainees": {"title": "TOU Trainees", "description": "Trainee progression and task completion.", "pk": "callsign"},
    "applicants_pre": {"title": "Applicants · Pre Interview", "description": "Initial applicant pipeline.", "pk": "id"},
    "applicants_passed": {"title": "Applicants · Interviewed / Passed", "description": "Applicants progressed beyond interview.", "pk": "id"},
    "ex_applicants": {"title": "Ex-Applicants", "description": "Archived or rejected applicants.", "pk": "id"},
    "aw_training": {"title": "AW Training", "description": "Advanced Weapons training records.", "pk": "id"},
    "tacair_training": {"title": "TacAir Training", "description": "TacAir test and capability records.", "pk": "id"},
    "payments": {"title": "Open Day Payments", "description": "2025 and 2026 monthly payment tracking.", "pk": "id"},
    "bank_numbers": {"title": "Bank Numbers", "description": "Officer bank details grouped by roster section.", "pk": "callsign"},
    "emails": {"title": "Emails", "description": "Contact list for FTO email workflows.", "pk": "id"},
    "hours": {"title": "Hours Dump", "description": "Imported hour and promotion reference data.", "pk": "id"},
    "discipline": {"title": "Discipline Dump", "description": "Disciplinary records reference table.", "pk": "id"},
    "budget_raw": {"title": "Budget Mirror", "description": "Raw budget grid mirrored from the workbook.", "pk": "row_id"},
    "audit_log": {"title": "Audit Log", "description": "Change history for shared editing accountability.", "pk": "id"},
}
NAV_GROUPS = {
    "Dashboard": ["dashboard"],
    "Roster": ["members", "bank_numbers", "emails"],
    "Operations": ["raids", "actions"],
    "People Pipeline": ["trainees", "applicants_pre", "applicants_passed", "ex_applicants"],
    "Training": ["aw_training", "tacair_training"],
    "Finance & Admin": ["payments", "hours", "discipline", "budget_raw", "audit_log"],
}


def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


DEFAULT_USERS = {
    "admin": {"password_hash": hash_password("admin123"), "role": "admin", "display_name": "TOU Admin"},
    "editor": {"password_hash": hash_password("editor123"), "role": "editor", "display_name": "TOU Editor"},
    "viewer": {"password_hash": hash_password("viewer123"), "role": "viewer", "display_name": "TOU Viewer"},
}


@st.cache_resource
def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def normalize_frame(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    out = df.copy()
    for col in out.columns:
        if out[col].dtype == object:
            out[col] = out[col].where(pd.notnull(out[col]), None)
    return out



def load_users() -> dict[str, dict[str, str]]:
    env_json = os.getenv("TOU_APP_USERS_JSON")
    if env_json:
        try:
            parsed = json.loads(env_json)
            if isinstance(parsed, dict) and parsed:
                return parsed
        except json.JSONDecodeError:
            pass
    return DEFAULT_USERS


USERS = load_users()


def seed_database(force: bool = False) -> None:
    conn = get_connection()
    cur = conn.cursor()
    if force:
        existing = cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        for row in existing:
            cur.execute(f'DROP TABLE IF EXISTS "{row[0]}"')
        conn.commit()

    has_members = cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='members'").fetchone()
    if not has_members:
        with open(SEED_PATH, "r", encoding="utf-8") as f:
            seed = json.load(f)
        for table_name, rows in seed.items():
            if not rows:
                continue
            if table_name == "budget_raw":
                width = max(len(r) for r in rows)
                cooked = []
                for idx, row in enumerate(rows, start=1):
                    record = {"row_id": idx}
                    for i in range(width):
                        record[f"col_{i+1}"] = row[i] if i < len(row) else None
                    cooked.append(record)
                df = pd.DataFrame(cooked)
            else:
                df = pd.DataFrame(rows)
            if table_name in {"raids", "actions", "applicants_pre", "applicants_passed", "ex_applicants", "aw_training", "tacair_training", "payments", "emails", "hours", "discipline"}:
                if "id" not in df.columns:
                    df.insert(0, "id", range(1, len(df) + 1))
            df = normalize_frame(df)
            df.to_sql(table_name, conn, index=False, if_exists="replace")
        conn.commit()

    has_audit = cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='audit_log'").fetchone()
    if not has_audit:
        pd.DataFrame(columns=["id", "timestamp", "user", "role", "table_name", "change_type", "record_pk", "summary"]).to_sql(
            "audit_log", conn, index=False, if_exists="replace"
        )
        conn.commit()



def load_df(table_name: str) -> pd.DataFrame:
    conn = get_connection()
    return pd.read_sql_query(f'SELECT * FROM "{table_name}"', conn)



def save_df(table_name: str, df: pd.DataFrame) -> None:
    conn = get_connection()
    normalize_frame(df).to_sql(table_name, conn, index=False, if_exists="replace")
    conn.commit()



def next_id(df: pd.DataFrame) -> int:
    if "id" not in df.columns or df.empty:
        return 1
    numeric = pd.to_numeric(df["id"], errors="coerce")
    max_id = int(numeric.max()) if numeric.notna().any() else 0
    return max_id + 1



def append_audit(table_name: str, change_type: str, record_pk: str, summary: str) -> None:
    audit = load_df("audit_log")
    audit_row = {
        "id": next_id(audit),
        "timestamp": UTC_NOW(),
        "user": st.session_state.get("username", "unknown"),
        "role": st.session_state.get("role", "unknown"),
        "table_name": table_name,
        "change_type": change_type,
        "record_pk": record_pk,
        "summary": summary,
    }
    audit = pd.concat([audit, pd.DataFrame([audit_row])], ignore_index=True)
    save_df("audit_log", audit)



def diff_summary(before: pd.DataFrame, after: pd.DataFrame, pk: str) -> list[dict[str, str]]:
    changes: list[dict[str, str]] = []
    b = before.copy()
    a = after.copy()
    if pk not in b.columns or pk not in a.columns:
        return changes
    b = b.fillna("")
    a = a.fillna("")
    b_keys = set(b[pk].astype(str))
    a_keys = set(a[pk].astype(str))
    for added in sorted(a_keys - b_keys):
        changes.append({"type": "created", "pk": added, "summary": f"Created record {added}"})
    for removed in sorted(b_keys - a_keys):
        changes.append({"type": "deleted", "pk": removed, "summary": f"Deleted record {removed}"})
    common = sorted(a_keys & b_keys)
    for key in common:
        b_row = b[b[pk].astype(str) == key].iloc[0]
        a_row = a[a[pk].astype(str) == key].iloc[0]
        edited_cols: list[str] = []
        for col in a.columns:
            if col == pk or col not in b.columns:
                continue
            if str(b_row.get(col, "")) != str(a_row.get(col, "")):
                edited_cols.append(col)
        if edited_cols:
            preview = ", ".join(edited_cols[:5])
            if len(edited_cols) > 5:
                preview += f" +{len(edited_cols)-5} more"
            changes.append({"type": "updated", "pk": key, "summary": f"Updated {key}: {preview}"})
    return changes



def can_edit() -> bool:
    return st.session_state.get("role") in {"admin", "editor"}



def is_admin() -> bool:
    return st.session_state.get("role") == "admin"



def login_screen() -> None:
    inject_css()
    col1, col2, col3 = st.columns([1, 1.05, 1])
    with col2:
        st.markdown(
            """
            <div class='login-shell'>
                <div class='login-badge'>TOU Shared Operations Platform</div>
                <div class='login-title'>Premium Online Hub</div>
                <div class='login-sub'>This version adds shared authentication, edit permissions, audit history, backups, and a cleaner command-style dashboard.</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        with st.form("login_form"):
            username = st.text_input("Username")
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Sign in", use_container_width=True)
        st.caption("Default demo accounts: admin / editor / viewer with passwords admin123 / editor123 / viewer123. Change them using TOU_APP_USERS_JSON in deployment.")
        if submitted:
            record = USERS.get(username.strip())
            if record and record.get("password_hash") == hash_password(password):
                st.session_state["authenticated"] = True
                st.session_state["username"] = username.strip()
                st.session_state["role"] = record.get("role", "viewer")
                st.session_state["display_name"] = record.get("display_name", username.strip())
                st.rerun()
            st.error("Invalid username or password.")



def metric_card(label: str, value: str, delta: str | None = None) -> None:
    st.markdown(
        f"""
        <div class='metric-card'>
            <div class='metric-label'>{label}</div>
            <div class='metric-value'>{value}</div>
            {f"<div class='metric-delta'>{delta}</div>" if delta else ""}
        </div>
        """,
        unsafe_allow_html=True,
    )



def inject_css() -> None:
    st.markdown(
        """
        <style>
            .stApp {background: radial-gradient(circle at top right, rgba(80,121,255,0.16), transparent 25%), linear-gradient(180deg, #06101d 0%, #0a1526 100%); color: #e9eef8;}
            section[data-testid="stSidebar"] {background: linear-gradient(180deg, #07101d 0%, #0c1728 100%); border-right: 1px solid rgba(255,255,255,.05);}
            .block-container {padding-top: 1rem; padding-bottom: 2rem; max-width: 1560px;}
            h1, h2, h3 {letter-spacing: -0.03em;}
            .hero, .login-shell, .section-box {
                padding: 1.3rem 1.4rem; border-radius: 22px; border: 1px solid rgba(124, 155, 255, 0.16);
                background: linear-gradient(180deg, rgba(15,26,44,0.96), rgba(9,18,32,0.96));
                box-shadow: 0 22px 48px rgba(0, 0, 0, 0.24);
            }
            .hero-title, .login-title {font-size: 2rem; font-weight: 850; margin-bottom: .25rem;}
            .hero-sub, .login-sub {color: #9db1cf;}
            .login-shell {margin-top: 16vh;}
            .login-badge, .info-badge {
                display: inline-block; padding: .28rem .65rem; border-radius: 999px;
                background: rgba(63,94,195,.16); border: 1px solid rgba(124,155,255,.22);
                color: #c9d6ff; font-size: .82rem; margin-bottom: .8rem;
            }
            .metric-card {
                background: linear-gradient(180deg, rgba(17,30,53,0.95), rgba(11,20,36,0.95));
                border: 1px solid rgba(124,155,255,0.18); border-radius: 18px; padding: 1rem; min-height: 120px;
            }
            .metric-label {color: #8ca5ca; font-size: .82rem; text-transform: uppercase; letter-spacing: .08em;}
            .metric-value {font-size: 2rem; font-weight: 850; margin-top: .4rem;}
            .metric-delta {color: #7fc2ff; margin-top: .35rem; font-size: .9rem;}
            .status-good {color: #7ef0b0;}
            .status-warn {color: #ffd479;}
            .status-bad {color: #ff9595;}
            .stDataFrame, .st-emotion-cache-1wmy9hl {border-radius: 18px; overflow: hidden;}
        </style>
        """,
        unsafe_allow_html=True,
    )



def render_dashboard() -> None:
    members = load_df("members")
    raids = load_df("raids")
    trainees = load_df("trainees")
    actions = load_df("actions")
    payments = load_df("payments")
    aw = load_df("aw_training")
    tac = load_df("tacair_training")
    apps_pre = load_df("applicants_pre")
    apps_passed = load_df("applicants_passed")
    discipline = load_df("discipline")
    audit = load_df("audit_log")

    outstanding = int((payments["paid"].astype(str).str.lower() != "true").sum()) if not payments.empty else 0
    successful_raids = int((raids["outcome"].fillna("").astype(str).str.lower() == "successful").sum()) if not raids.empty and "outcome" in raids.columns else 0
    competent_aw = int(aw["competent"].astype(bool).sum()) if not aw.empty and "competent" in aw.columns else 0
    trainee_count = int(members["callsign"].fillna("").astype(str).str.startswith("TOU-T").sum()) if not members.empty and "callsign" in members.columns else len(trainees)

    st.markdown(
        f"""
        <div class='hero'>
            <div class='info-badge'>Signed in as {st.session_state.get('display_name')} · {st.session_state.get('role','viewer').title()}</div>
            <div class='hero-title'>TOU Operations Hub · Premium</div>
            <div class='hero-sub'>Shared online command dashboard with authentication, member-safe gang syncing, shared editing, backups, and audit history.</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    row1 = st.columns(5)
    metrics = [
        ("Roster records", str(len(members)), f"{members['section'].nunique() if 'section' in members.columns else 0} sections"),
        ("Successful raids", str(successful_raids), f"{len(raids)} total raids"),
        ("Trainees", str(trainee_count), f"{len(trainees)} tracked trainee rows"),
        ("Outstanding payments", str(outstanding), f"${payments['amount'].fillna(0).sum():,.0f} total tracked" if 'amount' in payments.columns else None),
        ("Audit events", str(len(audit)), "Shared accountability enabled"),
    ]
    for col, (label, value, delta) in zip(row1, metrics):
        with col:
            metric_card(label, value, delta)

    row2 = st.columns(4)
    extra = [
        ("Action tracker", str(len(actions)), f"{actions['action_type'].nunique() if 'action_type' in actions.columns else 0} action types"),
        ("AW competent", str(competent_aw), f"{len(aw)} AW records"),
        ("TacAir records", str(len(tac)), f"{tac['department'].fillna('Unknown').nunique() if 'department' in tac.columns else 0} departments"),
        ("Discipline rows", str(len(discipline)), "Reference + history"),
    ]
    for col, (label, value, delta) in zip(row2, extra):
        with col:
            metric_card(label, value, delta)

    left, right = st.columns([1.1, 1])
    with left:
        st.subheader("Gang distribution")
        if not members.empty and "gang" in members.columns:
            gang_counts = (
                members.loc[members["name"].notna() & (members["name"] != ""), ["gang"]]
                .fillna("-")
                .value_counts()
                .reset_index(name="Members")
                .rename(columns={"gang": "Gang"})
            )
            if not gang_counts.empty:
                st.bar_chart(gang_counts.set_index("Gang"))
            else:
                st.info("No gang data available.")
        st.subheader("Section snapshot")
        if "section" in members.columns:
            section_counts = members.groupby("section", dropna=False).size().reset_index(name="Members")
            st.dataframe(section_counts, use_container_width=True, hide_index=True)

    with right:
        st.subheader("Recent raid outcomes")
        if not raids.empty:
            raid_cols = [c for c in ["date", "raid_lead", "property", "outcome"] if c in raids.columns]
            st.dataframe(raids[raid_cols].tail(10).iloc[::-1], use_container_width=True, hide_index=True)
        else:
            st.info("No raid records found.")

        st.subheader("Latest shared changes")
        if not audit.empty:
            st.dataframe(audit[["timestamp", "user", "table_name", "change_type", "summary"]].tail(12).iloc[::-1], use_container_width=True, hide_index=True)
        else:
            st.info("No audit events yet.")



def render_members() -> None:
    df = load_df("members")
    st.subheader("Members & Gang Affiliations")
    st.caption("Gang stays attached to the person record, not the row. Sorting and indexing can no longer break alignment.")
    query = st.text_input("Search roster", placeholder="Search by callsign, name, OOC name, Discord ID, gang, or section")
    working = df.copy()
    if query:
        mask = pd.Series(False, index=working.index)
        for col in [c for c in ["callsign", "name", "ooc_name", "discord_id", "gang", "section"] if c in working.columns]:
            mask |= working[col].fillna("").astype(str).str.contains(query, case=False, na=False)
        working = working[mask]

    section_options = [s for s in SECTION_ORDER if "section" in working.columns and s in working["section"].fillna("").unique()]
    tabs = st.tabs([s.title() for s in section_options] + ["All Members"])
    for i, section in enumerate(section_options + ["All Members"]):
        with tabs[i]:
            view = working if section == "All Members" else working[working["section"] == section]
            edited = st.data_editor(
                view,
                use_container_width=True,
                hide_index=True,
                num_rows="dynamic" if can_edit() else "fixed",
                disabled=not can_edit(),
                key=f"members_editor_{section}",
                column_config={
                    "callsign": st.column_config.TextColumn("Callsign", disabled=not is_admin()),
                    "gang": st.column_config.SelectboxColumn("Gang", options=GANG_OPTIONS, required=True),
                },
            )
            if can_edit() and st.button(f"Save {section}", key=f"save_members_{section}"):
                base = load_df("members")
                before = base.copy()
                edited = edited.reindex(columns=base.columns, fill_value=None)
                for _, row in edited.iterrows():
                    key = row["callsign"]
                    if key in base["callsign"].astype(str).tolist():
                        base.loc[base["callsign"].astype(str) == str(key), base.columns] = row.values
                    else:
                        base = pd.concat([base, pd.DataFrame([row])], ignore_index=True)
                changes = diff_summary(before, base, "callsign")
                save_df("members", base)
                for change in changes[:100]:
                    append_audit("members", change["type"], change["pk"], change["summary"])
                st.success(f"Saved {section} changes.")
                st.rerun()



def render_generic_table(table_name: str) -> None:
    cfg = TABLE_CONFIG[table_name]
    df = load_df(table_name)
    st.subheader(cfg["title"])
    st.caption(cfg["description"])
    pk = cfg["pk"]

    search = st.text_input(f"Search {cfg['title']}", key=f"search_{table_name}")
    working = df.copy()
    if search:
        mask = pd.Series(False, index=working.index)
        for col in working.columns:
            mask |= working[col].fillna("").astype(str).str.contains(search, case=False, na=False)
        working = working[mask]

    column_config: dict[str, Any] = {}
    if table_name == "payments" and "paid" in working.columns:
        column_config["paid"] = st.column_config.CheckboxColumn("Paid?")
    if table_name == "members" and "gang" in working.columns:
        column_config["gang"] = st.column_config.SelectboxColumn("Gang", options=GANG_OPTIONS)
    if table_name == "aw_training":
        for col in ["shooting_test", "sync_shots", "car_tyre", "heli_tyre", "competent", "marked_on_sheet"]:
            if col in working.columns:
                column_config[col] = st.column_config.CheckboxColumn(col.replace("_", " ").title())

    edited = st.data_editor(
        working,
        use_container_width=True,
        hide_index=True,
        num_rows="dynamic" if can_edit() and table_name != "audit_log" else "fixed",
        disabled=(not can_edit()) or table_name == "audit_log",
        key=f"editor_{table_name}",
        column_config=column_config,
    )

    left, right = st.columns([1, 1])
    with left:
        if can_edit() and table_name != "audit_log" and st.button(f"Save {cfg['title']}", key=f"save_{table_name}"):
            before = load_df(table_name)
            after = edited.reindex(columns=before.columns if not before.empty else edited.columns, fill_value=None)
            if pk == "id" and "id" in after.columns:
                ids = pd.to_numeric(after["id"], errors="coerce")
                next_val = int(ids.max()) + 1 if ids.notna().any() else 1
                for idx, val in ids.items():
                    if pd.isna(val) or str(val).strip() == "":
                        after.at[idx, "id"] = next_val
                        next_val += 1
            save_df(table_name, after)
            for change in diff_summary(before, after, pk)[:100]:
                append_audit(table_name, change["type"], change["pk"], change["summary"])
            st.success(f"Saved {cfg['title']}.")
            st.rerun()
    with right:
        st.download_button(
            f"Download {table_name}.csv",
            edited.to_csv(index=False).encode("utf-8"),
            file_name=f"{table_name}.csv",
            mime="text/csv",
            use_container_width=True,
            key=f"download_{table_name}",
        )



def render_payments_summary() -> None:
    payments = load_df("payments")
    top = st.columns(4)
    with top[0]:
        metric_card("Total entries", str(len(payments)))
    with top[1]:
        metric_card("Paid", str((payments["paid"].astype(str).str.lower() == "true").sum()) if "paid" in payments.columns else "0")
    with top[2]:
        metric_card("Unpaid", str((payments["paid"].astype(str).str.lower() != "true").sum()) if "paid" in payments.columns else "0")
    with top[3]:
        metric_card("Tracked value", f"${payments['amount'].fillna(0).sum():,.0f}" if "amount" in payments.columns else "$0")
    if all(col in payments.columns for col in ["year", "month"]):
        summary = payments.groupby(["year", "month"], dropna=False).agg(entries=(payments.columns[0], "count"), value=("amount", "sum" if "amount" in payments.columns else "count")).reset_index()
        st.dataframe(summary, use_container_width=True, hide_index=True)



def render_admin() -> None:
    st.subheader("Admin & Backup")
    st.caption("This premium version adds credentials, audit logs, and safer shared editing. Use admin access for resets and imports.")

    if not is_admin():
        st.info("Only admin users can access reset and import tools.")
        return

    c1, c2 = st.columns(2)
    with c1:
        if st.button("Reset database to seeded workbook"):
            seed_database(force=True)
            append_audit("system", "reset", "seed", "Reset database to workbook seed")
            st.success("Database reset complete.")
            st.rerun()
    with c2:
        backup = {}
        for table_name in TABLE_CONFIG:
            if table_name == "audit_log":
                continue
            backup[table_name] = load_df(table_name).replace({pd.NA: None}).to_dict(orient="records")
        st.download_button(
            "Download full JSON backup",
            json.dumps(backup, indent=2).encode("utf-8"),
            file_name="tou_app_premium_backup.json",
            mime="application/json",
            use_container_width=True,
        )

    uploaded = st.file_uploader("Restore from JSON backup", type=["json"])
    if uploaded is not None:
        try:
            payload = json.load(uploaded)
            for table_name, rows in payload.items():
                if table_name in TABLE_CONFIG and table_name != "audit_log":
                    save_df(table_name, pd.DataFrame(rows))
            append_audit("system", "restore", "backup", "Restored data from uploaded JSON backup")
            st.success("Backup restored.")
        except Exception as exc:
            st.error(f"Restore failed: {exc}")

    st.markdown(
        """
        <div class='section-box'>
            <strong>Deploy securely:</strong> on Streamlit Cloud, add <code>TOU_APP_USERS_JSON</code> in Secrets to replace the demo accounts.
            The app accepts a JSON object shaped like:
            <code>{"admin":{"password_hash":"<sha256>","role":"admin","display_name":"Your Name"}}</code>
        </div>
        """,
        unsafe_allow_html=True,
    )



def render_sidebar() -> str:
    st.sidebar.title("TOU Operations Hub")
    st.sidebar.caption("Premium shared app")
    st.sidebar.markdown(f"**User:** {st.session_state.get('display_name')}  ")
    st.sidebar.markdown(f"**Role:** {st.session_state.get('role').title()}  ")
    if st.sidebar.button("Sign out", use_container_width=True):
        for key in ["authenticated", "username", "role", "display_name"]:
            st.session_state.pop(key, None)
        st.rerun()

    nav_options: list[str] = []
    labels: dict[str, str] = {}
    for group, pages in NAV_GROUPS.items():
        st.sidebar.markdown(f"### {group}")
        for page in pages:
            nav_options.append(page)
            labels[page] = "Dashboard" if page == "dashboard" else TABLE_CONFIG[page]["title"]
    return st.sidebar.selectbox("Open module", nav_options, format_func=lambda p: labels[p])



def main() -> None:
    st.set_page_config(page_title="TOU Operations Hub Premium", page_icon="🛡️", layout="wide")
    seed_database()
    if not st.session_state.get("authenticated"):
        login_screen()
        return

    inject_css()
    page = render_sidebar()

    if page == "dashboard":
        render_dashboard()
        st.divider()
        render_admin()
        return
    if page == "members":
        render_members()
        return
    if page == "payments":
        render_payments_summary()
        st.divider()
    render_generic_table(page)


if __name__ == "__main__":
    main()
