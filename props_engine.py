import os
import json
import math
from datetime import datetime
import pytz
import requests

CT = pytz.timezone("America/Chicago")
DATA_DIR = "data"
os.makedirs(DATA_DIR, exist_ok=True)

PROPS_FILE = os.path.join(DATA_DIR, "live_props.json")
PROP_SP_FILE = os.path.join(DATA_DIR, "prop_splits.json")
PROP_HIST_FILE = os.path.join(DATA_DIR, "prop_results_history.csv")

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

PROP_MARKETS = {
    "NFL":   ("americanfootball_nfl", "player_pass_yds,player_rush_yds,player_reception_yds,player_receptions,player_anytime_td"),
    "NCAAF": ("americanfootball_ncaaf", "player_pass_yds,player_rush_yds,player_reception_yds"),
    "NBA":   ("basketball_nba", "player_points,player_rebounds,player_assists,player_threes"),
    "NCAAB": ("basketball_ncaab", "player_points,player_rebounds,player_assists"),
    "NHL":   ("icehockey_nhl", "player_points,player_shots_on_goal,player_goals"),
    "MLB":   ("baseball_mlb", "batter_hits,batter_total_bases,pitcher_strikeouts"),
}

MARKET_LABELS = {
    "player_pass_yds": "Pass Yds",
    "player_rush_yds": "Rush Yds",
    "player_reception_yds": "Rec Yds",
    "player_receptions": "Receptions",
    "player_anytime_td": "Anytime TD",
    "player_points": "Points",
    "player_rebounds": "Rebounds",
    "player_assists": "Assists",
    "player_threes": "Threes",
    "player_shots_on_goal": "Shots on Goal",
    "player_goals": "Goals",
    "batter_hits": "Hits",
    "batter_total_bases": "Total Bases",
    "pitcher_strikeouts": "Strikeouts",
}

def safe_float(val, default=0.0):
    try:
        if val is None or str(val).strip() == "":
            return default
        num = float(val)
        return default if (math.isnan(num) or math.isinf(num)) else num
    except Exception:
        return default

def safe_int(val, default=-110):
    try:
        if val is None:
            return default
        cleaned = str(val).replace("%", "").strip()
        if cleaned == "":
            return default
        num = float(cleaned)
        if math.isnan(num) or math.isinf(num):
            return default
        return int(round(num))
    except Exception:
        return default

def get_api_key():
    key = os.getenv("ODDS_API_KEY", "").strip()
    if not key:
        try:
            import streamlit as st
            key = str(st.secrets.get("ODDS_API_KEY", "")).strip()
        except Exception:
            pass
    return key

def safe_get(url, params=None, timeout=8):
    try:
        r = requests.get(url, params=params, headers=HEADERS, timeout=timeout)
        if r.status_code == 200:
            return r
    except Exception:
        pass
    return None

def raw_implied_prob(odds):
    o = safe_float(odds, -110.0)
    if -100.0 < o < 100.0:
        o = -110.0
    return (-o) / (-o + 100.0) if o < 0 else 100.0 / (o + 100.0)

def american_to_implied(odds):
    return round(raw_implied_prob(odds) * 100.0, 1)

def remove_vig_probs(over_odds, under_odds):
    if over_odds is None and under_odds is None:
        return 50.0, 50.0
    if under_odds is None:
        po = american_to_implied(over_odds)
        return po, round(100.0 - po, 1)
    if over_odds is None:
        pu = american_to_implied(under_odds)
        return round(100.0 - pu, 1), pu
    po = raw_implied_prob(over_odds)
    pu = raw_implied_prob(under_odds)
    tot = po + pu
    if tot <= 0:
        return 50.0, 50.0
    return round((po / tot) * 100.0, 1), round((pu / tot) * 100.0, 1)

def scan_player_props(games_list):
    now_ct = datetime.now(CT)
    api_key = get_api_key()
    prev_props = {}
    if os.path.exists(PROPS_FILE):
        try:
            with open(PROPS_FILE, "r") as f:
                loaded = json.load(f)
                if isinstance(loaded, dict):
                    for p in (loaded.get("props") or []):
                        if isinstance(p, dict) and p.get("pid"):
                            prev_props[p["pid"]] = p
        except Exception:
            pass

    prop_splits = {}
    if os.path.exists(PROP_SP_FILE):
        try:
            with open(PROP_SP_FILE, "r") as f:
                loaded = json.load(f)
                if isinstance(loaded, dict):
                    prop_splits = loaded
        except Exception:
            pass

    if not api_key or not games_list:
        return {"updated_ct": now_ct.strftime("%b %d • %I:%M %p CT"), "props": list(prev_props.values())}

    dot = chr(46)
    odds_base = f"https://api{dot}the-odds-api{dot}com/v4/sports"
    active_leagues = set(g.get("league") for g in games_list if isinstance(g, dict) and g.get("league") in PROP_MARKETS)
    all_props = [p for pid, p in prev_props.items() if str(pid).startswith("CUSTOM_")]
    seen_pids = {p["pid"] for p in all_props}

    for lg in active_leagues:
        odds_key, markets_str = PROP_MARKETS[lg]
        ev_res = safe_get(f"{odds_base}/{odds_key}/events", {"apiKey": api_key})
        if not ev_res:
            continue
        ev_list = ev_res.json()
        if not isinstance(ev_list, list):
            continue

        for ev in ev_list[:5]:
            if not isinstance(ev, dict):
                continue
            eid = str(ev.get("id", ""))
            if not eid:
                continue
            away_t = ev.get("away_team") or "Away"
            home_t = ev.get("home_team") or "Home"

            p_res = safe_get(f"{odds_base}/{odds_key}/events/{eid}/odds", {
                "apiKey": api_key,
                "regions": "us",
                "markets": markets_str,
                "oddsFormat": "american",
            })
            if not p_res:
                continue

            p_json = p_res.json()
            bms = (p_json.get("bookmakers") or []) if isinstance(p_json, dict) else []
            if not bms:
                continue
            bm = bms[0]

            for mkt in (bm.get("markets") or []):
                m_key = mkt.get("key", "")
                m_label = MARKET_LABELS.get(m_key, m_key.replace("player_", "").replace("pitcher_", "").replace("batter_", "").replace("_", " ").title())
                by_player = {}

                for out in (mkt.get("outcomes") or []):
                    pl = str(out.get("description") or out.get("name") or "").strip()
                    side = str(out.get("name") or "Over").strip()
                    if not pl:
                        continue
                    pt = safe_float(out.get("point"), 0.5)
                    pr = safe_int(out.get("price"), -110)
                    by_player.setdefault(pl, {})[side] = (pt, pr)

                for pl, sides in by_player.items():
                    ov_pair = sides.get("Over") or sides.get("Yes")
                    un_pair = sides.get("Under") or sides.get("No")
                    if not ov_pair and not un_pair:
                        continue

                    line_pt = ov_pair[0] if ov_pair else un_pair[0]
                    has_two_way = (ov_pair is not None and un_pair is not None and abs(ov_pair[0] - un_pair[0]) < 0.01)
                    ov_od = ov_pair[1] if ov_pair else -110
                    un_od = un_pair[1] if un_pair else -110

                    pid = f"{eid}_{pl}_{m_key}"
                    if pid in seen_pids:
                        continue
                    seen_pids.add(pid)

                    old = prev_props.get(pid, {})
                    sv = prop_splits.get(pid, {}) if isinstance(prop_splits.get(pid), dict) else {}

                    open_ln = safe_float(old.get("open_line"), line_pt)
                    l_move = round(line_pt - open_ln, 1)
                    ov_m = max(0, min(100, safe_int(sv.get("ov_m"), 50)))
                    ov_b = max(0, min(100, safe_int(sv.get("ov_b"), 50)))
                    gap = abs(ov_m - ov_b)

                    nv_ov, nv_un = remove_vig_probs(
                        ov_pair[1] if ov_pair else None,
                        un_pair[1] if (has_two_way or ov_pair is None) else None,
                    )
                    lean_side = "Over" if (ov_m - ov_b) > 0 or ((ov_m == ov_b) and l_move >= 0) else "Under"
                    base_prob = nv_ov if lean_side == "Over" else nv_un
                    hit_prob = round(min(91.0, max(50.0, base_prob + (gap * 0.60) + (abs(l_move) * 2.0))), 1)

                    all_props.append({
                        "pid": pid,
                        "game_id": eid,
                        "date": now_ct.strftime("%Y-%m-%d"),
                        "league": lg,
                        "matchup": f"{away_t} @ {home_t}",
                        "player": pl,
                        "stat": m_label,
                        "open_line": open_ln,
                        "line": line_pt,
                        "over_odds": ov_od,
                        "under_odds": un_od,
                        "no_vig_over": nv_ov,
                        "no_vig_under": nv_un,
                        "book": bm.get("title", "DraftKings"),
                        "hit_prob": hit_prob,
                        "actual": sv.get("actual", old.get("actual", None)),
                    })

    if not all_props and prev_props:
        all_props = list(prev_props.values())

    payload = {
        "updated_ct": now_ct.strftime("%b %d • %I:%M %p CT"),
        "props": all_props,
    }
    with open(PROPS_FILE, "w") as f:
        json.dump(payload, f, indent=2)
    return payload
