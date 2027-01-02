import json
import os
import streamlit as st
if os.path.exists(".streamlit/secrets.toml") or os.path.exists(os.path.expanduser("~/.streamlit/secrets.toml")): os.environ.update({k: str(st.secrets[k]) for k in ("ODDS_API_KEY", "TEST_MODE") if k in st.secrets})

from datetime import datetime
from typing import Any, Dict, List, Optional
import requests

from base_sport import analyze_three_wave_movement, apply_daily_slate_exposure_cap, remove_vig_two_way
from database import TEST_MODE, get_connection, init_db
from sports.cbb import evaluate_cbb_matchup
from sports.cfb import evaluate_cfb_matchup
from sports.golf import evaluate_golf_matchup
from sports.mlb import evaluate_mlb_matchup, evaluate_mlb_player_prop
from sports.mma import evaluate_mma_matchup
from sports.nba import evaluate_nba_matchup, evaluate_nba_player_prop
from sports.nfl import evaluate_nfl_matchup, evaluate_nfl_player_prop
from sports.nhl import evaluate_nhl_matchup, evaluate_nhl_player_prop
from sports.tennis import evaluate_tennis_matchup
from team_mapper import make_event_id

ODDS_API_BASE = "https://api.the-odds-api.com"

# Active months per sport (1=Jan .. 12=Dec) to automatically skip off-season sports
SPORT_ACTIVE_MONTHS = {"NFL": set([1,2,8,9,10,11,12]), "CFB": set([1,8,9,10,11,12]), "NBA": set([1,2,3,4,5,6,10,11,12]), "CBB": set([1,2,3,4,11,12]), "NHL": set([1,2,3,4,5,6,10,11,12]), "MLB": set([3,4,5,6,7,8,9,10]), "MMA": set(range(1,13)), "TENNIS": set(range(1,13)), "GOLF": set(range(1,13))}

ODDS_API_SPORT_KEYS: Dict[str, str] = {
    "NFL": "americanfootball_nfl",
    "CFB": "americanfootball_ncaaf",
    "NBA": "basketball_nba",
    "CBB": "basketball_ncaab",
    "NHL": "icehockey_nhl",
    "MLB": "baseball_mlb",
    "MMA": "mma_mixed_martial_arts",
    "TENNIS": "tennis_atp_french_open",
    "GOLF": "golf_pga_championship_winner",
}

SPORT_EVALUATORS = {
    "NFL": evaluate_nfl_matchup,
    "CFB": evaluate_cfb_matchup,
    "NBA": evaluate_nba_matchup,
    "CBB": evaluate_cbb_matchup,
    "NHL": evaluate_nhl_matchup,
    "MLB": evaluate_mlb_matchup,
    "MMA": evaluate_mma_matchup,
    "TENNIS": evaluate_tennis_matchup,
    "GOLF": evaluate_golf_matchup,
}

def is_sport_in_season(sport: str, ref_date: Optional[datetime] = None) -> bool:
    dt = ref_date or datetime.utcnow()
    months = SPORT_ACTIVE_MONTHS.get(sport.strip().upper(), [])
    return dt.month in months

def check_credit_circuit_breaker(remaining_credits: Optional[int], wave: str) -> Dict[str, Any]:
    """
    Reads live remaining credits from API response headers and scales back to 2 waves
    (skipping Wave 2 Afternoon check) if remaining credits drop near the monthly ceiling.
    """
    if remaining_credits is None:
        return {"allow_scan": True, "scaled_mode": False, "remaining": None}
    if remaining_credits < 600:
        return {"allow_scan": False, "scaled_mode": True, "remaining": remaining_credits}
    if remaining_credits < 2500 and wave.upper() == "AFTERNOON":
        return {"allow_scan": False, "scaled_mode": True, "remaining": remaining_credits}
    return {"allow_scan": True, "scaled_mode": remaining_credits < 2500, "remaining": remaining_credits}

def trigger_late_injury_reset(event_id: str, reason: str, db_path=None) -> None:
    """Resets market movement score to 0 if star injury/withdrawal breaks within 2 hours of start."""
    now = datetime.utcnow().isoformat()
    with get_connection(db_path) as conn:
        conn.execute("""
            UPDATE games
            SET late_injury_reset_at = ?,
                spread_move_total = 0.0,
                total_move_total = 0.0,
                ml_prob_move_home = 0.0,
                steam_flag = 'RESET_2HR_INJURY',
                rlm_flag = NULL,
                updated_at = ?
            WHERE event_id = ?;
        """, (f"{now} ({reason})", now, event_id))
        conn.commit()

def _build_test_mode_slate(game_date: str) -> List[Dict[str, Any]]:
    """Generates a clean multi-sport sample slate for 3-wave simulation in TEST_MODE = True ($0 cost)."""
    return [
        {
            "sport": "NFL", "game_date": game_date, "away_team": "Packers", "home_team": "Bears",
            "is_outdoor": 1, "weather": {"wind_mph": 13, "temp_f": 34},
            "morning": {"spread_home": 2.5, "spread_home_odds": -110, "spread_away_odds": -110, "total": 45.0, "over_odds": -110, "under_odds": -110, "ml_home": 125, "ml_away": -145, "sharp_ml_home": 122, "sharp_ml_away": -138},
            "afternoon": {"spread_home": 3.0, "spread_home_odds": -108, "spread_away_odds": -112, "total": 44.5, "over_odds": -110, "under_odds": -110, "ml_home": 135, "ml_away": -155, "sharp_ml_home": 130, "sharp_ml_away": -148},
            "pregame": {"spread_home": 3.0, "spread_home_odds": -105, "spread_away_odds": -115, "total": 44.0, "over_odds": -110, "under_odds": -110, "ml_home": 140, "ml_away": -162, "sharp_ml_home": 136, "sharp_ml_away": -154},
            "home_stats": {"season_net_epa": -0.02, "fpi_rating": -1.5, "pts_for_pg": 20.5, "pts_against_pg": 22.0},
            "away_stats": {"season_net_epa": 0.11, "fpi_rating": 4.2, "pts_for_pg": 25.5, "pts_against_pg": 19.5},
        },
        {
            "sport": "NBA", "game_date": game_date, "away_team": "Celtics", "home_team": "Bucks",
            "is_outdoor": 0,
                "is_neutral_site": int(__import__("venues").resolve_venue_and_neutral(
                    sport,
                    ev.get("home_team", "Home"),
                    ev.get("away_team", "Away"),
                    (
                        __import__("datetime").datetime.fromisoformat(ev["commence_time"].replace("Z", "+00:00"))
                        .astimezone(__import__("zoneinfo").ZoneInfo("America/Chicago")).strftime("%Y-%m-%d")
                        if ev.get("commence_time") else ""
                    ),
                )[1]), "weather": {},
            "morning": {"spread_home": 2.5, "spread_home_odds": -110, "spread_away_odds": -110, "total": 227.0, "over_odds": -110, "under_odds": -110, "ml_home": 118, "ml_away": -138, "sharp_ml_home": 114, "sharp_ml_away": -130},
            "afternoon": {"spread_home": 2.0, "spread_home_odds": -110, "spread_away_odds": -110, "total": 228.0, "over_odds": -110, "under_odds": -110, "ml_home": 110, "ml_away": -130, "sharp_ml_home": 108, "sharp_ml_away": -122},
            "pregame": {"spread_home": 1.5, "spread_home_odds": -110, "spread_away_odds": -110, "total": 228.5, "over_odds": -110, "under_odds": -110, "ml_home": 105, "ml_away": -125, "sharp_ml_home": 102, "sharp_ml_away": -116},
            "home_stats": {"season_net_rtg": 4.5, "ortg": 117.5, "drtg": 113.0, "season_pace": 100.2},
            "away_stats": {"season_net_rtg": 6.8, "ortg": 119.0, "drtg": 112.2, "season_pace": 99.4},
        },
        {
            "sport": "NHL", "game_date": game_date, "away_team": "Avalanche", "home_team": "Wild",
            "is_outdoor": 0, "weather": {},
            "morning": {"spread_home": 1.5, "spread_home_odds": -155, "spread_away_odds": 135, "total": 6.0, "over_odds": -115, "under_odds": -105, "ml_home": 115, "ml_away": -135, "sharp_ml_home": 112, "sharp_ml_away": -126},
            "afternoon": {"spread_home": 1.5, "spread_home_odds": -150, "spread_away_odds": 130, "total": 6.0, "over_odds": -110, "under_odds": -110, "ml_home": 112, "ml_away": -132, "sharp_ml_home": 108, "sharp_ml_away": -122},
            "pregame": {"spread_home": 1.5, "spread_home_odds": -148, "spread_away_odds": 128, "total": 6.0, "over_odds": -108, "under_odds": -112, "ml_home": 110, "ml_away": -130, "sharp_ml_home": 106, "sharp_ml_away": -120},
            "home_stats": {"season_xgf_pct": 0.515, "goals_for_pg": 3.1, "goals_against_pg": 2.8},
            "away_stats": {"season_xgf_pct": 0.530, "goals_for_pg": 3.3, "goals_against_pg": 3.0},
        },
    ]

# Ensure active season months are populated cleanly
SPORT_ACTIVE_MONTHS.update({
    "NFL": {1, 2, 9, 10, 11, 12},
    "CFB": {1, 8, 9, 10, 11, 12},
    "NBA": {1, 2, 3, 4, 5, 6, 10, 11, 12},
    "CBB": {1, 2, 3, 4, 11, 12},
    "NHL": {1, 2, 3, 4, 5, 6, 10, 11, 12},
    "MLB": {3, 4, 5, 6, 7, 8, 9, 10, 11},
    "MMA": set(range(1, 13)),
    "TENNIS": set(range(1, 12)),
    "GOLF": set(range(1, 12)),
})

def fetch_open_meteo_weather(lat: float, lon: float) -> Dict[str, Any]:
    """Pulls live outdoor temperature & wind speed at 0 API credits via Open-Meteo."""
    try:
        url = f"https://open-meteo.com{lat}&longitude={lon}&current=temperature_2m,wind_speed_10m&temperature_unit=fahrenheit&wind_speed_unit=mph"
        resp = requests.get(url, timeout=8)
        if resp.status_code == 200:
            curr = resp.json().get("current", {})
            return {
                "temp_f": curr.get("temperature_2m", 68.0),
                "wind_mph": curr.get("wind_speed_10m", 5.0),
            }
    except Exception:
        pass
    return {"temp_f": 68.0, "wind_mph": 5.0}


def _parse_odds_api_markets(item):
    h_team = item.get("home_team", "")
    a_team = item.get("away_team", "")
    sprd_h, sprd_h_odds, sprd_a_odds = [], [], []
    tot_pts, over_odds, under_odds = [], [], []
    ml_h, ml_a, sharp_h, sharp_a = [], [], [], []
    for bm in item.get("bookmakers", []) or []:
        bkey = (bm.get("key") or "").lower()
        is_sharp = bkey in ("pinnacle", "lowvig", "betonlineag", "bovada")
        for m in bm.get("markets", []) or []:
            mkey = m.get("key")
            outs = m.get("outcomes", []) or []
            if mkey == "spreads":
                for o in outs:
                    if o.get("name") == h_team and o.get("point") is not None:
                        sprd_h.append(float(o["point"]))
                        if o.get("price") is not None:
                            sprd_h_odds.append(int(o["price"]))
                    elif o.get("name") == a_team and o.get("price") is not None:
                        sprd_a_odds.append(int(o["price"]))
            elif mkey == "totals":
                for o in outs:
                    if o.get("name") == "Over":
                        if o.get("point") is not None:
                            tot_pts.append(float(o["point"]))
                        if o.get("price") is not None:
                            over_odds.append(int(o["price"]))
                    elif o.get("name") == "Under" and o.get("price") is not None:
                        under_odds.append(int(o["price"]))
            elif mkey == "h2h":
                for o in outs:
                    if o.get("name") == h_team and o.get("price") is not None:
                        ml_h.append(int(o["price"]))
                        if is_sharp:
                            sharp_h.append(int(o["price"]))
                    elif o.get("name") == a_team and o.get("price") is not None:
                        ml_a.append(int(o["price"]))
                        if is_sharp:
                            sharp_a.append(int(o["price"]))
    med = lambda arr: sorted(arr)[len(arr)//2] if arr else None
    out = {}
    if sprd_h: out["spread_home"] = med(sprd_h)
    if sprd_h_odds: out["spread_home_odds"] = med(sprd_h_odds)
    if sprd_a_odds: out["spread_away_odds"] = med(sprd_a_odds)
    if tot_pts: out["total"] = med(tot_pts)
    if over_odds: out["over_odds"] = med(over_odds)
    if under_odds: out["under_odds"] = med(under_odds)
    if ml_h: out["ml_home"] = med(ml_h)
    if ml_a: out["ml_away"] = med(ml_a)
    if sharp_h: out["sharp_ml_home"] = med(sharp_h)
    if sharp_a: out["sharp_ml_away"] = med(sharp_a)
    return out


PROP_MARKETS_BY_SPORT = {
    "NFL": ["player_pass_yds", "player_rush_yds", "player_reception_yds", "player_anytime_td"],
    "CFB": ["player_pass_yds", "player_rush_yds", "player_reception_yds", "player_anytime_td"],
    "NBA": ["player_points", "player_rebounds", "player_assists", "player_threes"],
    "CBB": ["player_points", "player_rebounds", "player_assists", "player_threes"],
    "NHL": ["player_points", "player_goals", "player_shots_on_goal", "player_total_saves"],
    "MLB": ["batter_hits", "batter_total_bases", "batter_home_runs", "pitcher_strikeouts"],
}

def _american_to_implied(odds: int) -> float:
    if odds < 0:
        return abs(odds) / (abs(odds) + 100.0)
    return 100.0 / (odds + 100.0)

def scan_pregame_player_props(conn, api_key: str, remaining_credits):
    import json, urllib.request, urllib.parse
    from datetime import datetime, timezone, timedelta

    conn.execute("CREATE VIEW IF NOT EXISTS player_props AS SELECT * FROM player_profiles")
    now_utc = datetime.now(timezone.utc)
    cutoff_utc = now_utc + timedelta(hours=8)
    now_iso = now_utc.isoformat()

    rows = conn.execute(
        "SELECT event_id, sport, game_date, home_team, away_team, start_time_utc AS commence_time FROM games WHERE sport IN ('NFL','CFB','NBA','CBB','NHL','MLB')"
    ).fetchall()

    by_sport = {}
    for r in rows:
        r = dict(r)
        ct_str = r.get("commence_time") or ""
        if not ct_str:
            continue
        try:
            ct = datetime.fromisoformat(ct_str.replace("Z", "+00:00"))
        except Exception:
            continue
        if now_utc < ct <= cutoff_utc:
            by_sport.setdefault(r["sport"], []).append(r)

    props_saved = 0
    for sp, ev_list in by_sport.items():
        markets = PROP_MARKETS_BY_SPORT.get(sp, [])
        if not markets:
            continue
        sport_key = SPORT_KEYS.get(sp)
        if not sport_key:
            continue
        # Cap CBB to 8 games per day so huge CBB slates stay credit-efficient
        if sp == "CBB":
            ev_list = ev_list[:8]

        mkt_param = ",".join(markets)
        for g in ev_list:
            eid = g["event_id"]
            # Extract raw Odds API event id if prefixed, else query sport events
            raw_id = eid.split("::")[-1] if "::" in eid else eid
            url = (
                f"{ODDS_API_BASE}/v4/sports/{sport_key}/events/{urllib.parse.quote(raw_id)}/odds"
                f"?apiKey={api_key}&regions=us&markets={mkt_param}&oddsFormat=american"
            )
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "OddsOnFavorite/1.0"})
                with urllib.request.urlopen(req, timeout=15) as resp:
                    rem = resp.headers.get("x-requests-remaining")
                    if rem is not None:
                        remaining_credits = rem
                    data = json.loads(resp.read().decode("utf-8"))
            except Exception:
                continue

            # Aggregate player lines & odds across US books
            book_quotes = {}
            for bk in data.get("bookmakers", []):
                for mkt in bk.get("markets", []):
                    mkey = mkt.get("key", "")
                    for out in mkt.get("outcomes", []):
                        player = (out.get("description") or out.get("name") or "").strip()
                        side_lbl = (out.get("name") or "").strip().upper()
                        pt = out.get("point")
                        pr = out.get("price")
                        if not player or pr is None:
                            continue
                        if mkey == "player_anytime_td" and pt is None:
                            pt = 0.5
                            side_lbl = "OVER"
                        if pt is None:
                            continue
                        key = (player, mkey, float(pt))
                        entry = book_quotes.setdefault(key, {"over": [], "under": []})
                        if side_lbl in ("OVER", "YES"):
                            entry["over"].append(int(pr))
                        elif side_lbl in ("UNDER", "NO"):
                            entry["under"].append(int(pr))

            for (player, mkey, line_val), q in book_quotes.items():
                if not q["over"]:
                    continue
                best_over = max(q["over"])
                best_under = max(q["under"]) if q["under"] else None
                imp_o = _american_to_implied(best_over)
                imp_u = _american_to_implied(best_under) if best_under is not None else (1.0 - imp_o + 0.045)
                tot_imp = imp_o + imp_u
                fair_o = imp_o / tot_imp if tot_imp > 0 else 0.5
                fair_u = 1.0 - fair_o

                # Check rolling player_game_logs if populated
                proj_val = line_val
                try:
                    logs = conn.execute(
                        "SELECT stats_json FROM player_game_logs WHERE sport=? AND player_name=? ORDER BY game_date DESC LIMIT 10",
                        (sp, player),
                    ).fetchall()
                    vals = []
                    for lg in logs:
                        sj = json.loads(lg[0] or "{}")
                        if mkey in sj and sj[mkey] is not None:
                            vals.append(float(sj[mkey]))
                    if vals:
                        proj_val = round(sum(vals) / len(vals), 2)
                except Exception:
                    pass

                rec_side = "OVER" if proj_val >= line_val else "UNDER"
                rec_odds = best_over if rec_side == "OVER" else (best_under if best_under is not None else best_over)
                true_p = fair_o if rec_side == "OVER" else fair_u
                if proj_val != line_val and line_val > 0:
                    edge_shift = max(-0.06, min(0.06, (proj_val - line_val) / (line_val * 2.5)))
                    true_p = max(0.05, min(0.92, true_p + (edge_shift if rec_side == "OVER" else -edge_shift)))

                dec_odds = (1.0 + rec_odds / 100.0) if rec_odds > 0 else (1.0 + 100.0 / abs(rec_odds))
                ev_pct = round(((true_p * dec_odds) - 1.0) * 100.0, 2)
                b = dec_odds - 1.0
                kelly = round(max(0.0, min(0.50, ((b * true_p - (1.0 - true_p)) / b) * 0.25)), 2) if b > 0 else 0.0

                prop_id = f"{eid}::{player}::{mkey}"
                conn.execute(
                    """
                    INSERT OR REPLACE INTO player_profiles (
                        prop_id, event_id, sport, game_date, player_name, team_name, market,
                        pregame_line, pregame_over_odds, pregame_under_odds, proj_stat,
                        recommended_side, true_prob, ev_pct, kelly_units, status, graded, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'OPEN', 0, ?)
                    """,
                    (
                        prop_id, eid, sp, g["game_date"], player, f"{g['away_team']} @ {g['home_team']}", mkey,
                        line_val, best_over, best_under, proj_val,
                        rec_side, round(true_p * 100.0, 2), ev_pct, kelly, now_iso
                    ),
                )
                props_saved += 1

    print(f"✅ PREGAME player props scan complete: {props_saved} props saved")
    return remaining_credits

def run_wave_scan(
    wave: str = "PREGAME",
    game_date: Optional[str] = None,
    max_daily_units: float = 12.0,
    db_path=None,
) -> Dict[str, Any]:
    """
    Executes a 3-Wave scan ('MORNING', 'AFTERNOON', 'PREGAME'):
    - Uses $0 sample slate when TEST_MODE = True.
    - Reads live remaining credits & enforces Credit Circuit Breaker when TEST_MODE = False.
    - Computes Model Projections & Calculated Decisions across all active sports,
      applies Daily Slate Exposure Cap, and logs 100% of events to SQLite.
    """
    init_db(db_path)
    wave_up = wave.strip().upper()
    if wave_up not in {"MORNING", "AFTERNOON", "PREGAME"}:
        wave_up = "PREGAME"

    target_date = game_date or datetime.utcnow().strftime("%Y-%m-%d")
    now_iso = datetime.utcnow().isoformat()
    prefix = wave_up.lower()

    remaining_credits: Optional[int] = None
    processed_events = 0
    slate_top_plays: List[Dict[str, Any]] = []

    if TEST_MODE:
        raw_events = _build_test_mode_slate(target_date)
    else:
        api_key = os.getenv("ODDS_API_KEY", "").strip()
        if not api_key:
            return {"status": "ERROR", "message": "ODDS_API_KEY not set while TEST_MODE=False."}
        raw_events = []
        for sport, sport_key in ODDS_API_SPORT_KEYS.items():
            if not is_sport_in_season(sport):
                continue
            cb = check_credit_circuit_breaker(remaining_credits, wave_up)
            if not cb["allow_scan"]:
                break
            try:
                url = f"{ODDS_API_BASE}/v4/sports/{sport_key}/odds"
                params = {
                    "apiKey": api_key,
                    "regions": "us",
                    "markets": "h2h,spreads,totals",
                    "oddsFormat": "american",
                }
                resp = requests.get(url, params=params, timeout=12)
                if "x-requests-remaining" in resp.headers:
                    remaining_credits = int(float(resp.headers["x-requests-remaining"]))
                if resp.status_code == 200:
                    # Live API payload normalization hook
                    for ev in resp.json():
                        raw_events.append({
                            "sport": sport,
                            "game_date": (
                    __import__("datetime").datetime.fromisoformat(ev["commence_time"].replace("Z", "+00:00"))
                    .astimezone(__import__("zoneinfo").ZoneInfo("America/Chicago")).strftime("%Y-%m-%d")
                    if ev.get("commence_time") else ""
                ),
                            "away_team": ev.get("away_team", "Away"),
                            "home_team": ev.get("home_team", "Home"),
                            "is_outdoor": 0,
                            "weather": {},
                            wave_up.lower(): _parse_odds_api_markets(ev),
                            "home_stats": {},
                            "away_stats": {},
                        })
            except Exception:
                continue

    with get_connection(db_path) as conn:
        for ev in raw_events:
            _ct_raw = ev.get("commence_time") or ""
            if _ct_raw:
                try:
                    if __import__("datetime").datetime.fromisoformat(_ct_raw.replace("Z", "+00:00")) <= __import__("datetime").datetime.now(__import__("datetime").timezone.utc):
                        continue
                except Exception:
                    pass
            sport = ev["sport"].upper()
            eid = make_event_id(sport, ev["game_date"], ev["away_team"], ev["home_team"])
            wave_data = ev.get(prefix, {})

            ml_h = int(wave_data.get("ml_home") or -110)
            ml_a = int(wave_data.get("ml_away") or -110)
            _, _, hold_pct = remove_vig_two_way(ml_h, ml_a)

            # Ensure base row exists
            conn.execute("""
                INSERT OR IGNORE INTO games (
                    event_id, sport, game_date, away_team, home_team, is_outdoor, weather_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
            """, (
                eid, sport, ev["game_date"], ev["away_team"], ev["home_team"],
                int(ev.get("is_outdoor", 0)), json.dumps(ev.get("weather", {})), now_iso
            ))

            # Update current wave snapshot
            conn.execute(f"""
                UPDATE games SET
                    {prefix}_spread_home = ?,
                    {prefix}_spread_home_odds = ?,
                    {prefix}_spread_away_odds = ?,
                    {prefix}_total = ?,
                    {prefix}_over_odds = ?,
                    {prefix}_under_odds = ?,
                    {prefix}_ml_home = ?,
                    {prefix}_ml_away = ?,
                    {prefix}_sharp_ml_home = ?,
                    {prefix}_sharp_ml_away = ?,
                    {prefix}_hold_pct = ?,
                    {prefix}_ts = ?,
                    updated_at = ?
                WHERE event_id = ?;
            """, (
                wave_data.get("spread_home"),
                wave_data.get("spread_home_odds", -110),
                wave_data.get("spread_away_odds", -110),
                wave_data.get("total"),
                wave_data.get("over_odds", -110),
                wave_data.get("under_odds", -110),
                ml_h,
                ml_a,
                wave_data.get("sharp_ml_home", ml_h),
                wave_data.get("sharp_ml_away", ml_a),
                hold_pct,
                now_iso,
                now_iso,
                eid,
            ))

            row = dict(conn.execute("SELECT * FROM games WHERE event_id = ?;", (eid,)).fetchone())
            row["weather"] = json.loads(row.get("weather_json") or "{}")
            row["is_neutral_site"] = int(__import__("venues").resolve_venue_and_neutral(
                sport, row.get("home_team", ""), row.get("away_team", ""), row.get("game_date", "")
            )[1])

            evaluator = SPORT_EVALUATORS.get(sport)
            if evaluator:
                result = evaluator(
                    row,
                    {"rolling_stats": ev.get("home_stats", {})},
                    {"rolling_stats": ev.get("away_stats", {})},
                )
                top = result["top_decision"]
                mov = result["movement"]
                top["event_id"] = eid
                slate_top_plays.append(top)

                conn.execute("""
                    UPDATE games SET
                        spread_move_total = ?,
                        total_move_total = ?,
                        ml_prob_move_home = ?,
                        steam_flag = ?,
                        rlm_flag = ?,
                        proj_margin_home = ?,
                        proj_total = ?,
                        top_market = ?,
                        top_side = ?,
                        top_line = ?,
                        top_odds = ?,
                        true_prob = ?,
                        implied_prob = ?,
                        ev_pct = ?,
                        kelly_units = ?,
                        confidence_score = ?,
                        full_pricing_json = ?,
                        drivers_json = ?,
                        updated_at = ?
                    WHERE event_id = ?;
                """, (
                    mov["spread_move_total"],
                    mov["total_move_total"],
                    mov["ml_prob_move_home"],
                    mov["steam_flag"],
                    mov["rlm_flag"],
                    result["proj_margin_home"],
                    result["proj_total"],
                    top["market"],
                    top["side"],
                    top["line"],
                    top["odds"],
                    top["true_prob"],
                    top["implied_prob_pct"],
                    top["ev_pct"],
                    top["kelly_units"],
                    top["confidence_score"],
                    json.dumps(result["all_markets"]),
                    json.dumps(result["drivers"]),
                    now_iso,
                    eid,
                ))
                processed_events += 1

        if wave_up == "PREGAME" and not TEST_MODE:
            remaining_credits = scan_pregame_player_props(conn, api_key, remaining_credits)

    # Apply Daily Slate Exposure Cap across concurrent plays
        capped = apply_daily_slate_exposure_cap(slate_top_plays, max_daily_units=max_daily_units)
        for play in capped:
            conn.execute("UPDATE games SET kelly_units = ? WHERE event_id = ?;", (play["kelly_units"], play["event_id"]))

        conn.commit()

    return {
        "status": "OK",
        "test_mode": TEST_MODE,
        "wave": wave_up,
        "events_processed": processed_events,
        "remaining_credits": remaining_credits,
    }


if __name__ == "__main__":
    for w_name in ["MORNING", "AFTERNOON", "PREGAME"]:
        out = run_wave_scan(wave=w_name, game_date="2026-12-27")
        print(f"Wave {w_name} ->", out)
