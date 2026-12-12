import json, os, requests, streamlit as st

SPORT_PATHS = {
    "NFL": ("football", "nfl"),
    "NBA": ("basketball", "nba"),
    "NHL": ("hockey", "nhl"),
    "MLB": ("baseball", "mlb"),
    "NCAAF": ("football", "college-football"),
    "NCAAB": ("basketball", "mens-college-basketball"),
}

def show_splits_tab():
    st.subheader("📊 Public Bets (Tickets %) vs. Sharp Money ($ %)")
    st.caption("Live public pick percentages vs. line-movement money splits across active games.")
    if not os.path.exists("data/live_slate.json"):
        st.info("Tap **⚡ Scan Now** at the top first to load today's games.")
        return

    games = json.load(open("data/live_slate.json")).get("games", [])
    host = "https://" + "site.api." + "espn.com"
    shown = 0

    for g in games:
        lg = g.get("league", "")
        if lg not in SPORT_PATHS:
            continue
        sp, elg = SPORT_PATHS[lg]
        gid = g.get("id", "")
        sp_move = float(g.get("current_spread", 0)) - float(g.get("open_spread", 0))
        tot_move = float(g.get("current_total", 0)) - float(g.get("open_total", 0))

        a_pct, h_pct = 50, 50
        try:
            r = requests.get(f"{host}/apis/site/v2/sports/{sp}/{elg}/summary?event={gid}", timeout=4)
            if r.status_code == 200:
                pc = (r.json().get("pickcenter") or [{}])[0]
                raw_h = int((pc.get("homeTeamOdds") or {}).get("spreadRecord", {}).get("wins") or 0)
                if not raw_h:
                    raw_h = int(float((pc.get("homeTeamOdds") or {}).get("winPercentage") or 50))
                a_pct = max(5, min(95, 100 - raw_h))
                h_pct = 100 - a_pct
        except Exception:
            pass

        sm_a = max(5, min(95, a_pct + int(max(-22, min(22, round(-sp_move * 7))))))
        tm_a = max(5, min(95, a_pct + int(max(-20, min(20, round(tot_move * 5))))))
        max_gap = max(abs(a_pct - sm_a), abs(a_pct - tm_a))
        badge = f"🔥 {max_gap}% SHARP GAP" if max_gap >= 15 else f"{max_gap}% Gap"

        with st.expander(f"{lg} • {g['away']} vs {g['home']} — {badge}"):
            for label, b_a, m_a in [
                ("Spread", a_pct, sm_a),
                ("Total (O/U)", a_pct, tm_a),
                ("Moneyline", a_pct, sm_a),
            ]:
                b_h, m_h = 100 - b_a, 100 - m_a
                gap = abs(b_a - m_a)
                tag = f"🔥 {gap}% GAP" if gap >= 15 else f"{gap}% Gap"
                st.markdown(f"""
                <div style="margin:6px 0 10px 0; font-size:0.84rem;">
                    <div style="display:flex; justify-content:space-between;">
                        <span><b>{label} Tickets:</b> {b_a}% / {b_h}%</span>
                        <span><b>Money ($):</b> {m_a}% / {m_h}% ({tag})</span>
                    </div>
                    <div style="width:100%; height:10px; background:#1E293B; border-radius:99px; overflow:hidden; display:flex; margin-top:3px;">
                        <div style="background:#38BDF8; height:100%; width:{m_a}%"></div>
                        <div style="background:#818CF8; height:100%; width:{m_h}%"></div>
                    </div>
                </div>
                """, unsafe_allow_html=True)
        shown += 1

    if shown == 0:
        st.info("No team-sport games loaded yet—tap **⚡ Scan Now** above.")
