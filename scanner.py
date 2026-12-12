import os, json, re, base64
from datetime import datetime, timedelta
import pytz
import requests
import pandas as pd
from bs4 import BeautifulSoup

CT = pytz.timezone("America/Chicago")
DATA_DIR = "data"
os.makedirs(DATA_DIR, exist_ok=True)
SLATE_FILE = os.path.join(DATA_DIR, "live_slate.json")
LOG_FILE = os.path.join(DATA_DIR, "results_log.csv")
MANUAL_SPLITS_FILE = os.path.join(DATA_DIR, "manual_splits.json")

ESPN_BASE = base64.b64decode("aHR0cHM6Ly9zaXRlLmFwaS5lc3BuLmNvbS9hcGlzL3NpdGUvdjIvc3BvcnRz").decode()
ODDS_BASE = base64.b64decode("aHR0cHM6Ly9hcGkudGhlLW9kZHMtYXBpLmNvbS92NC9zcG9ydHM=").decode()
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

LEAGUES = {
    "NFL":    {"espn": "football/nfl",                       "odds": "americanfootball_nfl"},
    "NBA":    {"espn": "basketball/nba",                     "odds": "basketball_nba"},
    "NHL":    {"espn": "hockey/nhl",                         "odds": "icehockey_nhl"},
    "NCAAB":  {"espn": "basketball/mens-college-basketball", "odds": "basketball_ncaab"},
    "NCAAF":  {"espn": "football/college-football",          "odds": "americanfootball_ncaaf"},
    "MLB":    {"espn": "baseball/mlb",                       "odds": "baseball_mlb"},
    "UFC":    {"espn": "mma/ufc",                            "odds": "mma_mixed_martial_arts"},
    "TENNIS": {"espn": "tennis/atp",                         "odds": "tennis_atp_us_open"},
    "GOLF":   {"espn": "golf/pga",                           "odds": "golf_pga_championship_winner"},
}

def get_api_key():
    key = os.getenv("ODDS_API_KEY", "").strip()
    if not key:
        try:
            import streamlit as st
            key = str(st.secrets.get("ODDS_API_KEY", "")).strip()
        except Exception:
            pass
    return key

def safe_get(url, params=None, timeout=12):
    try:
        r = requests.get(url, params=params, headers=HEADERS, timeout=timeout)
        if r.status_code == 200:
            return r
    except Exception:
        pass
    return None

def parse_split_text_block(raw_text):
    parsed = {}
    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
    for i, ln in enumerate(lines):
        window = " ".join(lines[i:min(len(lines), i + 3)])
        pcts = [int(x) for x in re.findall(r"(\d{1,3})%", window) if 0 <= int(x) <= 100]
        if len(pcts) >= 2:
            clean_name = re.sub(r"[^A-Za-z0-9\s\.\-]", "", ln).strip()
            if len(clean_name) >= 3:
                sp_bet, sp_mon = pcts[0], pcts[1]
                tot_bet, tot_mon = (pcts[2], pcts[3]) if len(pcts) >= 4 else (None, None)
                ml_bet, ml_mon = (pcts[4], pcts[5]) if len(pcts) >= 6 else (None, None)
                parsed[clean_name.lower()] = {
                    "label": clean_name[:35],
                    "spread": {"bet": sp_bet, "money": sp_mon, "gap": sp_mon - sp_bet},
                    "total":  {"bet": tot_bet, "money": tot_mon, "gap": (tot_mon - tot_bet) if tot_mon is not None else None},
                    "ml":     {"bet": ml_bet, "money": ml_mon, "gap": (ml_mon - ml_bet) if ml_mon is not None else None},
                }
    return parsed

def save_manual_splits(source_key, raw_text):
    os.makedirs(DATA_DIR, exist_ok=True)
    existing = {}
    if os.path.exists(MANUAL_SPLITS_FILE):
        with open(MANUAL_SPLITS_FILE, "r") as f:
            existing = json.load(f)
    existing[source_key] = parse_split_text_block(raw_text)
    with open(MANUAL_SPLITS_FILE, "w") as f:
        json.dump(existing, f, indent=2)
    return len(existing[source_key])

def fetch_espn_scoreboard(league_key, espn_path, now_ct):
    url = f"{ESPN_BASE}/{espn_path}/scoreboard"
    params = {"limit": 300}
    if league_key in ("NFL", "NCAAF"):
        pass
    elif league_key in ("UFC", "TENNIS", "GOLF"):
        end_str = (now_ct + timedelta(days=7)).strftime("%Y%m%d")
        params["dates"] = f"{now_ct.strftime('%Y%m%d')}-{end_str}"
    else:
        params["dates"] = now_ct.strftime("%Y%m%d")
    if league_key == "NCAAB":
        params["groups"] = "50"
    r = safe_get(url, params)
    if not r:
        return []
    games = []
    for ev in r.json().get("events", []):
        if league_key == "GOLF":
            comp = (ev.get("competitions") or [{}])[0]
            competitors = comp.get("competitors", [])
            if not competitors:
                continue
            top_players = []
            for idx_p, p in enumerate(competitors[:12], start=1):
                ath = p.get("athlete") or {}
                p_name = ath.get("displayName", f"Golfer {idx_p}")
                sc = p.get("score", "E")
                top_players.append({"rank": idx_p, "name": p_name, "score": str(sc)})
            p1 = top_players[0]["name"] if len(top_players) > 0 else "Tournament Field"
            p2 = top_players[1]["name"] if len(top_players) > 1 else "Top Contenders"
            start_ct = datetime.fromisoformat(ev["date"].replace("Z", "+00:00")).astimezone(CT)
            mins_to_start = (start_ct - now_ct).total_seconds() / 60.0
            games.append({
                "game_id": ev["id"], "league": "GOLF",
                "away": ev.get("name", "PGA Tour Event"), "home": f"Leader: {p1}",
                "away_abbr": "PGA", "home_abbr": p1.split()[-1].upper()[:4],
                "away_record": f"Field: {len(competitors)}", "home_record": top_players[0]["score"],
                "start_ct": start_ct.strftime("%a %b %d • %I:%M %p CT"),
                "mins_to_start": round(mins_to_start, 1),
                "status": ev.get("status", {}).get("type", {}).get("state", "pre"),
                "away_score": 0, "home_score": 0,
                "away_linescores": [], "home_linescores": [],
                "matchup_tag": "PGA TOURNAMENT • OUTRIGHT / TOP-10 / H2H",
                "weather": {"tag": "OUTDOOR • COURSE WIND / TEE TIMES"},
                "espn_spread": 0.0, "espn_total": 70.5,
                "golf_leaderboard": top_players,
                "injuries": [], "goalies": {},
            })
            continue

        for comp in ev.get("competitions", []):
            competitors = comp.get("competitors", [])
            if len(competitors) < 2:
                continue
            home = next((c for c in competitors if c.get("homeAway") == "home"), competitors[0])
            away = next((c for c in competitors if c.get("homeAway") == "away"), competitors[1])
            h_obj = home.get("team") or home.get("athlete") or {}
            a_obj = away.get("team") or away.get("athlete") or {}
            h_name, a_name = h_obj.get("displayName", ""), a_obj.get("displayName", "")
            if not h_name or not a_name:
                continue
            start_ct = datetime.fromisoformat(comp.get("date", ev["date"]).replace("Z", "+00:00")).astimezone(CT)
            mins_to_start = (start_ct - now_ct).total_seconds() / 60.0
            neutral = comp.get("neutralSite", False)
            conf_comp = comp.get("conferenceCompetition", False)
            h_div, a_div = h_obj.get("divisionId"), a_obj.get("divisionId")
            if league_key == "UFC":
                sched_rds = comp.get("format", {}).get("regulation", {}).get("periods", 3)
                matchup_tag = f"UFC • {sched_rds}-ROUND BOUT"
            elif league_key == "TENNIS":
                surf = comp.get("venue", {}).get("surface", "HARD COURT")
                matchup_tag = f"ATP / WTA • {str(surf).upper()}"
            elif neutral:
                matchup_tag = "NEUTRAL SITE"
            elif h_div and a_div and h_div == a_div:
                matchup_tag = "DIVISIONAL"
            elif conf_comp:
                matchup_tag = "CONFERENCE"
            else:
                matchup_tag = "NON-CONFERENCE"

            h_rec = next((s.get("summary", "") for s in home.get("records", []) if s.get("type") == "total"), "")
            a_rec = next((s.get("summary", "") for s in away.get("records", []) if s.get("type") == "total"), "")
            indoor = comp.get("venue", {}).get("indoor", True)
            espn_odds = (comp.get("odds") or [{}])[0]
            games.append({
                "game_id": comp.get("id", ev["id"]), "league": league_key, "away": a_name, "home": h_name,
                "away_abbr": a_obj.get("abbreviation", a_name.split()[-1].upper()[:4]),
                "home_abbr": h_obj.get("abbreviation", h_name.split()[-1].upper()[:4]),
                "away_record": a_rec, "home_record": h_rec, "start_ct": start_ct.strftime("%a %b %d • %I:%M %p CT"),
                "mins_to_start": round(mins_to_start, 1), "status": comp.get("status", ev.get("status", {})).get("type", {}).get("state", "pre"),
                "away_score": int(away.get("score", 0) or 0), "home_score": int(home.get("score", 0) or 0),
                "away_linescores": [ls.get("value", 0) for ls in away.get("linescores", [])],
                "home_linescores": [ls.get("value", 0) for ls in home.get("linescores", [])],
                "matchup_tag": matchup_tag, "weather": {"tag": "OCTAGON / INDOOR" if league_key == "UFC" else ("DOME / INDOOR" if indoor else "OUTDOOR • CLEAR")},
                "espn_spread": espn_odds.get("spread"), "espn_total": espn_odds.get("overUnder"),
                "injuries": [] if league_key in ("UFC", "TENNIS") else fetch_game_injuries(espn_path, ev["id"]),
                "goalies": fetch_nhl_goalies(h_name, a_name) if league_key == "NHL" else {},
            })
    return games

def fetch_game_injuries(espn_path, event_id):
    r = safe_get(f"{ESPN_BASE}/{espn_path}/summary", {"event": event_id})
    out_list = []
    if not r:
        return out_list
    for team_inj in r.json().get("injuries", []):
        t_name = team_inj.get("team", {}).get("abbreviation", "")
        for item in team_inj.get("injuries", []):
            status = item.get("status", "").upper()
            athlete = item.get("athlete", {})
            pos = athlete.get("position", {}).get("abbreviation", "")
            if status in ("OUT", "DOUBTFUL", "QUESTIONABLE"):
                impact = "HIGH STAR IMPACT" if pos in ("QB", "G", "PG", "C") else "STARTER IMPACT"
                out_list.append({"team": t_name, "player": athlete.get("displayName", ""), "pos": pos, "status": status, "impact": impact})
    return out_list[:8]

def fetch_nhl_goalies(home_team, away_team):
    goalie_url = base64.b64decode("aHR0cHM6Ly93d3cuZGFpbHlmYWNlb2ZmLmNvbS9zdGFydGluZy1nb2FsaWVzLw==").decode()
    r = safe_get(goalie_url)
    info = {"away_status": "UNCONFIRMED", "home_status": "UNCONFIRMED"}
    if not r:
        return info
    text = BeautifulSoup(r.text, "html.parser").get_text(" ", strip=True)
    for side, team in [("away", away_team.split()[-1]), ("home", home_team.split()[-1])]:
        if team in text:
            info[f"{side}_status"] = "CONFIRMED" if "Confirmed" in text else ("EXPECTED" if "Expected" in text else "UNCONFIRMED")
    return info

def fetch_odds_api(odds_sport_key):
    api_key = get_api_key()
    if not api_key:
        return {}
    mkts = "h2h" if "golf" in odds_sport_key else ("h2h,totals" if "mma" in odds_sport_key else "h2h,spreads,totals")
    r = safe_get(f"{ODDS_BASE}/{odds_sport_key}/odds", {"apiKey": api_key, "regions": "us,us2", "markets": mkts, "oddsFormat": "american"})
    if not r:
        return {}
    odds_map = {}
    for ev in r.json():
        odds_map[f"{ev['away_team']}@{ev['home_team']}"] = {bm["key"]: {m["key"]: m["outcomes"] for m in bm.get("markets", [])} for bm in ev.get("bookmakers", [])}
    return odds_map

def scrape_splits_best_effort():
    splits = {"vsin": {}, "cleatz": {}, "dk": {}}
    urls = {
        "vsin": base64.b64decode("aHR0cHM6Ly9kYXRhLnZzaW4uY29tL2JldHRpbmctc3BsaXRzLz9zb3VyY2U9Q0lSQ0E=").decode(),
        "cleatz": base64.b64decode("aHR0cHM6Ly9jbGVhdHouY29tLw==").decode(),
        "dk": base64.b64decode("aHR0cHM6Ly9ka25ldHdvcmsuZHJhZnRraW5ncy5jb20vZHJhZnRraW5ncy1zcG9ydHNib29rLWJldHRpbmctc3BsaXRzLw==").decode(),
    }
    for src, url in urls.items():
        r = safe_get(url)
        if r:
            soup = BeautifulSoup(r.text, "html.parser")
            rows_text = "\n".join([tr.get_text(" ", strip=True) for tr in soup.find_all("tr")])
            splits[src] = parse_split_text_block(rows_text)

    if os.path.exists(MANUAL_SPLITS_FILE):
        with open(MANUAL_SPLITS_FILE, "r") as f:
            manual_data = json.load(f)
        for src in ("vsin", "cleatz", "dk"):
            if manual_data.get(src):
                splits[src].update(manual_data[src])
    return splits

def match_split_for_game(splits_dict, away_name, home_name, market="spread"):
    a_last, h_last = away_name.split()[-1].lower(), home_name.split()[-1].lower()
    for k, v in splits_dict.items():
        if a_last in k or h_last in k:
            side = away_name if a_last in k else home_name
            other_side = home_name if side == away_name else away_name
            m_data = v.get(market) or v.get("spread") or {}
            bet_p, mon_p = m_data.get("bet"), m_data.get("money")
            if bet_p is not None and mon_p is not None:
                gap = mon_p - bet_p
                if gap < 0:
                    side = other_side
                    bet_p = 100 - bet_p
                    mon_p = 100 - mon_p
                    gap = mon_p - bet_p
                return {"live": True, "side": side, "bet_pct": bet_p, "money_pct": mon_p, "gap": gap}
    return {"live": False, "side": home_name, "bet_pct": None, "money_pct": None, "gap": 0}

def american_to_prob(odds):
    if odds is None:
        return 50.0
    return round((-odds) / (-odds + 100) * 100, 1) if odds < 0 else round(100 / (odds + 100) * 100, 1)
def evaluate_game(game, odds_books, raw_splits, prior_slate, now_ct):
    prev = prior_slate.get(game["game_id"], {})
    lg = game["league"]
    is_ufc = (lg == "UFC")
    is_tennis = (lg == "TENNIS")
    is_golf = (lg == "GOLF")

    default_rounds = 4.5 if "5-ROUND" in game["matchup_tag"] else 2.5
    default_totals = {"NHL": 6.0, "MLB": 8.5, "NFL": 44.5, "NCAAF": 51.5, "NBA": 224.5, "NCAAB": 144.5, "UFC": default_rounds, "TENNIS": 22.5, "GOLF": 70.5}
    default_spread = 0.0 if (is_ufc or is_golf) else (-2.5 if is_tennis else (-1.5 if lg in ("NHL", "MLB") else -3.0))

    best_spread = game.get("espn_spread") if game.get("espn_spread") is not None else default_spread
    best_total = game.get("espn_total") if game.get("espn_total") is not None else default_totals.get(lg, 0.0)
    best_ml_away = +120 if is_tennis else (+135 if is_ufc else +115)
    best_ml_home = +650 if is_golf else (-145 if is_tennis else (-160 if is_ufc else -135))
    best_book = "ESPN / Consensus"

    for bk in ["circa", "draftkings", "fanduel", "betmgm", "caesars"]:
        if bk in odds_books:
            best_book = bk.upper()
            if "spreads" in odds_books[bk] and not (is_ufc or is_golf):
                outs = odds_books[bk]["spreads"]
                best_spread = next((o for o in outs if o["name"] == game["home"]), outs[0]).get("point", best_spread)
            if "totals" in odds_books[bk] and not is_golf:
                outs = odds_books[bk]["totals"]
                best_total = next((o for o in outs if o["name"] == "Over"), outs[0]).get("point", best_total)
            if "h2h" in odds_books[bk]:
                outs = odds_books[bk]["h2h"]
                best_ml_away = next((o for o in outs if o["name"] == game["away"]), outs[0]).get("price", best_ml_away)
                best_ml_home = next((o for o in outs if o["name"] == game["home"]), outs[-1]).get("price", best_ml_home)
            break

    open_spread = prev.get("open_spread", best_spread)
    open_total = prev.get("open_total", best_total)
    open_ml_away = prev.get("open_ml_away", best_ml_away)
    open_ml_home = prev.get("open_ml_home", best_ml_home)

    sp_splits = {src: match_split_for_game(raw_splits[src], game["away"], game["home"], "ml" if (is_ufc or is_golf) else "spread") for src in ("vsin", "cleatz", "dk")}
    tot_splits = {src: match_split_for_game(raw_splits[src], game["away"], game["home"], "total") for src in ("vsin", "cleatz", "dk")}
    ml_splits = {src: match_split_for_game(raw_splits[src], game["away"], game["home"], "ml") for src in ("vsin", "cleatz", "dk")}

    max_gap = max(sp_splits["vsin"]["gap"], sp_splits["cleatz"]["gap"], sp_splits["dk"]["gap"])
    star_inj = any(i["impact"] == "HIGH STAR IMPACT" and i["status"] in ("OUT", "QUESTIONABLE") for i in game["injuries"])
    goalie_warn = lg == "NHL" and game["goalies"].get("home_status") == "UNCONFIRMED"

    if star_inj or goalie_warn:
        verdict, reason = "ALERT / WAIT", f"Injury/Goalie flag active despite {max_gap:+d}% gap. Wait for warmup confirmation."
    elif sp_splits["vsin"]["gap"] >= 20 and (best_ml_home != open_ml_home if (is_ufc or is_golf) else best_spread != open_spread):
        verdict, reason = "STRONG PLAY", f"#1 VSiN (Circa) {sp_splits['vsin']['gap']:+d}% sharp gap on {sp_splits['vsin']['side']} + confirmed steam on {best_book}."
    elif max_gap >= 15:
        verdict, reason = "LEAN", f"Positive {max_gap:+d}% sharp handle gap detected on {sp_splits['vsin']['side']} ({best_book})."
    else:
        verdict, reason = "PASS", "No strong sharp handle divergence yet (or paste splits above if source blocked)."

    hit_prob = min(88.0, max(51.0, round(52.4 + (max_gap * 0.45), 1)))
    unit_lbl = "Rounds" if is_ufc else ("Games" if is_tennis else ("Round Score" if is_golf else "Total"))
    return {
        **game, "open_spread": open_spread, "current_spread": best_spread,
        "open_total": open_total, "current_total": best_total,
        "open_ml_away": open_ml_away, "open_ml_home": open_ml_home,
        "ml_away": best_ml_away, "ml_home": best_ml_home, "best_book": best_book,
        "splits": sp_splits, "total_splits": tot_splits, "ml_splits": ml_splits,
        "max_gap": max_gap, "spread_verdict": verdict, "spread_reason": reason,
        "total_verdict": "LEAN OVER" if best_total > open_total else ("LEAN UNDER" if best_total < open_total else "PASS"),
        "total_reason": f"{unit_lbl} opened {open_total}, now {best_total}. Weather: {game['weather']['tag']}.",
        "ml_verdict": "LEAN ML" if max_gap >= 15 and not star_inj else "PASS",
        "ml_reason": f"{game['away_abbr']} ML: {open_ml_away:+d} -> {best_ml_away:+d} ({american_to_prob(best_ml_away)}%) | {game['home_abbr']} ML: {open_ml_home:+d} -> {best_ml_home:+d} ({american_to_prob(best_ml_home)}%).",
        "hit_prob": hit_prob, "locked_1hr": (0 <= game["mins_to_start"] <= 65) or prev.get("locked_1hr", False),
        "last_scanned": now_ct.strftime("%I:%M %p CT"),
    }

def run_scan(manual=False):
    now_ct = datetime.now(CT)
    os.makedirs(DATA_DIR, exist_ok=True)
    prior_slate = {}
    if os.path.exists(SLATE_FILE):
        with open(SLATE_FILE, "r") as f:
            prior_slate = {g["game_id"]: g for g in json.load(f).get("games", [])}
    is_morning = (now_ct.hour == 7)
    raw_splits = scrape_splits_best_effort()
    all_games = []
    for lg, cfg in LEAGUES.items():
        espn_games = fetch_espn_scoreboard(lg, cfg["espn"], now_ct)
        if not espn_games:
            continue
        needs_odds = manual or is_morning or any(0 <= g["mins_to_start"] <= 65 for g in espn_games)
        odds_map = fetch_odds_api(cfg["odds"]) if needs_odds else {}
        for g in espn_games:
            all_games.append(evaluate_game(g, odds_map.get(f"{g['away']}@{g['home']}", {}), raw_splits, prior_slate, now_ct))
    with open(SLATE_FILE, "w") as f:
        json.dump({"updated_ct": now_ct.strftime("%Y-%m-%d %I:%M %p CT"), "games": all_games}, f, indent=2)
    if all_games:
        rows = [{
            "date": now_ct.strftime("%Y-%m-%d"), "game_id": g["game_id"], "league": g["league"],
            "matchup": f"{g['away']} @ {g['home']}", "matchup_tag": g["matchup_tag"], "weather": g["weather"]["tag"],
            "vsin_gap": g["splits"]["vsin"]["gap"], "cleatz_gap": g["splits"]["cleatz"]["gap"], "dk_gap": g["splits"]["dk"]["gap"],
            "max_gap": g["max_gap"], "open_spread": g["open_spread"], "spread": g["current_spread"],
            "open_total": g["open_total"], "total": g["current_total"],
            "open_ml_home": g["open_ml_home"], "ml_home": g["ml_home"],
            "verdict": g["spread_verdict"], "hit_prob": g["hit_prob"], "status": g["status"],
            "away_score": g["away_score"], "home_score": g["home_score"], "graded": False,
            "spread_result": "PENDING", "total_result": "PENDING", "ml_result": "PENDING",
        } for g in all_games]
        new_df = pd.DataFrame(rows)
        combined = pd.concat([pd.read_csv(LOG_FILE, dtype={"game_id": str}), new_df]).drop_duplicates(subset=["game_id"], keep="last") if os.path.exists(LOG_FILE) else new_df
        combined.to_csv(LOG_FILE, index=False)
    return len(all_games)

if __name__ == "__main__":
    run_scan()


