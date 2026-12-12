import os
import json
from datetime import datetime
import pytz
import pandas as pd
import streamlit as st
from scanner import run_scan, scan_player_props, american_to_prob, LOG_FILE

st.set_page_config(page_title="OddsOnFavorite", page_icon="⚡", layout="wide")

st.markdown("""
<style>
    .stApp { background-color: #0B0F19; color: #F1F5F9; }
    .block-container { padding-top: 1rem; padding-bottom: 3rem; max-width: 900px; }
    .game-card {
        background: #131A2A; border: 1px solid #1E293B; border-radius: 14px;
        padding: 14px 16px; margin-bottom: 10px;
    }
    .card-strong { border-left: 5px solid #10B981 !important; }
    .card-alert { border-left: 5px solid #F59E0B !important; }
    .badge-strong { background: rgba(16,185,129,0.18); color: #34D399; padding: 3px 9px; border-radius: 99px; font-weight: 700; font-size: 0.75rem; }
    .badge-lean { background: rgba(56,189,248,0.18); color: #38BDF8; padding: 3px 9px; border-radius: 99px; font-weight: 700; font-size: 0.75rem; }
    .badge-alert { background: rgba(245,158,11,0.18); color: #FBBF24; padding: 3px 9px; border-radius: 99px; font-weight: 700; font-size: 0.75rem; }
    .badge-pass { background: rgba(148,163,184,0.15); color: #94A3B8; padding: 3px 9px; border-radius: 99px; font-weight: 700; font-size: 0.75rem; }
    .split-wrap { margin: 6px 0 10px 0; font-size: 0.82rem; }
    .bar-bg { width: 100%; height: 10px; background: #1E293B; border-radius: 99px; overflow: hidden; display: flex; margin-top: 3px; }
    .bar-away { background: #38BDF8; height: 100%; }
    .bar-home { background: #818CF8; height: 100%; }
    code { color: #38BDF8 !important; background: #0B111E !important; }
</style>
""", unsafe_allow_html=True)

CT = pytz.timezone("America/Chicago")
SLATE_FILE = "data/live_slate.json"

def load_slate():
    if os.path.exists(SLATE_FILE):
        with open(SLATE_FILE, "r") as f:
            return json.load(f)
    return {"updated_ct": "Never", "games": [], "counts": {}}

def render_split_bars(splits_dict):
    if not splits_dict or not splits_dict.get("available"):
        st.caption("📊 Public Betting % vs. Handle %: Tracking live line movement (public % feed pending).")
        return
    src = splits_dict.get("source", "Live Splits")
    st.caption(f"📊 **Public Bets vs. Sharp Money ({src})**")
    for label, b_key, m_key in [("Spread", "spread_bets", "spread_money"), ("Total (O/U)", "total_bets", "total_money"), ("Moneyline", "ml_bets", "ml_money")]:
        b = splits_dict.get(b_key, [50, 50])
        m = splits_dict.get(m_key, [50, 50])
        gap = max(abs(b[0] - m[0]), abs(b[1] - m[1]))
        tag = f"🔥 {gap}% GAP" if gap >= 15 else f"{gap}% Gap"
        st.markdown(f"""
        <div class="split-wrap">
            <div style="display:flex; justify-content:space-between;">
                <span><b>{label} Tickets:</b> {b[0]}% / {b[1]}%</span>
                <span><b>Handle ($):</b> {m[0]}% / {m[1]}% ({tag})</span>
            </div>
            <div class="bar-bg"><div class="bar-away" style="width:{m[0]}%"></div><div class="bar-home" style="width:{m[1]}%"></div></div>
        </div>
        """, unsafe_allow_html=True)

slate = load_slate()

h1, h2 = st.columns([3, 1])
with h1:
    st.title("⚡ OddsOnFavorite")
    st.caption(f"100% Full-Slate Engine (Threshold = OFF) • Last Scan: **{slate.get('updated_ct', 'Never')}**")
if "slate_cache" not in st.session_state:
    saved = load_slate()
    if saved.get("games"):
        st.session_state["slate_cache"] = saved
    else:
        with st.spinner("Loading live slate..."):
            st.session_state["slate_cache"] = run_scan()

slate = st.session_state["slate_cache"]

h1, h2 = st.columns([3, 1])
with h1:
    st.title("⚡ OddsOnFavorite")
    st.caption(f"100% Full-Slate Engine (Threshold = OFF) • Last Scan: **{slate.get('updated_ct', 'Never')}**")
with h2:
    st.write("")
    if st.button("⚡ Scan Now", use_container_width=True, type="primary"):
        with st.spinner("Scanning live odds, injuries, goalies & splits..."):
            st.session_state["slate_cache"] = run_scan()
        st.rerun()
              slate = run_scan()
with h2:
    st.write("")
    if st.button("⚡ Scan Now", use_container_width=True, type="primary"):
        with st.spinner("Scanning live odds, injuries, goalies & splits..."):
            st.session_state["slate_cache"] = run_scan()
        st.rerun()


tab_games, tab_props, tab_parlays, tab_tracker = st.tabs(["⚡ Games", "🎯 Props (80%+)", "🎰 Parlays", "📊 Tracker"])

with tab_games:
    only_top = st.toggle("🔥 Show Top Plays & Alerts Only", value=False)
    games = slate.get("games", [])
    if league_filter != "ALL":
        games = [g for g in games if g["league"] == league_filter]
    if only_top:
        games = [g for g in games if g["spread_verdict"] in ("STRONG PLAY", "LEAN", "ALERT / WAIT")]

    if not games:
        st.info("No games loaded for this filter yet. Tap **⚡ Scan Now** above to pull today's live slate.")
    for g in games:
        v = g["spread_verdict"]
        lg = g["league"]
        is_ufc = (lg == "UFC")
        is_tennis = (lg == "TENNIS")
        is_golf = (lg == "GOLF")

        card_cls = "card-strong" if v == "STRONG PLAY" else ("card-alert" if "ALERT" in v else "")
        badge_cls = "badge-strong" if v == "STRONG PLAY" else ("badge-lean" if v == "LEAN" else ("badge-alert" if "ALERT" in v else "badge-pass"))
        lock_txt = " • ⏰ 1-HR LOCKED" if g.get("locked_1hr") else ""
        o_sp, c_sp = g.get("open_spread", g["current_spread"]), g["current_spread"]
        o_tot, c_tot = g.get("open_total", g["current_total"]), g["current_total"]
        o_ml_a, c_ml_a = g.get("open_ml_away", g["ml_away"]), g["ml_away"]
        o_ml_h, c_ml_h = g.get("open_ml_home", g["ml_home"]), g["ml_home"]

        if is_golf:
            odds_strip = (
                f"⛳ <b>Outright Favorite:</b> Open <code>{o_ml_h:+d}</code> → Now <code>{c_ml_h:+d}</code> &nbsp;|&nbsp; "
                f"<b>Markets:</b> <code>Top-5 / Top-10 / Top-20 / H2H</code>"
            )
            sep_word = "•"
        elif is_ufc:
            odds_strip = (
                f"🥊 <b>{g['away_abbr']} ML:</b> Open <code>{o_ml_a:+d}</code> → Now <code>{c_ml_a:+d}</code> &nbsp;|&nbsp; "
                f"<b>{g['home_abbr']} ML:</b> Open <code>{o_ml_h:+d}</code> → Now <code>{c_ml_h:+d}</code> &nbsp;|&nbsp; "
                f"<b>Total Rounds:</b> Open <code>{o_tot}</code> → Now <code>{c_tot} Rds</code>"
            )
            sep_word = "vs"
        elif is_tennis:
            odds_strip = (
                f"🎾 <b>{g['away_abbr']} ML:</b> Open <code>{o_ml_a:+d}</code> → Now <code>{c_ml_a:+d}</code> &nbsp;|&nbsp; "
                f"<b>{g['home_abbr']} ML:</b> Open <code>{o_ml_h:+d}</code> → Now <code>{c_ml_h:+d}</code> &nbsp;|&nbsp; "
                f"<b>Games:</b> <code>{c_sp}</code> | O/U <code>{c_tot}</code>"
            )
            sep_word = "vs"
        else:
            odds_strip = (
                f"📊 <b>Spread:</b> Open <code>{o_sp}</code> → Now <code>{c_sp}</code> &nbsp;|&nbsp; "
                f"<b>Total:</b> Open <code>{o_tot}</code> → Now <code>{c_tot}</code> &nbsp;|&nbsp; "
                f"<b>Home ML:</b> Open <code>{o_ml_h:+d}</code> → Now <code>{c_ml_h:+d}</code>"
            )
            sep_word = "@"

        st.markdown(f"""
        <div class="game-card {card_cls}">
          <div style="display:flex; justify-content:space-between; align-items:center;">
            <span style="font-size:0.75rem; color:#94A3B8; font-weight:700;">{lg} • {g['start_ct']}{lock_txt}</span>
            <span class="{badge_cls}">{v} • {g['hit_prob']}%</span>
          </div>
          <div style="font-size:1.05rem; font-weight:800; margin:6px 0 2px;">
            {g['away']} ({g.get('away_record','')}) {sep_word} {g['home']} ({g.get('home_record','')})
          </div>
          <div style="font-size:0.76rem; color:#38BDF8; margin-bottom:4px;">
            🏟️ {g['matchup_tag']} • {g['weather']['tag']}
          </div>
          <div style="font-size:0.78rem; color:#E2E8F0; background:#0B111E; padding:6px 8px; border-radius:8px;">
            {odds_strip}
          </div>
        </div>
        """, unsafe_allow_html=True)

        if is_golf:
            with st.expander(f"Open {g['away']} Tournament Hub (Leaderboard, Outright, Top-10 & H2H)"):
                g1, g2, g3 = st.tabs(["⛳ Live Leaderboard", "🏆 Outright & Top-10", "🥊 H2H Matchups"])
                with g1:
                    lb = g.get("golf_leaderboard", [])
                    if lb:
                        for row_g in lb:
                            st.markdown(f"• **#{row_g['rank']} {row_g['name']}** — Score: `{row_g['score']}`")
                    else:
                        st.info("Tournament leaderboard updates automatically once tee times begin.")
                with g2:
                    st.write(f"**Verdict:** {g['spread_verdict']} ({g['hit_prob']}% Est. Hit Prob)")
                    st.write(f"**Tournament Leader Outright:** Open `{o_ml_h:+d}` → Now `{c_ml_h:+d}` ({american_to_prob(c_ml_h)}% Implied)")
                    st.write(g["spread_reason"])
                    render_split_bars(g.get("ml_splits", g.get("splits", {})))
                with g3:
                    st.markdown("**PGA Head-to-Head & Make/Miss Cut Silo:** Active (Threshold = OFF)")
                    st.caption("All PGA tournament matchups and outrights are logged automatically.")
        elif is_ufc:
            with st.expander(f"Open {g['away']} vs {g['home']} Fight Breakdown (Moneyline, Rounds & Method)"):
                u1, u2, u3, u4 = st.tabs(["🥊 Moneyline", "⏱️ Total Rounds", "🏆 Method of Victory", "📊 Round-by-Round"])
                with u1:
                    st.write(f"**Verdict:** {g['spread_verdict']} ({g['hit_prob']}% Est. Hit Prob)")
                    st.write(f"**{g['away']}:** Open `{o_ml_a:+d}` → Now `{c_ml_a:+d}` ({american_to_prob(c_ml_a)}% Implied)")
                    st.write(f"**{g['home']}:** Open `{o_ml_h:+d}` → Now `{c_ml_h:+d}` ({american_to_prob(c_ml_h)}% Implied)")
                    st.write(g["spread_reason"])
                    render_split_bars(g.get("ml_splits", g.get("splits", {})))
                with u2:
                    st.write(f"**Verdict:** {g['total_verdict']} • **Rounds Line:** Open `{o_tot}` → Now `{c_tot} Rounds`")
                    st.write(g["total_reason"])
                    render_split_bars(g.get("total_splits", g.get("splits", {})))
                with u3:
                    fav_name = g["home"] if c_ml_h < c_ml_a else g["away"]
                    st.markdown(f"**Favored Side:** `{fav_name}` • **Bout Format:** `{g['matchup_tag']}`")
                    st.markdown("• **Inside the Distance (KO/TKO or Sub):** Tracked when Round Total leans **Under**")
                    st.markdown("• **Goes the Distance (Decision):** Tracked when Round Total leans **Over**")
                with u4:
                    num_rds = 5 if "5-ROUND" in g["matchup_tag"] else 3
                    for r_num in range(1, num_rds + 1):
                        st.markdown(f"• **Round {r_num}:** Scheduled 5:00 — Status: `LOGGED (ALL ROUNDS)`")
        elif is_tennis:
            with st.expander(f"Open {g['away']} vs {g['home']} Match Breakdown (ML, Games & Sets)"):
                t1, t2, t3 = st.tabs(["🎾 Match Moneyline", "🔢 Game Spread & O/U", "📊 Set-by-Set"])
                with t1:
                    st.write(f"**Verdict:** {g['spread_verdict']} ({g['hit_prob']}% Est. Hit Prob)")
                    st.write(f"**{g['away']}:** Open `{o_ml_a:+d}` → Now `{c_ml_a:+d}` ({american_to_prob(c_ml_a)}% Implied)")
                    st.write(f"**{g['home']}:** Open `{o_ml_h:+d}` → Now `{c_ml_h:+d}` ({american_to_prob(c_ml_h)}% Implied)")
                    render_split_bars(g.get("ml_splits", g.get("splits", {})))
                with t2:
                    st.write(f"**Game Spread:** Open `{o_sp}` → Now `{c_sp}` | **Total Games:** Open `{o_tot}` → Now `{c_tot}`")
                    render_split_bars(g.get("splits", {}))
                with t3:
                    a_ls = g.get("away_linescores", [])
                    h_ls = g.get("home_linescores", [])
                    for s_i in range(1, 4):
                        ap = a_ls[s_i - 1] if (s_i - 1) < len(a_ls) else "—"
                        hp = h_ls[s_i - 1] if (s_i - 1) < len(h_ls) else "—"
                        st.markdown(f"• **Set {s_i}:** {g['away_abbr']} `{ap}` vs {g['home_abbr']} `{hp}`")

        else:
            with st.expander(f"Open {g['away_abbr']} vs {g['home_abbr']} Breakdown (1→2→3 Gaps, Quarters & Injuries)"):
                m1, m2, m3, m4 = st.tabs(["Spread", "Total", "Moneyline", "⏱️ Quarters / Periods"])
                with m1:
                    st.write(f"**Verdict:** {g['spread_verdict']} ({g['hit_prob']}% Est. Hit Prob) • **Open:** `{o_sp}` → **Current:** `{c_sp}`")
                    st.write(g["spread_reason"])
                    render_split_bars(g.get("splits", {}))
                with m2:
                    st.write(f"**Verdict:** {g['total_verdict']} • **Open:** `{o_tot}` → **Current:** `{c_tot}`")
                    st.write(g["total_reason"])
                    render_split_bars(g.get("total_splits", g.get("splits", {})))
                with m3:
                    st.write(f"**Verdict:** {g['ml_verdict']} • **Away ML:** `{o_ml_a:+d}` → `{c_ml_a:+d}` | **Home ML:** `{o_ml_h:+d}` → `{c_ml_h:+d}`")
                    st.write(g["ml_reason"])
                    render_split_bars(g.get("ml_splits", g.get("splits", {})))
                with m4:
                    seg_labels = ["1P", "2P", "3P"] if lg == "NHL" else ([f"Inn {i}" for i in range(1, 10)] if lg == "MLB" else ["1Q", "2Q", "3Q", "4Q"])
                    tot_val = float(c_tot or 0)
                    sp_val = float(c_sp or 0)
                    div_n = 3.0 if lg == "NHL" else (9.0 if lg == "MLB" else 4.0)
                    st.markdown(f"**Projected Per-Segment Fair Line:** `{round(tot_val / div_n, 1)}` Total | `{round(sp_val / div_n, 1):+.1f}` Spread")
                    a_ls = g.get("away_linescores", [])
                    h_ls = g.get("home_linescores", [])
                    for idx_s, lbl_s in enumerate(seg_labels):
                        a_pt = a_ls[idx_s] if idx_s < len(a_ls) else "—"
                        h_pt = h_ls[idx_s] if idx_s < len(h_ls) else "—"
                        lean_s = "LEAN OVER" if g["max_gap"] >= 15 else "LOGGED (ALL SEGMENTS)"
                        st.markdown(f"• **{lbl_s}:** {g['away_abbr']} `{a_pt}` vs {g['home_abbr']} `{h_pt}` — Status: `{lean_s}`")

                if g.get("goalies"):
                    gl = g["goalies"]
                    st.info(f"🥅 **NHL Starting Goalies:** {g['away_abbr']} ({gl['away_status']}) vs {g['home_abbr']} ({gl['home_status']})")
                if g.get("injuries"):
                    st.warning("⚠️ **Injuries:** " + " | ".join([f"{i['team']} {i['player']} ({i['pos']}) - {i['status']} [{i['impact']}]" for i in g["injuries"]]))

with tab_props:
    st.subheader("🎯 Player Props & Tap-to-Open Dossiers")
    p_col1, p_col2 = st.columns([2, 1])
    with p_col1:
        pos_filter = st.selectbox("Position Group", ["ALL", "QB", "RB", "WR", "TE", "PG/SG", "SF/PF", "C", "NHL Skaters", "NHL Goalies", "MLB Hitters", "MLB Pitchers"])
    with p_col2:
        if st.button("🎯 Scan Props", use_container_width=True):
            with st.spinner("Pulling player props & positions..."):
                scan_player_props(slate.get("games", []))
            st.rerun()

    only_80 = st.toggle("🔥 Flag 80%–90%+ Hit-Rate Props Only (Display Filter)", value=False)
    st.caption("100% of player props across all positions & leagues are logged in the background (Threshold = OFF).")

    PROPS_FILE = "data/live_props.json"
    props_data = {"props": []}
    if os.path.exists(PROPS_FILE):
        with open(PROPS_FILE, "r") as f:
            props_data = json.load(f)

    p_list = props_data.get("props", [])
    if league_filter != "ALL":
        p_list = [p for p in p_list if p["league"] == league_filter]
    if pos_filter != "ALL":
        p_list = [p for p in p_list if p["pos_group"] == pos_filter]
    if only_80:
        p_list = [p for p in p_list if p["hit_prob"] >= 80.0]

    if not p_list:
        st.info("Tap **🎯 Scan Props** above when games are active on today's slate to load live player props & dossiers.")
    for idx, p in enumerate(p_list[:50]):
        fire_tag = "🔥 80%+ SIGNAL • " if p["hit_prob"] >= 80.0 else ""
        with st.expander(f"{fire_tag}{p['player']} ({p['raw_pos']} • {p['league']}) — {p['side']} {p['line']} {p['stat_type']} ({p['odds']:+d}) | 🎯 {p['hit_prob']}%"):
            st.markdown(f"**Matchup:** {p['matchup']} (`{p['matchup_tag']}` • `{p['weather']}`)")
            st.markdown(f"**Rolling Form:** `L3: {p['l3']}` | `L5: {p['l5']}` | `L10: {p['l10']}`")
            st.markdown(f"**Head-to-Head & Splits:** {p['h2h_note']} • {p['venue_note']}")
            st.caption(f"Best Line: {p['book']} ({p['odds']:+d}) • Logged automatically to {p['league']} → {p['pos_group']} → {p['stat_type']} silo.")

with tab_parlays:
    st.subheader("🎰 Smart Parlays & Hit Probability Calculator")
    num_legs = st.radio("Number of Legs", [2, 3], horizontal=True)
    probs = []
    for i in range(1, num_legs + 1):
        c_a, c_b = st.columns([2, 1])
        with c_a:
            st.text_input(f"Leg {i} Pick", placeholder="e.g., Spurs ML or WR Over 68.5 Yds", key=f"leg_txt_{i}")
        with c_b:
            odds_val = st.number_input(f"Leg {i} Odds", value=-110, step=5, key=f"leg_odds_{i}")
            probs.append(american_to_prob(odds_val) / 100.0)
    combined_prob = 1.0
    for p in probs:
        combined_prob *= p
    combined_pct = round(combined_prob * 100, 1)
    fair_american = int(round(-100 * combined_prob / (1 - combined_prob))) if combined_prob >= 0.5 else int(round(100 * (1 - combined_prob) / combined_prob))
    st.success(f"🎯 **Combined Ticket Hit Probability: {combined_pct}%** • True Fair Odds: **{fair_american:+d}**")

with tab_tracker:
    st.subheader("📊 Full-Slate Model Tracker (Threshold = OFF)")
    win_window = st.radio("Streak Window", ["Last 3 (L3)", "Last 5 (L5)", "Last 10 (L10)", "All-Time"], horizontal=True)
    if os.path.exists(LOG_FILE):
        df = pd.read_csv(LOG_FILE)
        graded = df[df["graded"] == True]
        st.metric("Total Games Logged (100% Slate)", len(df), f"{len(graded)} Graded Final")
        if not graded.empty:
            st.dataframe(graded[["date", "league", "matchup", "max_gap", "spread_result", "total_result", "ml_result"]], use_container_width=True)
        st.download_button("📥 Export Full Tracker (CSV)", df.to_csv(index=False), "OddsOnFavorite_Tracker.csv", "text/csv", use_container_width=True)
    else:
        st.info("Your full-slate tracker will appear automatically right after your first scan!")




                        


