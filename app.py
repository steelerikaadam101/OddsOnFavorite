import json, os, sqlite3
from datetime import datetime
import pandas as pd
import streamlit as st
from database import TEST_MODE, get_connection, init_db
from splits_parser import parse_draftkings_bulk, save_parsed_splits
from parlay_builder import build_parlay_combinations, save_generated_parlays
from scanner import run_wave_scan
from boxscore_sync import run_overnight_sync_and_backup
from diagnostics import run_sport_diagnostics, approve_diagnostic_proposal

st.set_page_config(page_title="OddsOnFavorite | 9-Sport Sharp Analytics", page_icon="🔥", layout="wide")
init_db()

st.markdown("""<style>
.stApp { background-color: #0D1117; color: #F0F6FC; }
section[data-testid="stSidebar"] { background-color: #161B22; border-right: 1px solid #30363D; }
h1, h2, h3 { color: #FF5500 !important; font-weight: 800; }
.metric-card { background: #161B22; border: 1px solid #30363D; border-left: 4px solid #FF5500; border-radius: 8px; padding: 14px 16px; margin-bottom: 10px; }
.edge-badge { background: rgba(255,85,0,0.18); color: #FF7B33; border: 1px solid #FF5500; padding: 2px 8px; border-radius: 12px; font-size: 0.8rem; font-weight: 700; }
.stButton>button { background-color: #FF5500; color: #FFFFFF; border: none; font-weight: 700; border-radius: 6px; }
.stButton>button:hover { background-color: #E04800; color: #FFFFFF; }
</style>""", unsafe_allow_html=True)

ADMIN_PIN = os.getenv("ADMIN_PIN", "2468")
if "is_admin" not in st.session_state:
    st.session_state.is_admin = False

with st.sidebar:
    st.markdown("## 🔥 OddsOnFavorite")
    st.caption(f"Mode: {'TEST_MODE' if TEST_MODE else 'LIVE'} • 9-Sport Engine")
    st.divider()
    if not st.session_state.is_admin:
        st.info("👀 Viewing in **Read-Only Friend Mode**")
        pin_input = st.text_input("Admin PIN", type="password", placeholder="Enter PIN to unlock admin")
        if st.button("Unlock Admin"):
            if pin_input == ADMIN_PIN:
                st.session_state.is_admin = True
                st.rerun()
            else:
                st.error("Invalid PIN")
    else:
        st.success("🔓 **Admin Mode Active**")
        if st.button("Lock to Read-Only"):
            st.session_state.is_admin = False
            st.rerun()
    st.divider()
    sports_list = ["ALL", "NFL", "CFB", "NBA", "CBB", "NHL", "MLB", "MME", "TENNIS", "GOLF"]
    selected_sport = st.selectbox("Filter Sport", sports_list, index=0)
    min_ev = st.slider("Min EV %", -5.0, 20.0, 0.0, 0.5)
    min_conf = st.slider("Min Confidence", 0, 100, 0, 5)

conn = get_connection()
dates_df = pd.read_sql_query("SELECT DISTINCT game_date FROM games ORDER BY game_date DESC", conn)
avail_dates = dates_df["game_date"].tolist() if not dates_df.empty else [datetime.utcnow().strftime("%Y-%m-%d")]
selected_date = st.sidebar.selectbox("Slate Date", avail_dates, index=0)

query = "SELECT * FROM games WHERE game_date = ?"
params = [selected_date]
if selected_sport != "ALL":
    query += " AND sport = ?"
    params.append(selected_sport)
df = pd.read_sql_query(query, conn, params=params)

st.title("🔥 OddsOnFavorite — 9-Sport Sharp Analytics")
if not df.empty:
    df["ev_pct"] = pd.to_numeric(df["ev_pct"], errors="coerce").fillna(0.0)
    df["confidence_score"] = pd.to_numeric(df["confidence_score"], errors="coerce").fillna(0.0)
    df["kelly_units"] = pd.to_numeric(df["kelly_units"], errors="coerce").fillna(0.0)
    df["true_prob"] = pd.to_numeric(df["true_prob"], errors="coerce").fillna(0.0)
    filt = df[(df["ev_pct"] >= min_ev) & (df["confidence_score"] >= min_conf)].sort_values(by=["ev_pct", "confidence_score"], ascending=False)
else:
    filt = pd.DataFrame()

c1, c2, c3, c4 = st.columns(4)
c1.metric("Slate Games", len(df))
c2.metric("Actionable Edges", len(filt[filt["ev_pct"] > 0]) if not filt.empty else 0)
c3.metric("Top EV %", f"{filt['ev_pct'].max():.2f}%" if not filt.empty else "0.00%")
c4.metric("Total Kelly Units", f"{filt[filt['ev_pct'] > 0]['kelly_units'].sum():.2f}u" if not filt.empty else "0.00u")

tabs = ["📊 Top Edges & Slate", "🎿 Correlation Parlays"]
if st.session_state.is_admin:
    tabs += ["📋 Splits Parser", "🛶 Admin & Diagnostics"]
active_tabs = st.tabs(tabs)

with active_tabs[0]:
    if filt.empty:
        st.warning("No games match the current slate date and filter criteria.")
    else:
        for _, r in filt.iterrows():
            drivers = []
            try:
                raw_d = json.loads(r.get("drivers_json") or "[]")
                drivers = raw_d if isinstance(raw_d, list) else [str(raw_d)]
            except Exception:
                drivers = []
            side_txt = r.get("top_side") or "PASS"
            line_txt = r.get("top_line") if pd.notna(r.get("top_line")) else ""
            odds_txt = int(r["top_odds"]) if pd.notna(r.get("top_odds")) else 0
            st.markdown(f"""<div class="metric-card">
                <div style="display:flex;justify-content:space-between;align-items:center;">
                    <span><span class="edge-badge">{r['sport']}</span> &nbsp;<b>{r['away_team']} @ {r['home_team']}</b></span>
                    <span style="color:#FF5500;font-weight:800;">EV: {r['ev_pct']:+.2f}% | Kelly: {r['kelly_units']:.2f}u</span>
                </div>
                <div style="margin-top:6px;font-size:0.95rem;">
                    Pick: <b>{side_txt} {line_txt} ({odds_txt:+d})</b> &nbsp;• &nbsp; True Prob: <b>{rget('true_prob',0)*100:.1f}%</b> &nbsp;• &nbsp; Conf: <b>{r['confidence_score']:.0f}/100</b>
                </div>
                <div style="margin-top:4px;color:#8B949E;font-size:0.85rem;">Drivers: {" • ".join(str(x) for x in drivers[:4]) if drivers else "Baseline market pricing"}</div>
            </div>""", unsafe_allow_html=True)

with active_tabs[1]:
    st.subheader("Correlation-Adjusted Parlay Builder")
    if filt.empty:
        st.info("No candidate games available on this slate for parlays.")
    else:
        candidates = []
        for _, r in filt[filt["ev_pct"] > 0].iterrows():
            candidates.append({
                "event_id": r["event_id"], "sport": r["sport"],
                "matchup": f"{r['away_team']} @ {r['Home_team'] if 'Home_team' in r else r['home_team']}",
                "market": r.get("top_market") or "ML", "side": r.get("top_side") or r["home_team"],
                "line": r.get("top_line"), "odds": int(r["top_odds"]) if pd.notna(r.get("top_odds")) else -110,
                "true_prob": float(r["true_prob"]), "ev_pct": float(r["ev_pct"]),
                "confidence_score": float(r["confidence_score"]),
            })
        leg_sel = st.multiselect("Leg Counts", [2, 3, 4], default=[2, 3])
        if len(candidates) >= 2 and leg_sel:
            combos = build_parlay_combinations(candidates, leg_counts=leg_sel, top_n=12)
            if not combos:
                st.info("No positive-EV parlay combinations found after correlation penalties.")
            else:
                for idx, p in enumerate(combos, 1):
                    legs_str = " + ".join([f"[{l.get('sport')}] {l.get('side')} ({int(l.get('odds',-110)):+k})" for l in p.get("legs", [])])
                    st.markdown(f"""<div class="metric-card">
                        <b>#{idx} • {len(p.get('legs',[]))}-Leg Parlay</b> — Odds: <b>{int(p.get('parlay_odds',0)):+k}</b> | EV: <b style="color:#FF5500;">{p.get('ev_pct',0):+.2f}%</b> | Kelly: <b>{p.get('kelly_units',0):.2f}u</b>
                        <div style="color:#8B949E;font-size:0.85rem;margin-top:4px;">{legs_str}</div>
                    </div>""", unsafe_allow_html=True)
                if st.session_state.is_admin and st.button("Save Top Parlays to DB "):
                    saved = save_generated_parlays(selected_date, combos)
                    st.success(f"Saved {saved} parlays for {selected_date}")
        else:
            st.info("Need at least 2 +EV candidates to build parlays.")

if st.session_state.is_admin:
    with active_tabs[2]:
        st.subheader("Paste Public & Sharp Betting Splits")
        raw_splits = st.text_area("Paste raw DraftKings / Circa splits text below", height=200)
        if st.button("Parse & Save Splits"):
            if raw_splits.strip():
                parsed = parse_draftkings_bulk(raw_splits)
                res = save_parsed_splits(parsed)
                st.success(f"Parsed {len(parsed)} rows -> DB Result: {res}")
                st.rerun()
            else:
                st.warning("Paste splits text first.")

    with active_tabs[3]:
        st.subheader("Pipeline Controls & Self-Learning Diagnostics")
        b1, b2, b3, b4 = st.columns(4)
        if b1.button("Run MORNING Scan"):
            st.json(run_wave_scan("MORNING", game_date=selected_date))
        if b2.button("Run AFTERNOON Scan"):
            st.json(run_wave_scan("AFTERNOON", game_date=selected_date))
        if b3.button("Run PREGAME Scan"):
            st.json(run_wave_scan("PREGAME", game_date=selected_date))
        if b4.button("Run Boxscore Sync"):
            st.json(run_overnight_sync_and_backup())

        st.divider()
        st.markdown("### 🧠 Self-Learning Weight Diagnostics")
        diag_sport = st.selectbox("Diagnostic Scope", ["ALL", "NFL", "CFB", "NBA", "CBB", "NHL", "MLB", "MME", "TENNIS", "GOLF"])
        if st.button("Run Diagnostics Check"):
            st.json(run_sport_diagnostics(sport=diag_sport, force=True))

        diag_df = pd.read_sql_query("SELECT * FROM diagnostics_log ORDER BY diag_id DESC LIMIT 10", conn)
        if diag_df.empty:
            st.info("No diagnostic runs logged yet.")
        else:
            st.dataframe(diag_df, use_container_width=True)
            pending = diag_df[diag_df["approval_status"] == "PENDING"]
            for _, dr in pending.iterrows():
                did = int(dr["diag_id"])
                ca, cb = st.columns(2)
                if ca.button(f"✅ Approve Proposal #{did}", key=f"app_{did}"):
                    st.json(approve_diagnostic_proposal(did, approve=True))
                    st.rerun()
                if cb.button(f"❌ Reject Proposal #{did}", key=f"rej_{did}"):
                    st.json(approve_diagnostic_proposal(did, approve=False))
                    st.rerun()
