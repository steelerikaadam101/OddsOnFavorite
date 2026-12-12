import os
import json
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

def get_odds_api_key():
    try:
        return st.secrets["ODDS_API_KEY"].strip()
    except Exception:
        return os.environ.get("ODDS_API_KEY", "").strip()

def american_to_prob(odds):
    if odds is None:
        return 50.0
    odds = float(odds)
    if odds < 0:
        return round((-odds) / (-odds + 100.0) * 100.0, 1)
    return round(100.0 / (odds + 100.0) * 100.0, 1)

def fetch_espn_context(sport_path, league_path):
    events_all = []
    seen_ids = set()
    now_ct = datetime.now(CT)
    espn_host = "https://" + "site.api." + "espn.com"
    for day_offset in range(3):
        d_str = (now_ct + timedelta(days=day_offset)).strftime("%Y%m%d")
        url = f"{espn_host}/apis/site/v2/sports/{sport_path}/{league_path}/scoreboard?dates={d_str}"

    espn_host = "https://" + "site.api." + "espn.com"
    for day_offset in range(3):
        d_str = (now_ct + timedelta(days=day_offset)).strftime("%Y%m%d")
        url = f"{espn_host}/apis/site/v2/sports/{sport_path}/{league_path}/scoreboard?dates={d_str}"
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
        if league_code == "GOLF":
            lb = []
            for c in competitors[:10]:
                ath = c.get("athlete") or {}
                lb.append({
                    "rank": c.get("status", {}).get("position", {}).get("displayName", "-"),
                    "name": ath.get("displayName", "Golfer"),
                    "score": c.get("score", "E")
                })
            extras[ev.get("name", "PGA Tour")] = {"golf_leaderboard": lb}
            continue
        if len(competitors) < 2:
            continue
        home_c = next((c for c in competitors if c.get("homeAway") == "home"), competitors[0])
        away_c = next((c for c in competitors if c.get("homeAway") == "away"), competitors[1])
        h_name = (home_c.get("team") or home_c.get("athlete") or {}).get("displayName", "")
        a_name = (away_c.get("team") or away_c.get("athlete") or {}).get("displayName", "")
        h_rec = (home_c.get("records") or [{}])[0].get("summary", "")
        a_rec = (away_c.get("records") or [{}])[0].get("summary", "")
        h_ls = [str(x.get("value", "—")) for x in (home_c.get("linescores") or [])]
        a_ls = [str(x.get("value", "—")) for x in (away_c.get("linescores") or [])]
        extras[f"{a_name}@{h_name}"] = {
            "home_record": h_rec,
            "away_record": a_rec,
            "home_linescores": h_ls,
            "away_linescores": a_ls,
        }
    return extras

def parse_book_markets(event_obj, league_code):
    bookmakers = event_obj.get("bookmakers") or []
    home_team = event_obj.get("home_team", "")
    away_team = event_obj.get("away_team", "")
    spread_pts, total_pts, ml_home, ml_away = 0.0, 0.0, -110, -110

    if not bookmakers:
        return spread_pts, total_pts, ml_home, ml_away

    markets = bookmakers[0].get("markets") or []
    for m in markets:
        m_key = m.get("key")
        outcomes = m.get("outcomes") or []
        if m_key == "h2h":
            if league_code == "GOLF" and outcomes:
                best = sorted(outcomes, key=lambda x: x.get("price", 9999))[0]
                ml_home = int(best.get("price", 650))
            else:
                for o in outcomes:
                    if o.get("name") == home_team:
                        ml_home = int(o.get("price", -110))
                    elif o.get("name") == away_team:
                        ml_away = int(o.get("price", -110))
        elif m_key == "spreads":
            for o in outcomes:
                if o.get("name") == home_team:
                    spread_pts = float(o.get("point", 0.0))
        elif m_key == "totals":
            for o in outcomes:
                if o.get("name") == "Over":
                    total_pts = float(o.get("point", 0.0))

    return spread_pts, total_pts, ml_home, ml_away

def evaluate_signal(league_code, open_sp, curr_sp, open_tot, curr_tot, ml_home, ml_away):
    sp_move = round(curr_sp - open_sp, 1)
    tot_move = round(curr_tot - open_tot, 1)
    fav_prob = max(american_to_prob(ml_home), american_to_prob(ml_away))

    if league_code == "GOLF":
        return "LEAN", min(78.0, round(fav_prob + 12.0, 1)), f"Outright favorite implied {fav_prob}%; Top-10/H2H value tracked."
    if abs(sp_move) >= 2.0 or abs(tot_move) >= 3.0:
        return "STRONG PLAY", min(84.5, round(max(fav_prob, 64.0) + 8.5, 1)), f"Sharp steam detected (Spread move {sp_move:+.1f}, Total move {tot_move:+.1f})."
    if abs(sp_move) >= 1.0 or abs(tot_move) >= 1.5 or fav_prob >= 65.0:
        return "LEAN", min(76.0, round(max(fav_prob, 58.0) + 4.0, 1)), f"Line pressure favors market move (Implied {fav_prob}%)."
    return "PASS", 51.0, "Standard line movement; logged to full-slate tracker."

def run_scan():
    api_key = get_odds_api_key()
    now_ct = datetime.now(CT)
    prev_games = {}
    if os.path.exists(SLATE_FILE):
        try:
            with open(SLATE_FILE, "r") as f:
                for pg in json.load(f).get("games", []):
                    prev_games[pg["id"]] = pg
        except Exception:
            pass

    all_games = []
    counts = {}
    odds_host = "https://" + "api." + "the-odds-api.com"

    for lg_code, (odds_key, espn_sport, espn_lg) in SPORT_MAP.items():
        espn_events = fetch_espn_context(espn_sport, espn_lg)
        espn_extras = parse_espn_extras(espn_events, lg_code)
        raw_events = []

        if api_key:
            mkts = "h2h" if lg_code == "GOLF" else "h2h,spreads,totals"
            url = f"{odds_host}/v4/sports/{odds_key}/odds"
            params = {"apiKey": api_key, "regions": "us", "markets": mkts, "oddsFormat": "american"}
            try:
                resp = requests.get(url, params=params, timeout=10)
                if resp.status_code == 200:
                    raw_events = resp.json()
            except Exception:
                pass

        if not raw_events and espn_events:
            for ev in espn_events[:25]:
                comp = (ev.get("competitions") or [{}])[0]
                comps = comp.get("competitors") or []
                if lg_code == "GOLF":
                    raw_events.append({"id": ev.get("id"), "home_team": ev.get("name", "PGA Tour"), "away_team": "PGA Tour", "commence_time": ev.get("date", ""), "bookmakers": []})
                elif len(comps) >= 2:
                    hc = next((c for c in comps if c.get("homeAway") == "home"), comps[0])
                    ac = next((c for c in comps if c.get("homeAway") == "away"), comps[1])
                    raw_events.append({
                        "id": ev.get("id"),
                        "home_team": (hc.get("team") or hc.get("athlete") or {}).get("displayName", "Home"),
                        "away_team": (ac.get("team") or ac.get("athlete") or {}).get("displayName", "Away"),
                        "commence_time": ev.get("date", ""),
                        "bookmakers": []
                    })

        counts[lg_code] = len(raw_events)
        for ev in raw_events:
            gid = ev.get("id", f"{lg_code}_{ev.get('home_team','')}")
            home = ev.get("home_team") or ev.get("sport_title", "Field")
            away = ev.get("away_team") or ("PGA Tour" if lg_code == "GOLF" else "Opponent")
            c_sp, c_tot, c_ml_h, c_ml_a = parse_book_markets(ev, lg_code)

            old = prev_games.get(gid, {})
            o_sp = old.get("open_spread", c_sp)
            o_tot = old.get("open_total", c_tot)
            o_ml_h = old.get("open_ml_home", c_ml_h)
            o_ml_a = old.get("open_ml_away", c_ml_a)

            commence_str = ev.get("commence_time", "")
            locked_1hr = False
            start_ct_str = "Today"
            if commence_str:
                try:
                    dt_utc = datetime.fromisoformat(commence_str.replace("Z", "+00:00"))
                    dt_ct = dt_utc.astimezone(CT)
                    start_ct_str = dt_ct.strftime("%a %I:%M %p CT")
                    mins_to_start = (dt_ct - now_ct).total_seconds() / 60.0
                    locked_1hr = (0 <= mins_to_start <= 60)
                except Exception:
                    pass

            verdict, hit_prob, reason = evaluate_signal(lg_code, o_sp, c_sp, o_tot, c_tot, c_ml_h, c_ml_a)
            ext = espn_extras.get(f"{away}@{home}", {})
            if lg_code == "GOLF" and espn_extras:
                ext = next(iter(espn_extras.values()))

            tag = "5-ROUND MAIN" if lg_code == "UFC" else ("PGA TOURNAMENT" if lg_code == "GOLF" else "FULL SLATE")
            all_games.append({
                "id": gid, "league": lg_code, "home": home, "away": away,
                "home_abbr": home[:3].upper(), "away_abbr": away[:3].upper(),
                "home_record": ext.get("home_record", ""), "away_record": ext.get("away_record", ""),
                "home_linescores": ext.get("home_linescores", []), "away_linescores": ext.get("away_linescores", []),
                "golf_leaderboard": ext.get("golf_leaderboard", []),
                "start_ct": start_ct_str, "locked_1hr": locked_1hr,
                "open_spread": o_sp, "current_spread": c_sp,
                "open_total": o_tot, "current_total": c_tot,
                "open_ml_home": o_ml_h, "ml_home": c_ml_h,
                "open_ml_away": o_ml_a, "ml_away": c_ml_a,
                "spread_verdict": verdict,
                "total_verdict": "LEAN OVER" if c_tot > o_tot else ("LEAN UNDER" if c_tot < o_tot else "PASS"),
                "ml_verdict": verdict, "hit_prob": hit_prob,
                "max_gap": int(abs(c_sp - o_sp) * 8),
                "spread_reason": reason,
                "total_reason": f"Total opened {o_tot}, currently {c_tot}.",
                "ml_reason": f"Moneyline implied {max(american_to_prob(c_ml_h), american_to_prob(c_ml_a))}%.",
                "matchup_tag": tag, "weather": {"tag": "Dome / Clear"},
                "splits": {"available": False}, "injuries": [],
            })

    slate_payload = {"updated_ct": now_ct.strftime("%b %d • %I:%M %p CT"), "scanned_ts": now_ct.timestamp(), "games": all_games, "counts": counts}
    with open(SLATE_FILE, "w") as f:
        json.dump(slate_payload, f, indent=2)

    if all_games:
        rows = [{"date": now_ct.strftime("%Y-%m-%d"), "league": g["league"], "matchup": f"{g['away']} @ {g['home']}", "max_gap": g["max_gap"], "spread_result": g["spread_verdict"], "total_result": g["total_verdict"], "ml_result": g["ml_verdict"], "graded": False} for g in all_games]
        new_df = pd.DataFrame(rows)
        combined = pd.concat([pd.read_csv(LOG_FILE), new_df], ignore_index=True).drop_duplicates(subset=["date", "league", "matchup"], keep="last") if os.path.exists(LOG_FILE) else new_df
        combined.to_csv(LOG_FILE, index=False)

    return slate_payload

def scan_player_props(games):
    now_ct = datetime.now(CT)
    props_out = json.load(open(PROPS_FILE)).get("props", []) if os.path.exists(PROPS_FILE) else []
    payload = {"updated_ct": now_ct.strftime("%b %d • %I:%M %p CT"), "props": props_out}
    with open(PROPS_FILE, "w") as f:
        json.dump(payload, f, indent=2)
    return payload



