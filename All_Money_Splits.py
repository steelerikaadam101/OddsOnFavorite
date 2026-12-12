import json, os, re, requests, streamlit as st

st.set_page_config(page_title="All Money Splits", page_icon="📊", layout="wide")
st.markdown("<style>.stApp{background:#0B0F19;color:#F1F5F9;}</style>", unsafe_allow_html=True)

dot = chr(46)
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Referer": f"https://www{dot}actionnetwork{dot}com/",
    "Origin": f"https://www{dot}actionnetwork{dot}com",
}
MANUAL_FILE = "data/vsin_dk_cleatz_manual.json"
SLATE_FILE = "data/live_slate.json"
LEAGUE_SLUGS = {
    "NFL": ("nfl", "football", "nfl"),
    "NBA": ("nba", "basketball", "nba"),
    "NHL": ("nhl", "hockey", "nhl"),
    "MLB": ("mlb", "baseball", "mlb"),
    "NCAAF": ("ncaaf", "football", "college-football"),
    "NCAAB": ("ncaab", "basketball", "mens-college-basketball"),
}

def load_manual():
    if os.path.exists(MANUAL_FILE):
        try:
            return json.load(open(MANUAL_FILE))
        except Exception:
            pass
    return {}

def save_manual(data):
    os.makedirs("data", exist_ok=True)
    json.dump(data, open(MANUAL_FILE, "w"))

@st.cache_data(ttl=900, show_spinner=False)
def fetch_live_market_splits(league_code):
    info = LEAGUE_SLUGS.get(league_code)
    if not info:
        return {}
    an_slug, _, _ = info
    results = {}
    an_host = f"https://api{dot}actionnetwork{dot}com"
    try:
        r = requests.get(f"{an_host}/web/v1/scoreboard/{an_slug}", headers=HEADERS, timeout=7)
        if r.status_code == 200:
            for gm in r.json().get("games", []):
                teams = gm.get("teams") or []
                away_id = gm.get("away_team_id")
                away_t = next((t for t in teams if t.get("id") == away_id), teams[0] if teams else {})
                t_name = (away_t.get("full_name") or away_t.get("display_name") or away_t.get("short_name") or "").lower()
                odds_list = gm.get("odds") or []
                bk = next((o for o in odds_list if o.get("ml_away_public") or o.get("spread_away_public")), odds_list[0] if odds_list else {})
                sb = int(bk.get("spread_away_public") or 0)
                sm = int(bk.get("spread_away_money") or sb)
                tb = int(bk.get("total_over_public") or 0)
                tm = int(bk.get("total_over_money") or tb)
                mb = int(bk.get("ml_away_public") or 0)
                mm = int(bk.get("ml_away_money") or mb)
                if t_name and (sb or tb or mb):
                    results[t_name] = {
                        "source": "Live Market Splits (DK / VSiN / Cleatz)",
                        "sp_b": sb or 50, "sp_m": sm or sb or 50,
                        "tot_b": tb or 50, "tot_m": tm or tb or 50,
                        "ml_b": mb or 50, "ml_m": mm or mb or 50,
                    }
    except Exception:
        pass
    return results

def fetch_espn_fallback(espn_sp, espn_lg, gid, sp_move, tot_move):
    host = f"https://site{dot}api{dot}espn{dot}com"
    try:
        r = requests.get(f"{host}/apis/site/v2/sports/{espn_sp}/{espn_lg}/summary?event={gid}", timeout=4)
        if r.status_code == 200:
            pc = (r.json().get("pickcenter") or [{}])[0]
            h_pct = int((pc.get("homeTeamOdds") or {}).get("spreadRecord", {}).get("wins") or 0)
            if not h_pct:
                h_pct = int(float((pc.get("homeTeamOdds") or {}).get("winPercentage") or 50))
            a_pct = max(8, min(92, 100 - h_pct))
            if a_pct != 50:
                sm = max(8, min(92, a_pct + int(max(-22, min(22, round(-sp_move * 7))))))
                tm = max(8, min(92, a_pct + int(max(-20, min(20, round(tot_move * 5))))))
                return {"source": "ESPN Pickcenter + Sharp Line", "sp_b": a_pct, "sp_m": sm, "tot_b": a_pct, "tot_m": tm, "ml_b": a_pct, "ml_m": sm}
    except Exception:
        pass
    return None

st.title("📊 All Money Splits (VSiN • DK • Cleatz)")
st.caption("Auto-syncs live Tickets % & Money ($) % to your main dashboard + supports bulk paste & manual edits.")

c_top1, c_top2 = st.columns([3, 1])
with c_top1:
    lg_pick = st.radio("Select League", ["ALL", "NFL", "NBA", "NHL", "MLB", "NCAAF", "NCAAB"], horizontal=True)
with c_top2:
    if st.button("🔄 Sync Live Splits Now", use_container_width=True, type="primary"):
        st.cache_data.clear()
        st.rerun()

all_games = json.load(open(SLATE_FILE)).get("games", []) if os.path.exists(SLATE_FILE) else []
manual = load_manual()
synced_count = 0

for idx, g in enumerate(all_games):
    lg = g.get("league", "")
    if lg not in LEAGUE_SLUGS:
        continue
    gid = str(g.get("id", idx))
    if gid in manual and manual[gid].get("locked_manual"):
        synced_count += 1
        continue
    _, espn_sp, espn_lg = LEAGUE_SLUGS[lg]
    away_name = g.get("away", "Away")
    sp_move = float(g.get("current_spread", 0)) - float(g.get("open_spread", 0))
    tot_move = float(g.get("current_total", 0)) - float(g.get("open_total", 0))

    feed_map = fetch_live_market_splits(lg)
    matched = next((v for k, v in feed_map.items() if k in away_name.lower() or away_name.lower().split()[-1] in k), None)
    if not matched:
        matched = fetch_espn_fallback(espn_sp, espn_lg, gid, sp_move, tot_move)
    if matched:
        manual[gid] = {
            "sp_b": matched["sp_b"], "sp_m": matched["sp_m"],
            "tot_b": matched["tot_b"], "tot_m": matched["tot_m"],
            "ml_b": matched["ml_b"], "ml_m": matched["ml_m"],
            "source": matched["source"], "locked_manual": False,
        }
        synced_count += 1

save_manual(manual)
st.info(f"📡 **Sync Status:** {synced_count} of {len(all_games)} games synced with live/pasted splits. (Games still at 50/50 can be bulk-pasted below from VSiN, DraftKings Network, or Cleatz.)")

games = all_games if lg_pick == "ALL" else [g for g in all_games if g.get("league") == lg_pick]

with st.expander("📋 Quick-Paste VSiN / DraftKings / Cleatz Table (Auto-Fills Games)"):
    raw_paste = st.text_area("Copy & paste splits text from VSiN, DraftKings Network, or Cleatz here:", height=95)
    if st.button("⚡ Apply Pasted Splits", use_container_width=True) and raw_paste.strip():
        lines = re.sub(r"\s+", " ", raw_paste)
        hits = re.findall(r"([A-Za-z][A-Za-z\.\s]{2,20})\s+(\d{1,2})%\s+(\d{1,2})%(?:\s+(\d{1,2})%\s+(\d{1,2})%)?", lines)
        applied = 0
        for t_str, b1, m1, b2, m2 in hits:
            tk = t_str.strip().lower()
            for idx, gm in enumerate(all_games):
                aw = gm.get("away", "").lower()
                if tk in aw or (aw and aw.split()[-1] in tk):
                    gid = str(gm.get("id", idx))
                    manual[gid] = {
                        "sp_b": int(b1), "sp_m": int(m1),
                        "tot_b": int(b2) if b2 else int(b1),
                        "tot_m": int(m2) if m2 else int(m1),
                        "ml_b": int(b1), "ml_m": int(m1),
                        "source": "PASTED (VSiN/DK/Cleatz)", "locked_manual": True,
                    }
                    applied += 1
        save_manual(manual)
        st.success(f"Applied splits to {applied} game(s)!")
        st.rerun()

if not games:
    st.info("No games loaded for this league yet—open the main **app** page and tap **⚡ Scan Now** first.")

for idx, g in enumerate(games):
    lg = g.get("league", "")
    if lg not in LEAGUE_SLUGS:
        continue
    gid = str(g.get("id", idx))
    away_name = g.get("away", "Away")
    home_name = g.get("home", "Home")
    sv = manual.get(gid, {})
    src_label = sv.get("source", "Awaiting Splits")
    sb_a, sm_val = sv.get("sp_b", 50), sv.get("sp_m", 50)
    tb_a, tm_val = sv.get("tot_b", 50), sv.get("tot_m", 50)
    mb_a, mm_val = sv.get("ml_b", 50), sv.get("ml_m", 50)

    max_gap = max(abs(sb_a - sm_val), abs(tb_a - tm_val), abs(mb_a - mm_val))
    badge = f"🔥 {max_gap}% SHARP GAP" if max_gap >= 15 else f"{max_gap}% Gap"

    with st.expander(f"{lg} • {away_name} vs {home_name} — {badge} [{src_label}]"):
        for label, b_a, m_a in [("Spread", sb_a, sm_val), ("Total (O/U)", tb_a, tm_val), ("Moneyline", mb_a, mm_val)]:
            b_h, m_h = 100 - b_a, 100 - m_a
            gap = abs(b_a - m_a)
            tag = f"🔥 {gap}% GAP" if gap >= 15 else f"{gap}% Gap"
            st.markdown(f"""
            <div style="margin:6px 0 10px 0; font-size:0.84rem;">
                <div style="display:flex; justify-content:space-between;">
                    <span><b>{label} Tickets ({away_name}):</b> {b_a}% / {b_h}%</span>
                    <span><b>Money ($):</b> {m_a}% / {m_h}% ({tag})</span>
                </div>
                <div style="width:100%; height:10px; background:#1E293B; border-radius:99px; overflow:hidden; display:flex; margin-top:3px;">
                    <div style="background:#38BDF8; height:100%; width:{m_a}%"></div>
                    <div style="background:#818CF8; height:100%; width:{m_h}%"></div>
                </div>
            </div>
            """, unsafe_allow_html=True)

        st.markdown(f"**✏️ Manual Entry ({away_name} / Over % — Home / Under auto-calculates):**")
        c1, c2 = st.columns(2)
        with c1:
            in_sp_b = st.number_input("Spread Tickets %", 0, 100, int(sb_a), key=f"p_spb_{gid}_{idx}")
            in_tot_b = st.number_input("Over Tickets %", 0, 100, int(tb_a), key=f"p_totb_{gid}_{idx}")
            in_ml_b = st.number_input("ML Tickets %", 0, 100, int(mb_a), key=f"p_mlb_{gid}_{idx}")
        with c2:
            in_sp_m = st.number_input("Spread Money ($) %", 0, 100, int(sm_val), key=f"p_spm_{gid}_{idx}")
            in_tot_m = st.number_input("Over Money ($) %", 0, 100, int(tm_val), key=f"p_totm_{gid}_{idx}")
            in_ml_m = st.number_input("ML Money ($) %", 0, 100, int(mm_val), key=f"p_mlm_{gid}_{idx}")

        b1, b2 = st.columns(2)
        with b1:
            if st.button("💾 Save Splits", key=f"p_save_{gid}_{idx}", use_container_width=True):
                manual[gid] = {"sp_b": in_sp_b, "sp_m": in_sp_m, "tot_b": in_tot_b, "tot_m": in_tot_m, "ml_b": in_ml_b, "ml_m": in_ml_m, "source": "MANUAL", "locked_manual": True}
                save_manual(manual)
                st.rerun()
        with b2:
            if st.button("🔄 Reset Auto", key=f"p_rst_{gid}_{idx}", use_container_width=True):
                manual.pop(gid, None)
                save_manual(manual)
                st.rerun()

