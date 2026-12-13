import json
import math
import os
import streamlit as st

SLATE_FILE = "data/live_slate.json"
MANUAL_FILE = "data/vsin_dk_cleatz_manual.json"

TEAM_LEAGUES = {"NFL", "NBA", "NHL", "MLB", "NCAAF", "NCAAB"}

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

def safe_float(val, default=0.0):
    try:
        if val is None:
            return default
        cleaned = str(val).replace("%", "").strip()
        if cleaned == "" or cleaned.lower() == "nan":
            return default
        num = float(cleaned)
        return default if (math.isnan(num) or math.isinf(num)) else num
    except Exception:
        return default

def safe_int(val, default=50):
    try:
        if val is None:
            return default
        cleaned = str(val).replace("%", "").strip()
        if cleaned == "" or cleaned.lower() == "nan":
            return default
        num = float(cleaned)
        if math.isnan(num) or math.isinf(num):
            return default
        return max(0, min(100, int(round(num))))
    except Exception:
        return default

def normalize_team_name(name):
    tk = str(name or "").strip().lower().replace("’", "'")
    parts = tk.split()
    if parts and parts[0] in CITY_ALIASES:
        tk = f"{CITY_ALIASES[parts[0]]} {' '.join(parts[1:])}".strip()
    return tk

def normalize_split_pair(m_raw, b_raw):
    m_val = safe_int(m_raw, 50)
    b_val = safe_int(b_raw, 50)
    if m_val == 0 and b_val == 0:
        return 50, 50
    return m_val, b_val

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
        norm_mkey = f"{normalize_team_name(away_name)}|{normalize_team_name(home_name)}"

        sv = manual_store.get(gid) or manual_store.get(mkey) or manual_store.get(norm_mkey) or {}
        if not isinstance(sv, dict):
            sv = {}

        sm_a, sb_a = normalize_split_pair(sv.get("sp_m"), sv.get("sp_b"))
        tm_a, tb_a = normalize_split_pair(sv.get("tot_m"), sv.get("tot_b"))
        mm_a, mb_a = normalize_split_pair(sv.get("ml_m"), sv.get("ml_b"))

        c_sp = safe_float(sv.get("cur_sp"), safe_float(g.get("current_spread"), 0.0))
        o_sp = safe_float(g.get("open_spread"), c_sp)
        c_tot = safe_float(sv.get("cur_tot"), safe_float(g.get("current_total"), 0.0))
        o_tot = safe_float(g.get("open_total"), c_tot)

        sp_move = round(c_sp - o_sp, 1)
        tot_move = round(c_tot - o_tot, 1)

        sp_diff, tot_diff, ml_diff = sm_a - sb_a, tm_a - tb_a, mm_a - mb_a
        max_gap = max(abs(sp_diff), abs(tot_diff), abs(ml_diff))

        rlm_flags = []
        if abs(sp_diff) >= 10 and sp_move != 0 and ((sp_diff > 0 and sp_move > 0) or (sp_diff < 0 and sp_move < 0)):
            rlm_flags.append("Spread RLM")
        if abs(tot_diff) >= 10 and tot_move != 0 and ((tot_diff > 0 and tot_move > 0) or (tot_diff < 0 and tot_move < 0)):
            rlm_flags.append("Total RLM")
        rlm_str = f" • 🔄 {', '.join(rlm_flags)}" if rlm_flags else ""

        src_tag = sv.get("source", "SAVED SPLITS") if sv else "50/50 DEFAULT"
        badge = f"🔥 {max_gap}% SHARP GAP" if max_gap >= 15 else (f"⚡ {max_gap}% Lean" if max_gap >= 8 else f"{max_gap}% Gap")

        with st.expander(f"{lg} • {away_name} vs {home_name} — {badge}{rlm_str} [{src_tag}]"):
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
