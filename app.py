import os, json
import pandas as pd
import streamlit as st
from scanner import run_scan, american_to_prob, save_manual_splits
from props_engine import scan_player_props

st.set_page_config(page_title="OddsOnFavorite", page_icon="💵", layout="centered")

st.markdown("""
<style>
@import url('https://googleapis.com');
html, body, [class*="css"] { font-family: 'Inter', sans-serif; background-color: #090D16; color: #F1F5F9; }
.stApp { background: radial-gradient(circle at top, #111B2E 0%, #090D16 65%); }
.logo-wrap { position: relative; text-align: center; padding: 22px 10px 14px; overflow: hidden; border-radius: 18px;
             background: linear-gradient(145deg, #101726, #0B101B); border: 1px solid rgba(16, 185, 129, 0.35);
             box-shadow: 0 0 28px rgba(16, 185, 129, 0.15); margin-bottom: 14px; }
.brand-title { font-size: 2.1rem; font-weight: 900; letter-spacing: -1px; position: relative; z-index: 2;
               background: linear-gradient(90deg, #FFFFFF 0%, #10B981 42%, #34D399 58%, #CBD5E1 100%);
               -webkit-background-clip: text; -webkit-text-fill-color: transparent; }
.brand-sub { font-size: 0.72rem; letter-spacing: 2.5px; color: #94A3B8; font-weight: 700; position: relative; z-index: 2; }
.bill { position: absolute; z-index: 1; font-size: 0.75rem; font-weight: 800; color: #A7F3D0;
        background: linear-gradient(135deg, #065F46, #047857); border: 1px solid #34D399;
        border-radius: 4px; padding: 2px 6px; box-shadow: 0 0 10px rgba(16,185,129,0.5);
        animation: floatBill 4.5s infinite ease-in-out; opacity: 0; }
.b1 { left: 10%; bottom: 10%; animation-delay: 0s; }
.b2 { left: 26%; bottom: 15%; animation-delay: 1.1s; }
.b3 { right: 24%; bottom: 12%; animation-delay: 0.6s; }
.b4 { right: 8%; bottom: 18%; animation-delay: 1.9s; }
.b5 { left: 48%; bottom: 8%; animation-delay: 2.5s; }
@keyframes floatBill {
  0%   { transform: translateY(10px) rotate(-12deg) scale(0.8); opacity: 0; }
  25%  { opacity: 0.92; }
  100% { transform: translateY(-78px) rotate(18deg) scale(1.1); opacity: 0; }
}
.game-card { background: #111827; border-radius: 16px; padding: 14px; margin-bottom: 12px;
             border: 1px solid #1F2937; box-shadow: 0 4px 16px rgba(0,0,0,0.4); }
.card-strong { border-color: #10B981; box-shadow: 0 0 18px rgba(16,185,129,0.2); }
.card-alert  { border-color: #F59E0B; box-shadow: 0 0 18px rgba(245,158,11,0.18); }
.badge-strong { background: rgba(16,185,129,0.18); color: #34D399; border: 1px solid #10B981; padding: 3px 10px; border-radius: 999px; font-size: 0.75rem; font-weight: 800; }
.badge-lean   { background: rgba(56,189,248,0.16); color: #38BDF8; border: 1px solid #0284C7; padding: 3px 10px; border-radius: 999px; font-size: 0.75rem; font-weight: 800; }
.badge-alert  { background: rgba(245,158,11,0.18); color: #FBBF24; border: 1px solid #D97706; padding: 3px 10px; border-radius: 999px; font-size: 0.75rem; font-weight: 800; }
.badge-pass   { background: rgba(148,163,184,0.12); color: #94A3B8; border: 1px solid #334155; padding: 3px 10px; border-radius: 999px; font-size: 0.75rem; font-weight: 700; }
.gap-bar-bg { background: #1E293B; border-radius: 8px; height: 10px; width: 100%; overflow: hidden; margin: 4px 0 8px; }
.gap-bar-fill { background: linear-gradient(90deg, #059669, #34D399); height: 100%; }
</style>
""", unsafe_allow_html=True)

st.markdown("""
<div class="logo-wrap">
  <div class="bill b1">$100</div><div class="bill b2">$100</div><div class="bill b3">$100</div><div class="bill b4">$100</div><div class="bill b5">$100</div>
  <div class="brand-title">OddsOnFavorite</div>
  <div class="brand-sub">SHARP MARKET TERMINAL • LIVE FEED</div>
</div>
""", unsafe_allow_html=True)

guest_pin = st.secrets.get("GUEST_PIN", "2026")
is_owner = (st.query_params.get("access", "") == "owner")

if not is_owner and not st.session_state.get("unlocked", False):
    st.markdown("### 🔐 VIP Guest Access")
    entered = st.text_input("4-Digit Guest PIN", type="password", max_chars=4)
    if st.button("Unlock Terminal", use_container_width=True):
        if entered == str(guest_pin):
            st.session_state["unlocked"] = True
            st.rerun()
        else:
            st.error("Invalid 4-digit PIN.")
    st.stop()

def render_split_bars(split_bundle):
    for idx_lbl, key_lbl in [("#1 VSiN (Circa)", "vsin"), ("#2 Cleatz", "cleatz"), ("#3 DraftKings", "dk")]:
        sp = split_bundle.get(key_lbl, {})
        if sp.get("live"):
            st.markdown(f"🟢 **{idx_lbl}** — {sp['side']}: Bets `{sp['bet_pct']}%` vs Money `{sp['money_pct']}%` (**Gap: `{sp['gap']:+d}%`**)")
            st.markdown(f'<div class="gap-bar-bg"><div class="gap-bar-fill" style="width:{min(100, max(5, sp["money_pct"]))}%"></div></div>', unsafe_allow_html=True)
        else:
            st.markdown(f"🟡 **{idx_lbl}** — *Awaiting live split (use 📋 Smart Paste Splits above if site blocked cloud scan)*")

col1, col2 = st.columns([2, 1])
with col1:
    league_filter = st.selectbox("League", ["ALL", "NFL", "NBA", "NHL", "NCAAB", "NCAAF", "MLB", "UFC", "TENNIS", "GOLF"], label_visibility="collapsed")
with col2:
    if st.button("⚡ Scan Now", use_container_width=True):
        with st.spinner("Scanning live odds, splits & injuries..."):
            run_scan(manual=True)
        st.rerun()

with st.expander("📋 Smart Paste Splits (100% Exact Override for VSiN / Cleatz / DraftKings)"):
    paste_src = st.selectbox("Select Split Source", ["vsin", "cleatz", "dk"], format_func=lambda x: {"vsin": "#1 VSiN (Circa)", "cleatz": "#2 Cleatz", "dk": "#3 DraftKings"}[x])
    raw_paste = st.text_area("Copy & paste any table or text from that split site:", height=110, placeholder="Paste VSiN, Cleatz, or DraftKings splits here...")
    if st.button("Apply & Recalculate Gaps", use_container_width=True):
        matched = save_manual_splits(paste_src, raw_paste)
        run_scan(manual=False)
        st.success(f"Parsed {matched} team split rows and updated all game verdicts!")
        st.rerun()

SLATE_FILE = "data/live_slate.json"
LOG_FILE = "data/results_log.csv"
slate = {"updated_ct": "Ready — Tap Scan Now", "games": []}
if os.path.exists(SLATE_FILE):
    with open(SLATE_FILE, "r") as f:
        slate = json.load(f)

st.caption(f"🕒 Last Scan: **{slate['updated_ct']}** • Auto-scans at **7:00 AM CT** & **1-Hr Pre-Game**")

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
                    for idx_s, lbl_s in enumerate(seg_labels):
                        a_pt = a_ls[idx_s] if idx_s < len(a_ls) else "—"
                        h_pt = h_ls[idx_s] if idx_s < len(h_ls) else "—"
                        lean_s = "LEAN OVER" if g["max_gap"] >= 15 else "LOGGED (ALL SEGMENTS)"
                        st.markdown(f"• **{lbl_s}:** {g['away_abbr']} `{a_pt}` vs {g['home_abbr']} `{h_pt}` — Status: `{lean_s}`")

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
                     


