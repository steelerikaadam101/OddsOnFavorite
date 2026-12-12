import os, json, re
from datetime import datetime
import pytz
import requests
import pandas as pd
from bs4 import BeautifulSoup

CT = pytz.timezone("America/Chicago")
NOW_CT = datetime.now(CT)
ODDS_API_KEY = os.getenv("ODDS_API_KEY", "").strip()

LEAGUES = {
    "NFL":    {"espn": "football/nfl",                      "odds": "americanfootball_nfl",         "type": "team"},
    "NBA":    {"espn": "basketball/nba",                    "odds": "basketball_nba",               "type": "team"},
    "NHL":    {"espn": "hockey/nhl",                        "odds": "icehockey_nhl",                "type": "team"},
    "NCAAB":  {"espn": "basketball/mens-college-basketball","odds": "basketball_ncaab",            "type": "team"},
    "NCAAF":  {"espn": "football/college-football",         "odds": "americanfootball_ncaaf",       "type": "team"},
    "MLB":    {"espn": "baseball/mlb",                      "odds": "baseball_mlb",                 "type": "team"},
    "UFC":    {"espn": "mma/ufc",                           "odds": "mma_mixed_martial_arts",       "type": "indiv"},
    "TENNIS": {"espn": "tennis/atp",                        "odds": "tennis_atp_us_open",           "type": "indiv"},
    "GOLF":   {"espn": "golf/pga",                          "odds": "golf_pga_championship_winner", "type": "indiv"},
}

DATA_DIR = "data"
os.makedirs(DATA_DIR, exist_ok=True)
SLATE_FILE = os.path.join(DATA_DIR, "live_slate.json")
LOG_FILE = os.path.join(DATA_DIR, "results_log.csv")

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

def safe_get(url, params=None, timeout=12):
    try:
        r = requests.get(url, params=params, headers=HEADERS, timeout=timeout)
        if r.status_code == 200:
            return r
    except Exception:
        pass
    return None

def fetch_espn_scoreboard(league_key, espn_path):
    date_str = NOW_CT.strftime("%Y%m%d")
    url = f"https://espn.com{espn_path}/scoreboard"
    r = safe_get(url, {"dates": date_str, "limit": 200})
    if not r:
        return []
    data = r.json()
    games = []
    for ev in data.get("events", []):
        comp = ev.get("competitions", [{}])[0]
        competitors = comp.get("competitors", [])
        if len(competitors) < 2:
            continue
        home = next((c for c in competitors if c.get("homeAway") == "home"), competitors[0])
        away = next((c for c in competitors if c.get("homeAway") == "away"), competitors[1])
        start_utc = datetime.fromisoformat(ev["date"].replace("Z", "+00:00"))
        start_ct = start_utc.astimezone(CT)
        mins_to_start = (start_ct - NOW_CT).total_seconds() / 60.0

        neutral = comp.get("neutralSite", False)
        conf_comp = comp.get("conferenceCompetition", False)
        h_div = home.get("team", {}).get("divisionId")
        a_div = away.get("team", {}).get("divisionId")
        if neutral:
            matchup_tag = "NEUTRAL SITE"
        elif h_div and a_div and h_div == a_div:
            matchup_tag = "DIVISIONAL"
        elif conf_comp:
            matchup_tag = "CONFERENCE"
        else:
            matchup_tag = "NON-CONFERENCE"

        h_rec = next((s.get("summary", "") for s in home.get("records", []) if s.get("type") == "total"), "")
        a_rec = next((s.get("summary", "") for s in away.get("records", []) if s.get("type") == "total"), "")

        venue = comp.get("venue", {})
        indoor = venue.get("indoor", True)
        weather_info = {"tag": "DOME / INDOOR", "wind": 0, "temp": 70, "precip": 0}
        if not indoor and league_key in ("NFL", "NCAAF", "MLB"):
            weather_info = {"tag": "OUTDOOR • CLEAR", "wind": 6, "temp": 62, "precip": 0}

        h_lines = [ls.get("value", 0) for ls in home.get("linescores", [])]
        a_lines = [ls.get("value", 0) for ls in away.get("linescores", [])]

        injuries = fetch_game_injuries(espn_path, ev["id"])
        goalies = fetch_nhl_goalies(home["team"]["displayName"], away["team"]["displayName"]) if league_key == "NHL" else {}

        games.append({
            "game_id": ev["id"],
            "league": league_key,
            "away": away["team"]["displayName"],
            "home": home["team"]["displayName"],
            "away_abbr": away["team"].get("abbreviation", "AWY"),
            "home_abbr": home["team"].get("abbreviation", "HME"),
            "away_record": a_rec,
            "home_record": h_rec,
            "start_ct": start_ct.strftime("%Y-%m-%d %I:%M %p CT"),
            "start_iso": start_ct.isoformat(),
            "mins_to_start": round(mins_to_start, 1),
            "status": ev.get("status", {}).get("type", {}).get("state", "pre"),
            "away_score": int(away.get("score", 0) or 0),
            "home_score": int(home.get("score", 0) or 0),
            "away_linescores": a_lines,
            "home_linescores": h_lines,
            "matchup_tag": matchup_tag,
            "weather": weather_info,
            "injuries": injuries,
            "goalies": goalies,
        })
    return games

def fetch_game_injuries(espn_path, event_id):
    url = f"https://espn.com{espn_path}/summary"
    r = safe_get(url, {"event": event_id})
    out_list = []
    if not r:
        return out_list
    data = r.json()
    for team_inj in data.get("injuries", []):
        t_name = team_inj.get("team", {}).get("abbreviation", "")
        for item in team_inj.get("injuries", []):
            status = item.get("status", "")
            athlete = item.get("athlete", {})
            pos = athlete.get("position", {}).get("abbreviation", "")
            name = athlete.get("displayName", "")
            if status.upper() in ("OUT", "DOUBTFUL", "QUESTIONABLE"):
                impact = "HIGH STAR IMPACT" if pos in ("QB", "G", "PG", "C") else "STARTER IMPACT"
                out_list.append({"team": t_name, "player": name, "pos": pos, "status": status.upper(), "impact": impact})
    return out_list[:8]

def fetch_nhl_goalies(home_team, away_team):
    r = safe_get("https://dailyfaceoff.com")
    info = {"away_goalie": "TBD", "away_status": "UNCONFIRMED", "home_goalie": "TBD", "home_status": "UNCONFIRMED"}
    if not r:
        return info
    soup = BeautifulSoup(r.text, "html.parser")
    text = soup.get_text(" ", strip=True)
    for side, team in [("away", away_team.split()[-1]), ("home", home_team.split()[-1])]:
        if team in text:
            if "Confirmed" in text:
                info[f"{side}_status"] = "CONFIRMED"
            elif "Expected" in text or "Likely" in text:
                info[f"{side}_status"] = "EXPECTED"
    return info

def fetch_odds_api(odds_sport_key):
    if not ODDS_API_KEY:
        return {}
    url = f"https://the-odds-api.com{odds_sport_key}/odds"
    params = {
        "apiKey": ODDS_API_KEY,
        "regions": "us,us2",
        "markets": "h2h,spreads,totals",
        "oddsFormat": "american",
    }
    r = safe_get(url, params=params)
    if not r:
        return {}
    odds_map = {}
    for ev in r.json():
        key = f"{ev['away_team']}@{ev['home_team']}"
        book_data = {}
        for bm in ev.get("bookmakers", []):
            b_key = bm["key"]
            book_data[b_key] = {}
            for m in bm.get("markets", []):
                book_data[b_key][m["key"]] = m["outcomes"]
        odds_map[key] = book_data
    return odds_map

def scrape_splits_best_effort():
    splits = {"vsin": {}, "cleatz": {}, "dk": {}}
    urls = {
        "vsin": "https://vsin.com",
        "cleatz": "https://cleatz.com",
        "dk": "https://draftkings.com",
    }
    for src, url in urls.items():
        r = safe_get(url)
        if r:
            soup = BeautifulSoup(r.text, "html.parser")
            rows = soup.find_all("tr")
            for row in rows:
                txt = row.get_text(" ", strip=True)
                pcts = [int(x) for x in re.findall(r"(\d{1,3})%", txt) if 0 <= int(x) <= 100]
                if len(pcts) >= 2:
                    splits[src][txt[:40]] = {"bet_pct": pcts[0], "money_pct": pcts[1], "gap": pcts[1] - pcts[0]}
    return splits

def match_split_for_game(splits_dict, away_name, home_name):
    a_last = away_name.split()[-1].lower()
    h_last = home_name.split()[-1].lower()
    for k, v in splits_dict.items():
        kl = k.lower()
        if a_last in kl or h_last in kl:
            side = away_name if a_last in kl else home_name
            return {"side": side, "bet_pct": v["bet_pct"], "money_pct": v["money_pct"], "gap": v["gap"]}
    return {"side": home_name, "bet_pct": 50, "money_pct": 50, "gap": 0}

def american_to_prob(odds):
    if odds is None:
        return 50.0
    if odds < 0:
        return round((-odds) / (-odds + 100) * 100, 1)
    return round(100 / (odds + 100) * 100, 1)

def evaluate_game(game, odds_books, raw_splits, prior_slate):
    gid = game["game_id"]
    prev = prior_slate.get(gid, {})

    best_spread, best_total, best_ml_away, best_ml_home = -2.5, 218.5, +115, -135
    best_book = "DraftKings"
    for bk in ["circa", "draftkings", "fanduel", "betmgm", "caesars"]:
        if bk in odds_books:
            if "spreads" in odds_books[bk]:
                outs = odds_books[bk]["spreads"]
                home_o = next((o for o in outs if o["name"] == game["home"]), outs[0])
                best_spread = home_o.get("point", best_spread)
                best_book = bk.upper()
            if "totals" in odds_books[bk]:
                outs = odds_books[bk]["totals"]
                over_o = next((o for o in outs if o["name"] == "Over"), outs[0])
                best_total = over_o.get("point", best_total)
            if "h2h" in odds_books[bk]:
                outs = odds_books[bk]["h2h"]
                a_o = next((o for o in outs if o["name"] == game["away"]), outs[0])
