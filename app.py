import os, json, time
from datetime import datetime, timedelta
import pytz, requests, pandas as pd, streamlit as st

st.set_page_config(page_title="OddsOnFavorite", page_icon="⚡", layout="wide")
CT = pytz.timezone("America/Chicago")
os.makedirs("data", exist_ok=True)
SLATE_FILE, PROPS_FILE, LOG_FILE = "data/live_slate.json", "data/live_props.json", "data/model_tracker.csv"

SPORT_MAP = {
    "NFL": ("americanfootball_nfl", "football", "nfl"),
    "NBA": ("basketball_nba", "basketball", "nba"),
    "NHL": ("icehockey_nhl", "hockey", "nhl"),
    "MLB": ("baseball_mlb", "baseball", "mlb"),
    "NCAAF": ("americanfootball_ncaaf", "football", "college-football"),
    "NCAAB": ("basketball_ncaab", "basketball", "mens-college-basketball"),
    "UFC": ("mma_mixed_martial_arts", "mma", "ufc"),
    "TENNIS": ("tennis_atp_us_open", "tennis", "atp"),
    "GOLF": ("golf_pga_championship_winner", "golf", "pga"),
}

def american_to_prob(odds):
    o = float(odds or -110)
    return round((-o) / (-o + 100.0) * 100.0, 1) if o < 0 else round(100.0 / (o + 100.0) * 100.0, 1)

def fetch_espn(sp, lg):
    evs, seen, now = [], set(), datetime.now(CT)
    host = "https://" + "site.api." + "espn.com"
    for d in range(3):
        ds = (now + timedelta(days=d)).strftime("%Y%m%d")
        try:
            r = requests.get(f"{host}/apis/site/v2/sports/{sp}/{lg}/scoreboard?dates={ds}", timeout=6)
            if r.status_code == 200:
                for e in r.json().get("events", []):
                    if e.get("id") and e["id"] not in seen:
                        seen.add(e["id"]); evs.append(e)
        except Exception:
            pass
    return evs

def run_scan():
    key = st.secrets.get("ODDS_API_KEY", "").strip() if hasattr(st, "secrets") else ""
    now = datetime.now(CT)
    prev = {g.get("id", ""): g for g in (json.load(open(SLATE_FILE)).get("games", []) if os.path.exists(SLATE_FILE) else [])}

    games, host = [], "https://" + "api." + "the-odds-api.com"
    for lg, (okey, esp, elg) in SPORT_MAP.items():
        eevs = fetch_espn(esp, elg)
        revs = []
        if key:
            try:
                r = requests.get(f"{host}/v4/sports/{okey}/odds", params={"apiKey": key, "regions": "us", "markets": "h2h" if lg=="GOLF" else "h2h,spreads,totals", "oddsFormat": "american"}, timeout=8)
                if r.status_code == 200: revs = r.json()
            except Exception:
                pass
        if not revs:
            for e in eevs[:25]:
                comp = (e.get("competitions") or [{}])[0]
                cs = comp.get("competitors") or []
                odds_obj = (comp.get("odds") or [{}])[0]
                sp_val = float(odds_obj.get("spread") or 0.0)
                tot_val = float(odds_obj.get("overUnder") or 0.0)
                ml_h = int((odds_obj.get("homeTeamOdds") or {}).get("moneyLine") or -110)
                ml_a = int((odds_obj.get("awayTeamOdds") or {}).get("moneyLine") or -110)
                if lg == "GOLF":
                    revs.append({"id": e.get("id"), "home_team": e.get("name", "PGA Tour"), "away_team": "PGA Tour", "commence_time": e.get("date", ""), "bookmakers": [{"markets": [{"key": "h2h", "outcomes": [{"name": "PGA Tour", "price": ml_h if ml_h != -110 else 650}]}]}]})
                elif len(cs) >= 2:
                    hc = next((c for c in cs if c.get("homeAway")=="home"), cs[0])
                    ac = next((c for c in cs if c.get("homeAway")=="away"), cs[1])
                    ht = (hc.get("team") or hc.get("athlete") or {}).get("displayName", "Home")
                    at = (ac.get("team") or ac.get("athlete") or {}).get("displayName", "Away")
                    mkts = [
                        {"key": "h2h", "outcomes": [{"name": ht, "price": ml_h}, {"name": at, "price": ml_a}]},
                        {"key": "spreads", "outcomes": [{"name": ht, "point": sp_val}]},
                        {"key": "totals", "outcomes": [{"name": "Over", "point": tot_val}]},
                    ]
                    revs.append({"id": e.get("id"), "home_team": ht, "away_team": at, "commence_time": e.get("date", ""), "bookmakers": [{"markets": mkts}]})

        for ev in revs:
            gid = ev.get("id", f"{lg}_{ev.get('home_team','')}")
            home, away = ev.get("home_team") or "Home", ev.get("away_team") or "Away"
            sp, tot, mlh, mla = 0.0, 0.0, -110, -110
            for m in ((ev.get("bookmakers") or [{}])[0].get("markets") or []):
                if m.get("key") == "h2h":
                    for o in m.get("outcomes") or []:
                        if o.get("name") == home or lg == "GOLF": mlh = int(o.get("price", -110))
                        elif o.get("name") == away: mla = int(o.get("price", -110))
                elif m.get("key") == "spreads":
                    for o in m.get("outcomes") or []:
                        if o.get("name") == home: sp = float(o.get("point", 0.0))
                elif m.get("key") == "totals":
                    for o in m.get("outcomes") or []:
                        if o.get("name") == "Over": tot = float(o.get("point", 0.0))
            old = prev.get(gid, {})
            osp, otot = old.get("open_spread", sp), old.get("open_total", tot)
            fp = max(american_to_prob(mlh), american_to_prob(mla))
            verd = "STRONG PLAY" if (abs(sp-osp)>=2 or abs(tot-otot)>=3) else ("LEAN" if (abs(sp-osp)>=1 or fp>=65) else "PASS")
            st_str = "Upcoming"
            try:
                st_str = datetime.fromisoformat(ev["commence_time"].replace("Z","+00:00")).astimezone(CT).strftime("%a %I:%M %p CT")
            except Exception:
                pass
            games.append({"id": gid, "league": lg, "home": home, "away": away, "start_ct": st_str, "open_spread": osp, "current_spread": sp, "open_total": otot, "current_total": tot, "ml_home": mlh, "ml_away": mla, "verdict": verd, "hit_prob": round(min(85.0, fp + 6.0), 1)})
    payload = {"updated_ct": now.strftime("%b %d • %I:%M %p CT"), "scanned_ts": time.time(), "games": games}
    json.dump(payload, open(SLATE_FILE, "w"))
    if games:
        pd.DataFrame([{"date": now.strftime("%Y-%m-%d"), "league": g["league"], "matchup": f"{g['away']} @ {g['home']}", "verdict": g["verdict"], "hit_prob": g["hit_prob"]} for g in games]).to_csv(LOG_FILE, index=False)
    return payload
st.markdown("<style>.stApp{background:#0B0F19;color:#F1F5F9;}.card{background:#131A2A;border:1px solid #1E293B;border-radius:12px;padding:12px;margin-bottom:8px;}</style>", unsafe_allow_html=True)

saved = st.session_state.get("slate") or (json.load(open(SLATE_FILE)) if os.path.exists(SLATE_FILE) else {})
if not saved.get("games") or (time.time() - saved.get("scanned_ts", 0)) >= 900:
    with st.spinner("Auto-scanning live slate (15-min refresh)..."):
        st.session_state["slate"] = run_scan()
else:
    st.session_state["slate"] = saved

slate = st.session_state["slate"]
st.markdown('<meta http-equiv="refresh" content="900">', unsafe_allow_html=True)

c1, c2 = st.columns([3, 1])
with c1:
    st.title("⚡ OddsOnFavorite")
    st.caption(f"15-Min Auto-Scan Active • Last Scan: **{slate.get('updated_ct', 'Now')}**")
with c2:
    if st.button("⚡ Scan Now", use_container_width=True, type="primary"):
        with st.spinner("Scanning..."):
            st.session_state["slate"] = run_scan()
        st.rerun()

lg_filter = st.radio("League", ["ALL", "NFL", "NBA", "NHL", "MLB", "NCAAF", "NCAAB", "UFC", "TENNIS", "GOLF"], horizontal=True, label_visibility="collapsed")
t_games, t_props, t_parlay, t_track = st.tabs(["⚡ Games", "🎯 Props", "🎰 Parlays", "📊 Tracker"])

with t_games:
    only_top = st.toggle("🔥 Top Plays Only", value=False)
    g_list = [g for g in slate.get("games", []) if (lg_filter == "ALL" or g["league"] == lg_filter)]
    if only_top:
        g_list = [g for g in g_list if g["verdict"] in ("STRONG PLAY", "LEAN")]
    if not g_list:
        st.info("No games scheduled in this window.")
    for g in g_list:
        if g["league"] == "GOLF":
            line_txt = f"⛳ Outright Fav: {g['ml_home']:+d} • Markets: Top-5 / Top-10 / Top-20 / H2H"
        elif g["league"] in ("UFC", "TENNIS"):
            line_txt = f"ML: {g['away']} ({g['ml_away']:+d}) vs {g['home']} ({g['ml_home']:+d}) • O/U: {g['current_total']}"
        else:
            line_txt = f"Spread: Open {g['open_spread']} → {g['current_spread']} | O/U: {g['open_total']} → {g['current_total']} | Home ML: {g['ml_home']:+d}"
        st.markdown(f"<div class='card'><b>{g['league']} • {g['start_ct']}</b> &nbsp;|&nbsp; <span style='color:#34D399;'>{g['verdict']} ({g['hit_prob']}%)</span><br><span style='font-size:1.05rem;font-weight:700;'>{g['away']} vs {g['home']}</span><br><span style='font-size:0.82rem;color:#38BDF8;'>{line_txt}</span></div>", unsafe_allow_html=True)

with t_props:
    st.subheader("🎯 Player Props")
    st.info("Select an active game under Games to view matchup lines, or tap Scan Now to refresh prop feeds.")

with t_parlay:
    st.subheader("🎰 2–3 Leg Parlay Calculator")
    legs = st.radio("Legs", [2, 3], horizontal=True)
    prob = 1.0
    for i in range(1, legs + 1):
        ca, cb = st.columns([2, 1])
        with ca: st.text_input(f"Leg {i}", key=f"p_txt_{i}")
        with cb:
            o = st.number_input(f"Odds {i}", value=-110, step=5, key=f"p_od_{i}")
            prob *= american_to_prob(o) / 100.0
    st.success(f"🎯 Combined Hit Probability: **{round(prob * 100, 1)}%**")

with t_track:
    st.subheader("📊 Full-Slate Tracker (Threshold = OFF)")
    if os.path.exists(LOG_FILE):
        df = pd.read_csv(LOG_FILE)
        st.metric("Total Games Logged", len(df))
        st.dataframe(df, use_container_width=True)
        st.download_button("📥 Export CSV", df.to_csv(index=False), "OddsOnFavorite.csv", "text/csv")

from splits import show_splits_tab
show_splits_tab()

from splits_feed import render_splits_feed
render_splits_feed()

st.page_link("pages/All_Money_Splits.py", label="📊 Open All Money Splits (VSiN • DK • Cleatz)", use_container_width=True)


      







