import json
import os
import streamlit as st

SLATE_FILE = "data/live_slate.json"
MANUAL_FILE = "data/vsin_dk_cleatz_manual.json"

TEAM_LEAGUES = {"NFL", "NBA", "NHL", "MLB", "NCAAF", "NCAAB"}

def safe_float(val, default=0.0):
    try:
        if val is None or str(val).strip() == "":
            return default
        return float(val)
    except Exception:
        return default

def safe_int(val, default=50):
    try:
        if val is None or str(val).strip() == "":
            return default
        return max(0, min(100, int(float(val))))
    except Exception:
        return default

def show_splits_tab():
    st.subheader("📊 Sharp Money ($) % vs. Public Bets (Tickets) % — Handle Left • Bets Right")
    st.caption("Synced directly with your saved Cleatz, VSiN & DraftKings Network splits and line movement.")

    if not os.path.exists(SLATE_FILE):
        st.info("Tap **⚡ Scan Now** at the top first to load today's games.")
        return

    games = []
    try:
        with open(SLATE_FILE, "r") as f:
            payload = json.load(f)
            if isinstance(payload, dict):
                games = payload.get("games") or []
    except Exception:
        games = []

    manual_store = {}
    if os.path.exists(MANUAL_FILE):
        try:
            with open(MANUAL_FILE, "r") as f:
                loaded = json.load(f)
                if isinstance(loaded, dict):
                    manual_store = loaded
        except Exception:
            manual_store = {}

    shown = 0
    for idx, g in enumerate(games):
        if not isinstance(g, dict):
            continue
        lg = str(g.get("league") or "").upper()
        if lg not in TEAM_LEAGUES:
            continue

        gid = str(g.get("id", idx))
        away_name = str(g.get("away") or "Away").strip() or "Away"
        home_name = str(g.get("home") or "Home").strip() or "Home"
        aw_short = away_name.split()[-1]
        hm_short = home_name.split()[-1]
        mkey = f"{away_name.lower()}|{home_name.lower()}"

        sv = manual_store.get(gid) or manual_store.get(mkey) or {}
        if not isinstance(sv, dict):
            sv = {}

        sm_a, sb_a = safe_int(sv.get("sp_m"), 50), safe_int(sv.get("sp_b"), 50)
        tm_a, tb_a = safe_int(sv.get("tot_m"), 50), safe_int(sv.get("tot_b"), 50)
        mm_a, mb_a = safe_int(sv.get("ml_m"), 50), safe_int(sv.get("ml_b"), 50)

        c_sp = safe_float(sv.get("cur_sp"), safe_float(g.get("current_spread"), 0.0))
        o_sp = safe_float(g.get("open_spread"), c_sp)
        c_tot = safe_float(sv.get("cur_tot"), safe_float(g.get("current_total"), 0.0))
        o_tot = safe_float(g.get("open_total"), c_tot)

        sp_move = round(c_sp - o_sp, 1)
        tot_move = round(c_tot - o_tot, 1)

        max_gap = max(abs(sm_a - sb_a), abs(tm_a - tb_a), abs(mm_a - mb_a))
        src_tag = sv.get("source", "SAVED SPLITS") if sv else "50/50 DEFAULT"
        badge = f"🔥 {max_gap}% SHARP GAP" if max_gap >= 15 else (f"⚡ {max_gap}% Lean" if max_gap >= 8 else f"{max_gap}% Gap")

        with st.expander(f"{lg} • {away_name} vs {home_name} — {badge} [{src_tag}]"):
            st.caption(f"Line Movement: Spread Open {o_sp} → {c_sp} ({sp_move:+.1f}) | Total Open {o_tot} → {c_tot} ({tot_move:+.1f})")
            for label, side_a_lbl, side_h_lbl, m_a, b_a in [
                ("Spread", aw_short, hm_short, sm_a, sb_a),
                ("Total (O/U)", "Over", "Under", tm_a, tb_a),
                ("Moneyline", aw_short, hm_short, mm_a, mb_a),
            ]:
                m_h, b_h = 100 - m_a, 100 - b_a
                diff = m_a - b_a
                gap = abs(diff)
                lean_side = side_a_lbl if diff > 0 else (side_h_lbl if diff < 0 else "Even")
                tag = f"🔥 {gap}% GAP → {lean_side}" if gap >= 15 else (f"⚡ {gap}% Lean → {lean_side}" if gap >= 8 else f"{gap}% Gap")

                st.markdown(f"""
                <div style="margin:6px 0 10px 0; font-size:0.84rem;">
                    <div style="display:flex; justify-content:space-between; flex-wrap:wrap; gap:6px;">
                        <span><b>{label}:</b> {side_a_lbl} {m_a}% Handle / {b_a}% Bets</span>
                        <span>{side_h_lbl} {m_h}% Handle / {b_h}% Bets &nbsp;|&nbsp; <b>{tag}</b></span>
                    </div>
                    <div style="width:100%; height:10px; background:#1E293B; border-radius:99px; overflow:hidden; display:flex; margin-top:4px;">
                        <div style="background:#38BDF8; height:100%; width:{m_a}%"></div>
                        <div style="background:#818CF8; height:100%; width:{m_h}%"></div>
                    </div>
                </div>
                """, unsafe_allow_html=True)
        shown += 1

    if shown == 0:
        st.info("No team-sport games loaded yet—tap **⚡ Scan Now** above.")
