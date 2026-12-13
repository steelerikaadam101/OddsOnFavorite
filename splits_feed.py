import json
import os
import re
import time
import requests
import streamlit as st

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
MANUAL_FILE = "data/vsin_dk_cleatz_manual.json"
SLATE_FILE = "data/live_slate.json"
_FEED_CACHE = {}

LEAGUE_SLUGS = {
    "NFL": "nfl",
    "NBA": "nba",
    "NHL": "nhl",
    "MLB": "mlb",
    "NCAAF": "ncaaf",
    "NCAAB": "ncaab",
}

CITY_ALIASES = {
    "was": "washington", "wsh": "washington", "cha": "charlotte", "lal": "los angeles lakers",
    "lac": "los angeles clippers", "nyk": "new york knicks", "bkn": "brooklyn", "gsw": "golden state",
    "gs": "golden state", "sas": "san antonio", "sa": "san antonio", "nop": "new orleans",
    "no": "new orleans", "okc": "oklahoma city", "phx": "phoenix", "por": "portland",
    "uta": "utah", "min": "minnesota", "den": "denver", "dal": "dallas", "hou": "houston",
    "mem": "memphis", "sac": "sacramento", "ind": "indiana", "mil": "milwaukee", "cle": "cleveland",
    "det": "detroit", "chi": "chicago", "atl": "atlanta", "mia": "miami", "orl": "orlando",
    "phi": "philadelphia", "bos": "boston", "tor": "toronto", "tb": "tampa bay", "gb": "green bay",
    "kc": "kansas city", "sf": "san francisco", "lv": "las vegas", "ne": "new england",
    "nyg": "new york giants", "nyj": "new york jets", "lar": "los angeles rams", "jac": "jacksonville",
    "jax": "jacksonville", "sd": "san diego", "stl": "st. louis", "njd": "new jersey",
    "nj": "new jersey", "nyi": "new york islanders", "nyr": "new york rangers", "cbj": "columbus",
    "vgk": "vegas", "wpg": "winnipeg", "cgy": "calgary", "edm": "edmonton", "van": "vancouver",
    "mtl": "montreal", "ott": "ottawa", "fla": "florida", "car": "carolina", "pit": "pittsburgh",
    "nsh": "nashville", "ari": "arizona", "col": "colorado", "sea": "seattle", "ana": "anaheim",
    "sjs": "san jose", "sj": "san jose", "buf": "buffalo",
}

def safe_int(val, default=50):
    try:
        if val is None:
            return default
        cleaned = str(val).replace("%", "").strip()
        if cleaned == "":
            return default
        return max(0, min(100, int(round(float(cleaned)))))
    except Exception:
        return default

def normalize_team_token(raw_name):
    tk = re.sub(r"^(Moneyline|Spread|Puck Line|Point Spread|Run Line|Total|Selection|Odds|Handle|Bets|Gap)\s+", "", str(raw_name or "").strip(), flags=re.I).strip().lower().replace("’", "'")
    parts = tk.split()
    if parts and parts[0] in CITY_ALIASES:
        tk = f"{CITY_ALIASES[parts[0]]} {' '.join(parts[1:])}".strip()
    return tk

def load_manual():
    if os.path.exists(MANUAL_FILE):
        try:
            with open(MANUAL_FILE, "r") as f:
                data = json.load(f)
                return data if isinstance(data, dict) else {}
        except Exception:
            pass
    return {}

def save_manual(data):
    os.makedirs("data", exist_ok=True)
    with open(MANUAL_FILE, "w") as f:
        json.dump(data, f, indent=2)

def pull_vsin_dk_cleatz(league_code, force_refresh=False):
    slug = LEAGUE_SLUGS.get(str(league_code or "").upper())
    if not slug:
        return {}
    now_ts = time.time()
    cached = _FEED_CACHE.get(slug)
    if not force_refresh and cached and (now_ts - cached["ts"]) < 900:
        return cached["data"]

    parsed = {}
    dot = chr(46)
    sources = [
        ("VSiN Splits", f"https://www{dot}vsin{dot}com/{slug}-betting-splits/"),
        ("DraftKings Network", f"https://dknetwork{dot}draftkings{dot}com/{slug}-betting-splits/"),
        ("Cleatz Splits", f"https://cleatz{dot}com/{slug}-public-betting/"),
    ]
    for src_name, url in sources:
        try:
            r = requests.get(url, headers=HEADERS, timeout=6)
            if r.status_code == 200 and "%" in r.text:
                txt = re.sub(r"<[^>]+>", " ", r.text)
                txt = re.sub(r"\s+", " ", txt).replace("\u2212", "-")
                blocks = re.findall(r"([A-Z][a-zA-Z0-9\.'’&\-\s]{2,28}?)\s+(?:[+-]\d{3,4}\s+)?(\d{1,3})%\s+(\d{1,3})%", txt)
                for team_raw, han_pct, bet_pct in blocks:
                    key = normalize_team_token(team_raw)
                    h_val, b_val = safe_int(han_pct, 50), safe_int(bet_pct, 50)
                    if len(key) >= 3 and key not in parsed and (0 < h_val < 100 or 0 < b_val < 100):
                        parsed[key] = {
                            "source": src_name,
                            "sp_m": h_val, "sp_b": b_val,
                            "tot_m": 50, "tot_b": 50,
                            "ml_m": h_val, "ml_b": b_val,
                        }
        except Exception:
            pass

    _FEED_CACHE[slug] = {"ts": now_ts, "data": parsed}
    return parsed

SPLITS_PART1_DONE = True

def match_game_to_feed(away_name, home_name, feed_map):
    if not feed_map:
        return None, True
    aw_norm = str(away_name or "").lower().replace("’", "'").strip()
    hm_norm = str(home_name or "").lower().replace("’", "'").strip()
    aw_last = aw_norm.split()[-1] if aw_norm else ""
    hm_last = hm_norm.split()[-1] if hm_norm else ""

    for k, val in feed_map.items():
        if aw_norm and (k in aw_norm or aw_norm in k):
            return val, True
        if hm_norm and (k in hm_norm or hm_norm in k):
            return val, False

    for k, val in feed_map.items():
        k_last = k.split()[-1] if k else ""
        if len(aw_last) >= 4 and k_last == aw_last:
            return val, True
        if len(hm_last) >= 4 and k_last == hm_last:
            return val, False
    return None, True

def render_splits_feed():
    st.subheader("📊 VSiN • DraftKings • Cleatz — Money & Ticket % (Handle Left • Bets Right)")
    st.caption("Live public Handle ($) % vs. Bets (Tickets) % + manual override synced across your entire tracker.")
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

    manual = load_manual()
    active_lgs = {str(g.get("league") or "").upper() for g in games if isinstance(g, dict)} & set(LEAGUE_SLUGS.keys())
    league_feeds = {lg: pull_vsin_dk_cleatz(lg) for lg in active_lgs}
    shown = 0

    for idx, g in enumerate(games):
        if not isinstance(g, dict):
            continue
        lg = str(g.get("league") or "").upper()
        if lg not in LEAGUE_SLUGS:
            continue
        gid = str(g.get("id", idx))
        away_name = str(g.get("away") or "Away").strip() or "Away"
        home_name = str(g.get("home") or "Home").strip() or "Home"
        aw_short = away_name.split()[-1]
        hm_short = home_name.split()[-1]
        mkey = f"{away_name.lower()}|{home_name.lower()}"

        matched, is_away = match_game_to_feed(away_name, home_name, league_feeds.get(lg, {}))
        if matched:
            src_label = matched.get("source", "Live Feed")
            sm_val = matched["sp_m"] if is_away else (100 - matched["sp_m"])
            sb_a = matched["sp_b"] if is_away else (100 - matched["sp_b"])
            tm_val, tb_a = matched["tot_m"], matched["tot_b"]
            mm_val = matched["ml_m"] if is_away else (100 - matched["ml_m"])
            mb_a = matched["ml_b"] if is_away else (100 - matched["ml_b"])
        else:
            src_label = "Awaiting Splits (50/50)"
            sm_val, sb_a, tm_val, tb_a, mm_val, mb_a = 50, 50, 50, 50, 50, 50

        saved_g = manual.get(gid) or manual.get(mkey)
        if isinstance(saved_g, dict):
            src_label = saved_g.get("source", "SAVED / OVERRIDE")
            sm_val, sb_a = safe_int(saved_g.get("sp_m"), 50), safe_int(saved_g.get("sp_b"), 50)
            tm_val, tb_a = safe_int(saved_g.get("tot_m"), 50), safe_int(saved_g.get("tot_b"), 50)
            mm_val, mb_a = safe_int(saved_g.get("ml_m"), 50), safe_int(saved_g.get("ml_b"), 50)

        max_gap = max(abs(sm_val - sb_a), abs(tm_val - tb_a), abs(mm_val - mb_a))
        badge = f"🔥 {max_gap}% SHARP GAP" if max_gap >= 15 else (f"⚡ {max_gap}% Lean" if max_gap >= 8 else f"{max_gap}% Gap")

        with st.expander(f"{lg} • {away_name} vs {home_name} — {badge} [{src_label}]"):
            for label, side_a_lbl, side_h_lbl, m_a, b_a in [
                ("Spread", aw_short, hm_short, sm_val, sb_a),
                ("Total (O/U)", "Over", "Under", tm_val, tb_a),
                ("Moneyline", aw_short, hm_short, mm_val, mb_a),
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

            st.markdown(f"**✏️ Manual Entry ({away_name} / Over % — Handle Left • Bets Right):**")
            c1, c2 = st.columns(2)
            with c1:
                in_sp_m = st.number_input("Spread Handle ($) %", 0, 100, int(sm_val), key=f"f_spm_{gid}")
                in_tot_m = st.number_input("Over Handle ($) %", 0, 100, int(tm_val), key=f"f_totm_{gid}")
                in_ml_m = st.number_input("ML Handle ($) %", 0, 100, int(mm_val), key=f"f_mlm_{gid}")
            with c2:
                in_sp_b = st.number_input("Spread Bets (Tix) %", 0, 100, int(sb_a), key=f"f_spb_{gid}")
                in_tot_b = st.number_input("Over Bets (Tix) %", 0, 100, int(tb_a), key=f"f_totb_{gid}")
                in_ml_b = st.number_input("ML Bets (Tix) %", 0, 100, int(mb_a), key=f"f_mlb_{gid}")

            b1, b2 = st.columns(2)
            with b1:
                if st.button("💾 Save Splits", key=f"f_save_{gid}", use_container_width=True):
                    entry = {
                        "sp_m": in_sp_m, "sp_b": in_sp_b,
                        "tot_m": in_tot_m, "tot_b": in_tot_b,
                        "ml_m": in_ml_m, "ml_b": in_ml_b,
                        "source": "MANUAL LOCKED", "locked_manual": True,
                    }
                    manual[gid] = entry
                    manual[mkey] = entry
                    save_manual(manual)
                    st.rerun()
            with b2:
                if st.button("🔄 Reset 50/50", key=f"f_rst_{gid}", use_container_width=True):
                    manual.pop(gid, None)
                    manual.pop(mkey, None)
                    save_manual(manual)
                    st.rerun()
        shown += 1

    if shown == 0:
        st.info("No team-sport games loaded yet—tap **⚡ Scan Now** above.")

