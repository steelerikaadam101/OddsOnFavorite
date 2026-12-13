import os
import json
import time
from datetime import datetime, timedelta
import pytz
import requests
import pandas as pd
import streamlit as st

CT = pytz.timezone("America/Chicago")
DATA_DIR = "data"
SLATE_FILE = os.path.join(DATA_DIR, "live_slate.json")
PROPS_FILE = os.path.join(DATA_DIR, "live_props.json")
LOG_FILE = os.path.join(DATA_DIR, "model_tracker.csv")
SP_FILE = os.path.join(DATA_DIR, "vsin_dk_cleatz_manual.json")
os.makedirs(DATA_DIR, exist_ok=True)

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
        return float(val)
    except Exception:
        return default

def safe_int(val, default=0):
    try:
        if val is None or str(val).strip() == "":
            return default
        return int(float(val))
    except Exception:
        return default

def get_odds_api_key():
    try:
        return st.secrets["ODDS_API_KEY"].strip()
    except Exception:
        return os.environ.get("ODDS_API_KEY", "").strip()

def raw_implied_prob(odds):
    o = safe_float(odds, -110.0)
    if o == 0:
        return 0.5
    return (-o) / (-o + 100.0) if o < 0 else 100.0 / (o + 100.0)

def american_to_prob(odds):
    return round(raw_implied_prob(odds) * 100.0, 1)

def remove_vig_probs(odds_away, odds_home):
    pa = raw_implied_prob(odds_away)
    ph = raw_implied_prob(odds_home)
    total = pa + ph
    if total <= 0:
        return 50.0, 50.0
    return round((pa / total) * 100.0, 1), round((ph / total) * 100.0, 1)

SCANNER_PART1_DONE = True

def format_linescores(league_code, away_ls, home_ls):
    if not away_ls and not home_ls:
        return ""
    n = max(len(away_ls), len(home_ls))
    if league_code == "MLB":
        a_str = "-".join(str(safe_int(x.get("value", 0))) for x in away_ls)
        h_str = "-".join(str(safe_int(x.get("value", 0))) for x in home_ls)
        return f"Innings: Away [{a_str}] vs Home [{h_str}]"
    prefix = "P" if league_code == "NHL" else ("H" if league_code == "NCAAB" else "Q")
    parts = []
    for i in range(n):
        av = safe_int(away_ls[i].get("value", 0)) if i < len(away_ls) else 0
        hv = safe_int(home_ls[i].get("value", 0)) if i < len(home_ls) else 0
        if league_code in ("NFL", "NBA", "NCAAF") and i >= 4:
            lbl = f"OT{i - 3}"
        elif league_code == "NHL" and i >= 3:
            lbl = f"OT{i - 2}"
        else:
            lbl = f"{prefix}{i + 1}"
        parts.append(f"{lbl}: {av}-{hv}")
    return " | ".join(parts)

def fetch_espn_context(sport_path, league_path, days_back=7):
    events_all = []
    seen_ids = set()
    now_ct = datetime.now(CT)
    espn_host = "https://" + "site.api." + "espn.com"
    extra = "&groups=50" if league_path in ("mens-college-basketball", "college-football") else ""
    for day_offset in range(-days_back, 3):
        d_str = (now_ct + timedelta(days=day_offset)).strftime("%Y%m%d")
        url = f"{espn_host}/apis/site/v2/sports/{sport_path}/{league_path}/scoreboard?dates={d_str}&limit=500{extra}"
        try:
            r = requests.get(url, timeout=8)
            if r.status_code == 200:
                for ev in r.json().get("events", []):
                    eid = ev.get("id")
                    if eid and eid not in seen_ids:
                        seen_ids.add(eid)
                        events_all.append(ev)
        except Exception:
            pass
    return events_all

def parse_espn_extras(events, league_code):
    extras = {}
    for ev in events:
        comp = (ev.get("competitions") or [{}])[0]
        competitors = comp.get("competitors") or []
        st_obj = (ev.get("status") or {}).get("type") or {}
        state = st_obj.get("state", "pre")
        detail = st_obj.get("shortDetail") or st_obj.get("description") or ""

        if league_code == "GOLF":
            lb = []
            for c in competitors[:10]:
                ath = c.get("athlete") or {}
                lb.append({
                    "rank": ((c.get("status") or {}).get("position") or {}).get("displayName", "-"),
                    "name": ath.get("displayName", "Golfer"),
                    "score": str(c.get("score", "E")),
                })
            extras[ev.get("name", "PGA Tour")] = {"golf_leaderboard": lb, "state": state, "clock": detail}
            continue

        if len(competitors) < 2:
            continue
        home_c = next((c for c in competitors if c.get("homeAway") == "home"), competitors[0])
        away_c = next((c for c in competitors if c.get("homeAway") == "away"), competitors[1])
        h_name = (home_c.get("team") or home_c.get("athlete") or {}).get("displayName", "Home")
        a_name = (away_c.get("team") or away_c.get("athlete") or {}).get("displayName", "Away")
        h_rec = ((home_c.get("records") or [{}])[0]).get("summary", "")
        a_rec = ((away_c.get("records") or [{}])[0]).get("summary", "")
        h_sc = str(home_c.get("score") or "0")
        a_sc = str(away_c.get("score") or "0")
        h_ls_raw = home_c.get("linescores") or []
        a_ls_raw = away_c.get("linescores") or []
        ls_txt = format_linescores(league_code, a_ls_raw, h_ls_raw)

        info = {
            "state": state, "clock": detail, "h_score": h_sc, "a_score": a_sc,
            "h_rec": h_rec, "a_rec": a_rec, "linescore": ls_txt,
            "home_record": h_rec, "away_record": a_rec,
            "home_linescores": [str(x.get("value", "0")) for x in h_ls_raw],
            "away_linescores": [str(x.get("value", "0")) for x in a_ls_raw],
        }
        extras[str(ev.get("id", ""))] = info
        extras[f"{a_name.lower()}|{h_name.lower()}"] = info
    return extras

def parse_book_markets(event_obj, league_code):
    bookmakers = event_obj.get("bookmakers") or []
    home_team = event_obj.get("home_team", "")
    away_team = event_obj.get("away_team", "")
    spread_pts, total_pts, ml_home, ml_away = 0.0, 0.0, -110, -110
    if not bookmakers:
        return spread_pts, total_pts, ml_home, ml_away
    for m in (bookmakers[0].get("markets") or []):
        m_key = m.get("key")
        outcomes = m.get("outcomes") or []
        if m_key == "h2h":
            if league_code == "GOLF" and outcomes:
                best = sorted(outcomes, key=lambda x: safe_int(x.get("price"), 9999))[0]
                ml_home = safe_int(best.get("price"), 650)
            else:
                for o in outcomes:
                    if o.get("name") == home_team: ml_home = safe_int(o.get("price"), -110)
                    elif o.get("name") == away_team: ml_away = safe_int(o.get("price"), -110)
        elif m_key == "spreads":
            for o in outcomes:
                if o.get("name") == home_team: spread_pts = safe_float(o.get("point"), 0.0)
        elif m_key == "totals":
            for o in outcomes:
                if o.get("name") == "Over": total_pts = safe_float(o.get("point"), 0.0)
    return spread_pts, total_pts, ml_home, ml_away

SCANNER_PART2_DONE = True

def evaluate_signal(league_code, open_sp, curr_sp, open_tot, curr_tot, ml_home, ml_away, splits=None):
    sv = splits or {}
    sp_move = round(curr_sp - open_sp, 1)
    tot_move = round(curr_tot - open_tot, 1)
    nv_away, nv_home = remove_vig_probs(ml_away, ml_home)
    fair_fav = max(nv_away, nv_home)

    sp_gap = safe_int(sv.get("sp_m"), 50) - safe_int(sv.get("sp_b"), 50)
    tot_gap = safe_int(sv.get("tot_m"), 50) - safe_int(sv.get("tot_b"), 50)
    ml_gap = safe_int(sv.get("ml_m"), 50) - safe_int(sv.get("ml_b"), 50)
    max_gap = max(abs(sp_gap), abs(tot_gap), abs(ml_gap))

    if league_code == "GOLF":
        return "LEAN", min(78.0, round(fair_fav + 10.0, 1)), f"Outright favorite fair prob {fair_fav}%; Top-10/H2H value tracked."
    if max_gap >= 15 or abs(sp_move) >= 2.0 or abs(tot_move) >= 3.0:
        prob = min(91.0, round(max(fair_fav, 60.0) + (max_gap * 0.60) + 6.0, 1))
        return "STRONG PLAY", prob, f"Sharp edge detected (Max gap {max_gap}%, Spread move {sp_move:+.1f}, Total move {tot_move:+.1f})."
    if max_gap >= 8 or abs(sp_move) >= 1.0 or abs(tot_move) >= 1.5 or fair_fav >= 64.0:
        prob = min(82.0, round(max(fair_fav, 55.0) + (max_gap * 0.50) + 3.0, 1))
        return "LEAN", prob, f"Moderate sharp lean (Max gap {max_gap}%, Fair prob {fair_fav}%)."
    return "PASS", round(fair_fav, 1), "Standard market line; logged to full-slate tracker."

def run_scan():
    api_key = get_odds_api_key()
    now_ct = datetime.now(CT)
    prev_games = {}
    if os.path.exists(SLATE_FILE):
        try:
            for pg in json.load(open(SLATE_FILE, "r")).get("games", []):
                prev_games[str(pg.get("id", ""))] = pg
        except Exception:
            pass

    splits_store = {}
    if os.path.exists(SP_FILE):
        try:
            splits_store = json.load(open(SP_FILE, "r"))
        except Exception:
            pass

    all_games, seen_pairs, tracker_rows = [], set(), []
    odds_host = "https://" + "api." + "the-odds-api.com"

    for lg_code, (odds_key, espn_sport, espn_lg) in SPORT_MAP.items():
        espn_events = fetch_espn_context(espn_sport, espn_lg, days_back=7)
        espn_extras = parse_espn_extras(espn_events, lg_code)
        raw_events = []

        if api_key:
            mkts = "h2h" if lg_code == "GOLF" else "h2h,spreads,totals"
            try:
                resp = requests.get(f"{odds_host}/v4/sports/{odds_key}/odds", params={"apiKey": api_key, "regions": "us", "markets": mkts, "oddsFormat": "american"}, timeout=10)
                if resp.status_code == 200:
                    raw_events = resp.json()
            except Exception:
                pass

        for ev in raw_events:
            gid = str(ev.get("id", f"{lg_code}_{ev.get('home_team', '')}"))
            home, away = ev.get("home_team") or "Home", ev.get("away_team") or "Away"
            pair = f"{away.lower()}|{home.lower()}"
            seen_pairs.add(pair)
            sp, tot, mlh, mla = parse_book_markets(ev, lg_code)
            old = prev_games.get(gid, {})
            osp, otot = safe_float(old.get("open_spread"), sp), safe_float(old.get("open_total"), tot)
            sv = splits_store.get(gid) or splits_store.get(pair) or {}
            verdict, hit_prob, reason = evaluate_signal(lg_code, osp, sp, otot, tot, mlh, mla, sv)
            nv_away, nv_home = remove_vig_probs(mla, mlh)
            st_str = "Upcoming"
            try:
                st_str = datetime.fromisoformat(ev["commence_time"].replace("Z", "+00:00")).astimezone(CT).strftime("%a %I:%M %p CT")
            except Exception:
                pass
            linfo = espn_extras.get(gid) or espn_extras.get(pair) or {}
            all_games.append({
                "id": gid, "league": lg_code, "home": home, "away": away, "start_ct": st_str,
                "open_spread": osp, "current_spread": sp, "open_total": otot, "current_total": tot,
                "ml_home": mlh, "ml_away": mla, "no_vig_away": nv_away, "no_vig_home": nv_home,
                "verdict": verdict, "hit_prob": hit_prob, "reason": reason,
                "state": linfo.get("state", "pre"), "clock": linfo.get("clock", ""),
                "h_score": linfo.get("h_score", "0"), "a_score": linfo.get("a_score", "0"),
                "h_rec": linfo.get("h_rec", ""), "a_rec": linfo.get("a_rec", ""), "linescore": linfo.get("linescore", ""),
            })

        for ev in espn_events:
            comp = (ev.get("competitions") or [{}])[0]
            comps = comp.get("competitors") or []
            if lg_code == "GOLF":
                if raw_events: continue
                all_games.append({"id": str(ev.get("id", "GOLF_PGA")), "league": "GOLF", "home": ev.get("name", "PGA Tour"), "away": "PGA Tour", "start_ct": "Tournament", "open_spread": 0.0, "current_spread": 0.0, "open_total": 0.0, "current_total": 0.0, "ml_home": 650, "ml_away": 650, "no_vig_away": 50.0, "no_vig_home": 50.0, "verdict": "LEAN", "hit_prob": 62.0, "reason": "PGA field active.", "state": "pre", "clock": "", "h_score": "0", "a_score": "0", "h_rec": "", "a_rec": "", "linescore": ""})
            elif len(comps) >= 2:
                hc = next((c for c in comps if c.get("homeAway") == "home"), comps[0])
                ac = next((c for c in comps if c.get("homeAway") == "away"), comps[1])
                ht, at = (hc.get("team") or hc.get("athlete") or {}).get("displayName", "Home"), (ac.get("team") or ac.get("athlete") or {}).get("displayName", "Away")
                pair = f"{at.lower()}|{ht.lower()}"
                if pair in seen_pairs: continue
                seen_pairs.add(pair)
                gid = str(ev.get("id", f"{lg_code}_{ht}"))
                odds_obj = (comp.get("odds") or [{}])[0]
                sp, tot = safe_float(odds_obj.get("spread"), 0.0), safe_float(odds_obj.get("overUnder"), 0.0)
                mlh = safe_int((odds_obj.get("homeTeamOdds") or {}).get("moneyLine"), -110)
                mla = safe_int((odds_obj.get("awayTeamOdds") or {}).get("moneyLine"), -110)
                old = prev_games.get(gid, {})
                osp, otot = safe_float(old.get("open_spread"), sp), safe_float(old.get("open_total"), tot)
                sv = splits_store.get(gid) or splits_store.get(pair) or {}
                verdict, hit_prob, reason = evaluate_signal(lg_code, osp, sp, otot, tot, mlh, mla, sv)
                nv_away, nv_home = remove_vig_probs(mla, mlh)
                st_str = "Upcoming"
                try:
                    st_str = datetime.fromisoformat(ev.get("date", "").replace("Z", "+00:00")).astimezone(CT).strftime("%a %I:%M %p CT")
                except Exception:
                    pass
                linfo = espn_extras.get(gid) or espn_extras.get(pair) or {}
                all_games.append({
                    "id": gid, "league": lg_code, "home": ht, "away": at, "start_ct": st_str,
                    "open_spread": osp, "current_spread": sp, "open_total": otot, "current_total": tot,
                    "ml_home": mlh, "ml_away": mla, "no_vig_away": nv_away, "no_vig_home": nv_home,
                    "verdict": verdict, "hit_prob": hit_prob, "reason": reason,
                    "state": linfo.get("state", "pre"), "clock": linfo.get("clock", ""),
                    "h_score": linfo.get("h_score", "0"), "a_score": linfo.get("a_score", "0"),
                    "h_rec": linfo.get("h_rec", ""), "a_rec": linfo.get("a_rec", ""), "linescore": linfo.get("linescore", ""),
                })

    for g in all_games:
        tracker_rows.append({
            "date": now_ct.strftime("%Y-%m-%d"), "league": g["league"], "matchup": f"{g['away']} @ {g['home']}",
            "score": f"{g['a_score']}-{g['h_score']}" if g["state"] in ("in", "post") else "Pre",
            "line_score": g["linescore"], "no_vig_prob": f"{g['no_vig_away']}% / {g['no_vig_home']}%",
            "verdict": g["verdict"], "hit_prob": g["hit_prob"],
        })
    if tracker_rows:
        pd.DataFrame(tracker_rows).to_csv(LOG_FILE, index=False)

    payload = {"updated_ct": now_ct.strftime("%b %d • %I:%M %p CT"), "scanned_ts": time.time(), "games": all_games}
    with open(SLATE_FILE, "w") as f:
        json.dump(payload, f, indent=2)
    return payload

if __name__ == "__main__":
    run_scan()


