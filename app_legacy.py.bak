import os
import json
import time
import re
import base64
from datetime import datetime, timedelta
import pytz
import requests
import pandas as pd
import streamlit as st

st.set_page_config(page_title="OddsOnFavorite", page_icon="⚡", layout="wide")
CT = pytz.timezone("America/Chicago")
os.makedirs("data", exist_ok=True)

SLATE_FILE = "data/live_slate.json"
LOG_FILE = "data/model_tracker.csv"
HISTORY_FILE = "data/final_results_history.csv"
GAP_STATS_FILE = "data/individual_gap_results.csv"
PRED_COMPARE_FILE = "data/predicted_vs_actual_scores.csv"
SP_FILE = "data/vsin_dk_cleatz_manual.json"
PROPS_FILE = "data/live_props.json"
PROP_SP_FILE = "data/prop_splits.json"
PROP_HIST_FILE = "data/prop_results_history.csv"
PROP_GAP_STATS_FILE = "data/prop_individual_gap_results.csv"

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

def safe_float(val, default=0.0):
    try:
        if val is None or str(val).strip() == "":
            return default
        return float(str(val).replace("%", "").strip())
    except Exception:
        return default

def safe_int(val, default=0):
    try:
        if val is None or str(val).strip() == "":
            return default
        return int(round(float(str(val).replace("%", "").strip())))
    except Exception:
        return default

def raw_implied_prob(odds):
    o = safe_float(odds, -110.0)
    if -100.0 < o < 100.0:
        o = -110.0
    return (-o) / (-o + 100.0) if o < 0 else 100.0 / (o + 100.0)

def american_to_prob(odds):
    return round(raw_implied_prob(odds) * 100.0, 1)

def remove_vig_probs(odds_away, odds_home):
    pa = raw_implied_prob(odds_away)
    pb = raw_implied_prob(odds_home)
    tot = pa + pb
    if tot <= 0:
        return 50.0, 50.0
    return round((pa / tot) * 100.0, 1), round((pb / tot) * 100.0, 1)

def format_linescores(lg, a_ls, h_ls):
    if not a_ls and not h_ls:
        return ""
    n = max(len(a_ls), len(h_ls))
    if lg == "MLB":
        a_str = "-".join(str(safe_int(x.get("value", 0))) for x in a_ls)
        h_str = "-".join(str(safe_int(x.get("value", 0))) for x in h_ls)
        return f"Innings: Away [{a_str}] vs Home [{h_str}]"
    prefix = "P" if lg == "NHL" else ("H" if lg == "NCAAB" else "Q")
    parts = []
    for i in range(n):
        av = safe_int(a_ls[i].get("value", 0)) if i < len(a_ls) else 0
        hv = safe_int(h_ls[i].get("value", 0)) if i < len(h_ls) else 0
        lbl = f"OT{i - 3}" if (lg in ("NFL", "NBA", "NCAAF") and i >= 4) else (f"OT{i - 2}" if (lg == "NHL" and i >= 3) else f"{prefix}{i + 1}")
        parts.append(f"{lbl}: {av}-{hv}")
    return " | ".join(parts)

def fetch_espn(sp, lg, days_back=7):
    evs, seen, now = [], set(), datetime.now(CT)
    dot = chr(46)
    host = f"https://site{dot}api{dot}espn{dot}com"
    extra = "&groups=50" if lg in ("mens-college-basketball", "college-football") else ""
    for d in range(-days_back, 3):
        ds = (now + timedelta(days=d)).strftime("%Y%m%d")
        try:
            r = requests.get(f"{host}/apis/site/v2/sports/{sp}/{lg}/scoreboard?dates={ds}&limit=500{extra}", timeout=7)
            if r.status_code == 200:
                for e in r.json().get("events", []):
                    if e.get("id") and e["id"] not in seen:
                        seen.add(e["id"])
                        evs.append(e)
        except Exception:
            pass
    return evs

def parse_espn_live_map(lg, eevs):
    live_map = {}
    for e in eevs:
        comp = (e.get("competitions") or [{}])[0]
        cs = comp.get("competitors") or []
        st_obj = (e.get("status") or {}).get("type") or {}
        state = st_obj.get("state", "pre")
        detail = st_obj.get("shortDetail") or st_obj.get("description") or ""
        if len(cs) >= 2:
            hc = next((c for c in cs if c.get("homeAway") == "home"), cs[0])
            ac = next((c for c in cs if c.get("homeAway") == "away"), cs[1])
            ht = (hc.get("team") or hc.get("athlete") or {}).get("displayName", "Home")
            at = (ac.get("team") or ac.get("athlete") or {}).get("displayName", "Away")
            h_rec = ((hc.get("records") or [{}])[0]).get("summary", "")
            a_rec = ((ac.get("records") or [{}])[0]).get("summary", "")
            h_sc = str(hc.get("score") or "0")
            a_sc = str(ac.get("score") or "0")
            ls_txt = format_linescores(lg, ac.get("linescores") or [], hc.get("linescores") or [])
            info = {"state": state, "detail": detail, "h_score": h_sc, "a_score": a_sc, "h_rec": h_rec, "a_rec": a_rec, "linescore": ls_txt}
            live_map[str(e.get("id", ""))] = info
            live_map[f"{at.lower()}|{ht.lower()}"] = info
    return live_map

APP_PART1_DONE = True

def run_scan():
    key = st.secrets.get("ODDS_API_KEY", "").strip() if hasattr(st, "secrets") else os.environ.get("ODDS_API_KEY", "").strip()
    now = datetime.now(CT)
    prev = {}
    if os.path.exists(SLATE_FILE):
        try:
            with open(SLATE_FILE, "r") as f:
                for g in (json.load(f).get("games") or []):
                    if isinstance(g, dict) and g.get("id"):
                        prev[str(g["id"])] = g
        except Exception:
            pass
    dot = chr(46)
    games, seen_pairs, host = [], set(), f"https://api{dot}the-odds-api{dot}com"
    for lg, (okey, esp, elg) in SPORT_MAP.items():
        eevs = fetch_espn(esp, elg)
        lmap = {}
        for e in eevs:
            comp = (e.get("competitions") or [{}])[0]
            cs = comp.get("competitors") or []
            st_obj = (e.get("status") or {}).get("type") or {}
            if len(cs) >= 2:
                hc = next((c for c in cs if c.get("homeAway") == "home"), cs[0])
                ac = next((c for c in cs if c.get("homeAway") == "away"), cs[1])
                ht = (hc.get("team") or {}).get("displayName", "Home")
                at = (ac.get("team") or {}).get("displayName", "Away")
                info = {
                    "state": st_obj.get("state", "pre"),
                    "detail": st_obj.get("shortDetail") or st_obj.get("description") or "",
                    "h_score": str(hc.get("score") or "0"),
                    "a_score": str(ac.get("score") or "0"),
                }
                lmap[str(e.get("id", ""))] = info
                lmap[f"{at.lower()}|{ht.lower()}"] = info

        revs = []
        if key:
            try:
                r = requests.get(f"{host}/v4/sports/{okey}/odds", params={"apiKey": key, "regions": "us", "markets": "h2h,spreads,totals", "oddsFormat": "american"}, timeout=8)
                if r.status_code == 200:
                    revs = r.json()
            except Exception:
                pass
        for ev in revs:
            gid = str(ev.get("id", f"{lg}_{ev.get('home_team', '')}"))
            home, away = ev.get("home_team") or "Home", ev.get("away_team") or "Away"
            pair = f"{away.lower()}|{home.lower()}"
            seen_pairs.add(pair)
            sp, tot, mlh, mla = 0.0, 0.0, -110, -110
            for m in ((ev.get("bookmakers") or [{}])[0].get("markets") or []):
                if m.get("key") == "h2h":
                    for o in m.get("outcomes") or []:
                        if o.get("name") == home: mlh = safe_int(o.get("price"), -110)
                        elif o.get("name") == away: mla = safe_int(o.get("price"), -110)
                elif m.get("key") == "spreads":
                    for o in m.get("outcomes") or []:
                        if o.get("name") == home: sp = safe_float(o.get("point"), 0.0)
                elif m.get("key") == "totals":
                    for o in m.get("outcomes") or []:
                        if o.get("name") == "Over": tot = safe_float(o.get("point"), 0.0)
            old = prev.get(gid, {})
            st_str = "Upcoming"
            try:
                st_str = datetime.fromisoformat(ev["commence_time"].replace("Z", "+00:00")).astimezone(CT).strftime("%a %I:%M %p CT")
            except Exception:
                pass
            linfo = lmap.get(gid) or lmap.get(pair) or {}
            games.append({
                "id": gid, "league": lg, "home": home, "away": away, "start_ct": st_str,
                "open_spread": safe_float(old.get("open_spread"), sp), "current_spread": sp,
                "open_total": safe_float(old.get("open_total"), tot), "current_total": tot,
                "ml_home": mlh, "ml_away": mla, "state": linfo.get("state", "pre"),
                "clock": linfo.get("detail", ""), "h_score": linfo.get("h_score", "0"), "a_score": linfo.get("a_score", "0"),
            })
        for e in eevs:
            comp = (e.get("competitions") or [{}])[0]
            cs = comp.get("competitors") or []
            if len(cs) >= 2:
                hc = next((c for c in cs if c.get("homeAway") == "home"), cs[0])
                ac = next((c for c in cs if c.get("homeAway") == "away"), cs[1])
                ht, at = (hc.get("team") or {}).get("displayName", "Home"), (ac.get("team") or {}).get("displayName", "Away")
                pair = f"{at.lower()}|{ht.lower()}"
                if pair in seen_pairs:
                    continue
                seen_pairs.add(pair)
                gid = str(e.get("id", f"{lg}_{ht}"))
                odds_obj = (comp.get("odds") or [{}])[0]
                sp, tot = safe_float(odds_obj.get("spread"), 0.0), safe_float(odds_obj.get("overUnder"), 0.0)
                mlh = safe_int((odds_obj.get("homeTeamOdds") or {}).get("moneyLine"), -110)
                mla = safe_int((odds_obj.get("awayTeamOdds") or {}).get("moneyLine"), -110)
                old = prev.get(gid, {})
                linfo = lmap.get(gid) or lmap.get(pair) or {}
                games.append({
                    "id": gid, "league": lg, "home": ht, "away": at, "start_ct": "Today",
                    "open_spread": safe_float(old.get("open_spread"), sp), "current_spread": sp,
                    "open_total": safe_float(old.get("open_total"), tot), "current_total": tot,
                    "ml_home": mlh, "ml_away": mla, "state": linfo.get("state", "pre"),
                    "clock": linfo.get("detail", ""), "h_score": linfo.get("h_score", "0"), "a_score": linfo.get("a_score", "0"),
                })
    if not games and prev:
        games = list(prev.values())
    payload = {"updated_ct": now.strftime("%b %d • %I:%M %p CT"), "scanned_ts": time.time(), "games": games}
    with open(SLATE_FILE, "w") as f:
        json.dump(payload, f, indent=2)
    return payload


_QUICK_ALIASES = {
    "atl": "atlanta", "bos": "boston", "bkn": "brooklyn", "cha": "charlotte", "chi": "chicago",
    "cle": "cleveland", "dal": "dallas", "den": "denver", "det": "detroit", "gsw": "golden state",
    "gs": "golden state", "hou": "houston", "ind": "indiana", "lac": "los angeles clippers",
    "la clippers": "los angeles clippers", "lal": "los angeles lakers", "la lakers": "los angeles lakers",
    "mem": "memphis", "mia": "miami", "mil": "milwaukee", "min": "minnesota", "nop": "new orleans",
    "no": "new orleans", "nyk": "new york knicks", "ny knicks": "new york knicks", "okc": "oklahoma city",
    "orl": "orlando", "phi": "philadelphia", "phx": "phoenix", "por": "portland", "sac": "sacramento",
    "sas": "san antonio", "sa": "san antonio", "tor": "toronto", "uta": "utah", "was": "washington",
    "wsh": "washington", "buf": "buffalo", "gb": "green bay", "kc": "kansas city", "sf": "san francisco",
    "lv": "las vegas", "ne": "new england", "tb": "tampa bay", "jac": "jacksonville", "jax": "jacksonville",
}

def norm_team(name):
    tk = re.sub(r"\s+", " ", str(name or "").strip()).lower().replace("’", "'")
    tk = re.sub(r"\bst\.?\b", "state", tk)
    parts = tk.split()
    if parts and parts[0] in _QUICK_ALIASES:
        tk = f"{_QUICK_ALIASES[parts[0]]} {' '.join(parts[1:])}".strip()
    return tk

def smart_match_team(raw_name, games_list, active_lg="ALL"):
    tk = norm_team(raw_name)
    if len(tk) < 2:
        return None
    ordered = sorted(enumerate(games_list), key=lambda x: 0 if (active_lg != "ALL" and x[1].get("league") == active_lg) else 1)
    for idx, gm in ordered:
        aw, hm = norm_team(gm.get("away", "")), norm_team(gm.get("home", ""))
        if tk and aw and (tk == aw or tk in aw or aw in tk):
            return str(gm.get("id", idx)), True
        if tk and hm and (tk == hm or tk in hm or hm in tk):
            return str(gm.get("id", idx)), False
    tk_last = tk.split()[-1] if tk else ""
    for idx, gm in ordered:
        aw, hm = norm_team(gm.get("away", "")), norm_team(gm.get("home", ""))
        if aw and len(tk_last) >= 4 and tk_last == aw.split()[-1]:
            return str(gm.get("id", idx)), True
        if hm and len(tk_last) >= 4 and tk_last == hm.split()[-1]:
            return str(gm.get("id", idx)), False
    return None

PART2_OK = True

def parse_pasted_splits(raw_text, games_list, store, active_lg="ALL"):
    updated_ids, unmatched = set(), []
    det_cnt = 0
    norm_txt = raw_text.replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-").replace("\t", " ")
    norm_txt = re.sub(r"\(\d{1,2}-\d{1,2}\)", " ", norm_txt)

    skip_exact = {"moneyline", "spread", "total", "puck line", "point spread", "run line", "selection", "odds", "handle", "bets", "gap", "line movement", "splits movement"}
    skip_pref = ("source odds", "bet %", "handle %", "recorded since", "ml ", "line movement", "splits movement", "sun ", "mon ", "tue ", "wed ", "thu ", "fri ", "sat ")

    last_gid, cur_sec, pending, pcts = None, "AUTO", None, []

    def commit_pending():
        nonlocal det_cnt
        if not pending or len(pcts) < 2:
            return
        han_p, bet_p = pcts[0], pcts[1]
        kind, gid, flag, l_val, o_val = pending
        cur = store.get(gid, {"sp_b": 50, "sp_m": 50, "tot_b": 50, "tot_m": 50, "ml_b": 50, "ml_m": 50})
        if kind == "TOTAL":
            if l_val is not None:
                cur["cur_tot"] = l_val
            cur["tot_m"] = han_p if flag else (100 - han_p)
            cur["tot_b"] = bet_p if flag else (100 - bet_p)
        else:
            if l_val is not None:
                cur["cur_sp"] = -l_val if flag else l_val
                cur["sp_m"] = han_p if flag else (100 - han_p)
                cur["sp_b"] = bet_p if flag else (100 - bet_p)
            elif o_val is not None or cur_sec == "ML":
                if o_val is not None:
                    if flag:
                        cur["cur_mla"] = o_val
                    else:
                        cur["cur_mlh"] = o_val
                cur["ml_m"] = han_p if flag else (100 - han_p)
                cur["ml_b"] = bet_p if flag else (100 - bet_p)
            else:
                cur["sp_m"] = han_p if flag else (100 - han_p)
                cur["sp_b"] = bet_p if flag else (100 - bet_p)
        cur["source"], cur["locked_manual"] = "PASTED (Handle Left • Bets Right)", True
        store[gid] = cur
        updated_ids.add(gid)
        det_cnt += 1

    for raw_ln in norm_txt.splitlines():
        ln = re.sub(r"\s+", " ", raw_ln).strip()
        if not ln:
            continue
        low = ln.lower()
        if low in ("moneyline", "ml"):
            commit_pending(); pending = None; pcts = []; cur_sec = "ML"; continue
        if low in ("spread", "puck line", "point spread", "run line"):
            commit_pending(); pending = None; pcts = []; cur_sec = "SPREAD"; continue
        if low in ("total", "totals", "o/u"):
            commit_pending(); pending = None; pcts = []; cur_sec = "TOTAL"; continue
        if low in skip_exact or low.startswith(skip_pref):
            commit_pending(); pending = None; pcts = []; continue

        mh = re.match(r"^([A-Z0-9][a-zA-Z0-9\.'’&\-\s]{2,32}?)\s+(?:vs\.?|@)\s+([A-Z0-9][a-zA-Z0-9\.'’&\-\s]{2,32})$", ln, flags=re.I)
        if mh:
            commit_pending(); pending = None; pcts = []
            res_m = smart_match_team(mh.group(1), games_list, active_lg) or smart_match_team(mh.group(2), games_list, active_lg)
            last_gid = res_m[0] if res_m else None
            if not res_m:
                lbl = f"{mh.group(1).strip()} @ {mh.group(2).strip()}"
                if lbl not in unmatched:
                    unmatched.append(lbl)
            continue

        line_pcts = [safe_int(p, 50) for p in re.findall(r"(\d{1,3})%", ln)]
        no_pct = re.sub(r"\d{1,3}%", " ", ln).strip()
        if not last_gid:
            for probe_ln in norm_txt.splitlines():
                pr_m = smart_match_team(re.sub(r"[+-]?\d+(?:\.\d+)?%?", " ", probe_ln).strip(), games_list, active_lg)
                if pr_m:
                    last_gid = pr_m[0]
                    break

         ou_m = re.match(r"^(?:Over|Under|O|U)\s*(\d{1,3}(?:\.5)?)(?:\s+([+-]\d{3,4}))?$", no_pct, flags=re.I)
        if ou_m and last_gid:
            commit_pending()
            pending = ("TOTAL", last_gid, no_pct.lower().startswith("o"), safe_float(ou_m.group(1)), safe_int(ou_m.group(2)) if ou_m.group(2) else None)
            pcts = line_pcts[:]
            if len(pcts) >= 2:
                commit_pending(); pending = None; pcts = []
            continue

        if re.match(r"^[+-]\d{3,4}$", no_pct) and pending:
            pending = (pending[0], pending[1], pending[2], pending[3], safe_int(no_pct))
            continue

        if not no_pct and line_pcts and pending:
            pcts.extend(line_pcts)
            if len(pcts) >= 2:
                commit_pending(); pending = None; pcts = []
            continue

        tm_m = re.match(r"^([A-Z0-9][a-zA-Z0-9\.'’&\-\s]{1,34}?)(?:\s+([+-]\d{1,2}(?:\.5)?))?(?:\s+([+-]\d{3,4}))?$", no_pct)
        if tm_m:
            raw_t = tm_m.group(1).strip()
            res_t = smart_match_team(raw_t, games_list, active_lg)
            if res_t:
                commit_pending()
                last_gid = res_t[0]
                pending = ("TEAM", res_t[0], res_t[1], safe_float(tm_m.group(2)) if tm_m.group(2) else None, safe_int(tm_m.group(3)) if tm_m.group(3) else None)
                pcts = line_pcts[:]
                if len(pcts) >= 2:
                    commit_pending(); pending = None; pcts = []
            elif len(raw_t) >= 3 and not raw_t.lower().startswith(("over", "under")) and raw_t not in unmatched:
                unmatched.append(raw_t)

    commit_pending()
    matched_lbls = []
    for idx, gm in enumerate(games_list):
        gid = str(gm.get("id", idx))
        if gid in store:
            sv = store[gid]
            aw, hm = str(gm.get("away") or ""), str(gm.get("home") or "")
            store[f"{aw.lower()}|{hm.lower()}"] = sv
            store[f"{norm_team(aw)}|{norm_team(hm)}"] = sv
            if "cur_sp" in sv:
                gm["current_spread"] = sv["cur_sp"]
            if "cur_tot" in sv:
                gm["current_total"] = sv["cur_tot"]
            if "cur_mla" in sv:
                gm["ml_away"] = sv["cur_mla"]
            if "cur_mlh" in sv:
                gm["ml_home"] = sv["cur_mlh"]
            if gid in updated_ids:
                matched_lbls.append(f"[{gm.get('league','')}] {aw} @ {hm}")
    return det_cnt, matched_lbls, unmatched

PART3B_OK = True

st.markdown("<style>.stApp{background:#0B0F19;color:#F1F5F9;}</style>", unsafe_allow_html=True)
st.title("⚡ OddsOnFavorite — Live Sharp Edge & Splits Tracker")

if not os.path.exists(SLATE_FILE):
    with st.spinner("Scanning live games..."):
        run_scan()

slate = json.load(open(SLATE_FILE, "r")) if os.path.exists(SLATE_FILE) else {"updated_ct": "Not scanned", "games": []}
all_g = slate.get("games", [])
sp_data = json.load(open(SP_FILE, "r")) if os.path.exists(SP_FILE) else {}

c1, c2, c3 = st.columns([2, 1, 1])
with c1:
    st.caption(f"Last Updated: **{slate.get('updated_ct', '')}** • {len(all_g)} Games Active")
with c2:
    if st.button("⚡ Scan Now", use_container_width=True, type="primary"):
        with st.spinner("Updating live odds & scores..."):
            run_scan()
        st.cache_data.clear()
        st.rerun()
with c3:
    lg_filter = st.selectbox("League", ["ALL", "NFL", "NBA", "NHL", "MLB", "NCAAF", "NCAAB"], label_visibility="collapsed")

with st.expander("📋 Quick-Paste Cleatz / VSiN / DraftKings Splits (Handle Left • Bets Right)", expanded=True):
    raw_txt = st.text_area("Paste splits text here:", height=110)
    if st.button("⚡ Apply Pasted Splits & Odds", use_container_width=True, type="primary") and raw_txt.strip():
        if not all_g:
            st.error("❌ Active slate is empty (0 games loaded)—tap ⚡ Scan Now above first!")
        else:
            det_c, m_games, miss_t = parse_pasted_splits(raw_txt, all_g, sp_data, lg_filter)
            slate["games"] = all_g
            slate["updated_ct"] = datetime.now(CT).strftime("%b %d • %I:%M %p CT")
            with open(SLATE_FILE, "w") as f:
                json.dump(slate, f, indent=2)
            with open(SP_FILE, "w") as f:
                json.dump(sp_data, f, indent=2)
            st.session_state["paste_diag"] = {"det": det_c, "matched": m_games, "missed": miss_t, "total": len(all_g)}
            st.cache_data.clear()
            st.rerun()

if "paste_diag" in st.session_state:
    d = st.session_state.pop("paste_diag")
    if d["matched"]:
        st.success(f"✅ Detected **{d['det']}** split row(s) → Updated **{len(d['matched'])}** game(s): {', '.join(d['matched'])}")
    else:
        st.warning(f"⚠️ Detected **{d['det']}** split row(s), but **0** matched today's **{d['total']}** active games.")
    if d["missed"]:
        st.info(f"ℹ️ Unmatched team name(s): {', '.join(d['missed'])}")

PART3C_OK = True

_QUICK_ALIASES = {
    "atl": "atlanta", "bos": "boston", "bkn": "brooklyn", "cha": "charlotte", "chi": "chicago",
    "cle": "cleveland", "dal": "dallas", "den": "denver", "det": "detroit", "gsw": "golden state",
    "gs": "golden state", "hou": "houston", "ind": "indiana", "lac": "los angeles clippers",
    "la clippers": "los angeles clippers", "lal": "los angeles lakers", "la lakers": "los angeles lakers",
    "mem": "memphis", "mia": "miami", "mil": "milwaukee", "min": "minnesota", "nop": "new orleans",
    "no": "new orleans", "nyk": "new york knicks", "ny knicks": "new york knicks", "okc": "oklahoma city",
    "orl": "orlando", "phi": "philadelphia", "phx": "phoenix", "por": "portland", "sac": "sacramento",
    "sas": "san antonio", "sa": "san antonio", "tor": "toronto", "uta": "utah", "was": "washington",
    "wsh": "washington", "buf": "buffalo", "gb": "green bay", "kc": "kansas city", "sf": "san francisco",
    "lv": "las vegas", "ne": "new england", "tb": "tampa bay", "jac": "jacksonville", "jax": "jacksonville",
}

def norm_team(name):
    tk = re.sub(r"\s+", " ", str(name or "").strip()).lower().replace("’", "'")
    tk = re.sub(r"\bst\.?\b", "state", tk)
    parts = tk.split()
    if parts and parts[0] in _QUICK_ALIASES:
        tk = f"{_QUICK_ALIASES[parts[0]]} {' '.join(parts[1:])}".strip()
    return tk

filt_g = all_g if lg_filter == "ALL" else [g for g in all_g if str(g.get("league") or "").upper() == lg_filter]
if not filt_g:
    st.info("No games loaded for this league—tap **⚡ Scan Now** above.")

for idx, g in enumerate(filt_g):
    gid = str(g.get("id", idx))
    lg = str(g.get("league") or "").upper()
    away_n, home_n = str(g.get("away") or "Away").strip(), str(g.get("home") or "Home").strip()
    sv = sp_data.get(gid) or sp_data.get(f"{away_n.lower()}|{home_n.lower()}") or sp_data.get(f"{norm_team(away_n)}|{norm_team(home_n)}") or {}

    sm, sb = safe_int(sv.get("sp_m"), 50), safe_int(sv.get("sp_b"), 50)
    tm, tb = safe_int(sv.get("tot_m"), 50), safe_int(sv.get("tot_b"), 50)
    mm, mb = safe_int(sv.get("ml_m"), 50), safe_int(sv.get("ml_b"), 50)
    c_sp = safe_float(sv.get("cur_sp"), safe_float(g.get("current_spread"), 0.0))
    c_tot = safe_float(sv.get("cur_tot"), safe_float(g.get("current_total"), 0.0))
    c_mla = safe_int(sv.get("cur_mla"), safe_int(g.get("ml_away"), -110))
    c_mlh = safe_int(sv.get("cur_mlh"), safe_int(g.get("ml_home"), -110))
    nv_a, nv_h = remove_vig_probs(c_mla, c_mlh)
    max_gap = max(abs(sm - sb), abs(tm - tb), abs(mm - mb))
    state = g.get("state", "pre")
    badge = "🔴 LIVE" if state == "in" else ("🏁 FINAL" if state == "post" else f"🕒 {g.get('start_ct', 'Upcoming')}")
    sc_str = f" • **{away_n} {g.get('a_score', 0)} @ {home_n} {g.get('h_score', 0)}**" if state in ("in", "post") else ""

    with st.expander(f"[{lg}] {away_n} @ {home_n} — {badge} | 🔥 {max_gap}% Max Gap"):
        st.markdown(f"**Status:** {badge} ({g.get('clock', '')}){sc_str}")
        st.caption(f"No-Vig Prob: {away_n} {nv_a}% / {home_n} {nv_h}% | Spread: {c_sp:+.1f} | Total: {c_tot} | ML: {c_mla:+d} / {c_mlh:+d}")
        for m_lbl, a_lbl, h_lbl, m_a, b_a in [
            ("Spread", away_n.split()[-1], home_n.split()[-1], sm, sb),
            ("Total (O/U)", "Over", "Under", tm, tb),
            ("Moneyline", away_n.split()[-1], home_n.split()[-1], mm, mb),
        ]:
            m_h, b_h = 100 - m_a, 100 - b_a
            gap = abs(m_a - b_a)
            lean_s = a_lbl if (m_a - b_a) > 0 else (h_lbl if (m_a - b_a) < 0 else "Even")
            tag = f"🔥 {gap}% GAP → {lean_s}" if gap >= 15 else (f"⚡ {gap}% Lean → {lean_s}" if gap >= 8 else f"{gap}% Gap")
            st.markdown(f"**{m_lbl}:** {a_lbl} {m_a}% Handle / {b_a}% Bets &nbsp;|&nbsp; {h_lbl} {m_h}% Handle / {b_h}% Bets &nbsp;|&nbsp; **{tag}**")

st.divider()
if st.button("☁️ 1-Click Save All Results, Gaps & Splits Directly to GitHub", use_container_width=True, type="primary"):
    tok = (st.secrets.get("GITHUB_TOKEN") or st.secrets.get("GH_TOKEN") or "").strip().strip('"').strip("'") if hasattr(st, "secrets") else ""
    if not tok:
        st.warning("Missing GITHUB_TOKEN in Streamlit Secrets.")
    else:
        dot = chr(46)
        api_root = f"https://api{dot}github{dot}com"
        hdrs = {"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"}
        saved_c, last_e = 0, ""
        for rel in [SLATE_FILE, SP_FILE, LOG_FILE, HISTORY_FILE, GAP_STATS_FILE]:
            if os.path.exists(rel) and os.path.getsize(rel) > 0:
                with open(rel, "rb") as f:
                    b64 = base64.b64encode(f.read()).decode("utf-8")
                u = f"{api_root}/repos/steelerikaadam101/OddsOnFavorite/contents/{rel}"
                chk = requests.get(u, headers=hdrs, timeout=8)
                sha = chk.json().get("sha") if chk.status_code == 200 else None
                pl = {"message": f"Sync {rel}", "content": b64}
                if sha:
                    pl["sha"] = sha
                r = requests.put(u, headers=hdrs, json=pl, timeout=10)
                if r.status_code in (200, 201):
                    saved_c += 1
                else:
                    last_e = f"HTTP {r.status_code}: {r.json().get('message', '') if r.content else ''}"
        if saved_c > 0:
            st.success(f"Saved {saved_c} database file(s) permanently to steelerikaadam101/OddsOnFavorite!")
        else:
            st.warning(f"GitHub rejected upload ({last_e}). Token read: `{tok[:4]}...{tok[-4:]} (length={len(tok)})`")






