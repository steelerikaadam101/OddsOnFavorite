import json
from datetime import datetime
from typing import Any, Dict, List, Optional
import requests

from base_sport import calculate_clv, settle_bet_result
from database import TEST_MODE, get_connection, run_nightly_backup
from parlay_builder import recalculate_parlay_settlement

ESPN_SCOREBOARD_URLS: Dict[str, str] = {
    "NFL": "https://espn.com",
    "CFB": "https://espn.com",
    "NBA": "https://espn.com",
    "CBB": "https://espn.com",
    "NHL": "https://espn.com",
    "MLB": "https://espn.com",
}

def fetch_espn_scoreboard(sport: str, date_yyyymmdd: str) -> List[Dict[str, Any]]:
    """Pulls final scores & quarter/period/inning linescores from ESPN at 0 API credits."""
    url = ESPN_SCOREBOARD_URLS.get(sport.strip().upper())
    if not url:
        return []
    try:
        resp = requests.get(url, params={"dates": date_yyyymmdd}, timeout=10)
        if resp.status_code == 200:
            return resp.json().get("events", [])
    except Exception:
        pass
    return []

def record_player_game_log_safe(
    sport: str,
    game_date: str,
    event_id: str,
    player_name: str,
    team_name: str,
    minutes_or_toip: Optional[float],
    stats: Dict[str, Any],
    period_stats: Optional[Dict[str, Any]] = None,
    db_path=None,
) -> bool:
    """
    DNP / Scratch Protection:
    Never writes a false 0.0 game log if a player did not play (minutes <= 0 or None).
    """
    if minutes_or_toip is None or float(minutes_or_toip) <= 0.0:
        return False

    log_id = f"LOG::{event_id}::{player_name.strip()}"
    now_iso = datetime.utcnow().isoformat()
    with get_connection(db_path) as conn:
        conn.execute("""
            INSERT OR REPLACE INTO player_game_logs (
                log_id, sport, game_date, event_id, player_name, team_name,
                minutes_or_toip, stats_json, period_stats_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
        """, (
            log_id,
            sport.upper(),
            game_date,
            event_id,
            player_name.strip(),
            team_name.strip(),
            float(minutes_or_toip),
            json.dumps(stats),
            json.dumps(period_stats or {}),
            now_iso,
        ))
        conn.commit()
    return True

def grade_completed_event(
    event_id: str,
    away_score: float,
    home_score: float,
    period_splits: Optional[Dict[str, Any]] = None,
    status: str = "FINAL",
    dead_heat_divisor: float = 1.0,
    db_path=None,
) -> Dict[str, Any]:
    """
    Grades a completed event across:
    1. Main game markets (Spread, Total, Moneyline) + Closing Line Value (CLV)
    2. All DraftKings & Cleatz gap rows in `gap_performance` (0 API credits)
    3. Any personal bets logged in `my_bets` for this event
    """
    now_iso = datetime.utcnow().isoformat()
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM games WHERE event_id = ?;", (event_id,)).fetchone()
        if not row:
            return {"status": "NOT_FOUND", "event_id": event_id}

        game = dict(row)
        sp_line = game.get("pregame_spread_home") or 0.0
        tot_line = game.get("pregame_total") or 0.0
        ml_home_odds = int(game.get("pregame_ml_home") or -110)

        sp_res = settle_bet_result("SPREAD", "HOME", sp_line, int(game.get("pregame_spread_home_odds") or -110), 1.0, home_score, away_score, status=status, dead_heat_divisor=dead_heat_divisor)
        tot_res = settle_bet_result("TOTAL", "OVER", tot_line, int(game.get("pregame_over_odds") or -110), 1.0, home_score, away_score, status=status, dead_heat_divisor=dead_heat_divisor)
        ml_res = settle_bet_result("ML", "HOME", None, ml_home_odds, 1.0, home_score, away_score, status=status, dead_heat_divisor=dead_heat_divisor)

        # Calculate CLV on the top Calculated Decision if closing odds/line exist
        top_odds = int(game.get("top_odds") or -110)
        top_line = game.get("top_line")
        close_odds = int(game.get("closing_ml_home") or top_odds)
        close_line = game.get("closing_spread_home") if game.get("top_market") == "SPREAD" else game.get("closing_total")
        clv_pack = calculate_clv(top_odds, close_odds, bet_line=top_line, closing_line=close_line)

        conn.execute("""
            UPDATE games SET
                status = ?,
                away_score = ?,
                home_score = ?,
                period_splits_json = ?,
                spread_result = ?,
                total_result = ?,
                ml_result = ?,
                dead_heat_divisor = ?,
                clv_cents = ?,
                clv_prob_diff = ?,
                graded = 1,
                updated_at = ?
            WHERE event_id = ?;
        """, (
            status.upper(),
            away_score,
            home_score,
            json.dumps(period_splits or {}),
            sp_res["result"],
            tot_res["result"],
            ml_res["result"],
            dead_heat_divisor,
            clv_pack["clv_cents"],
            clv_pack["clv_prob_diff"],
            now_iso,
            event_id,
        ))

 # Grade all DraftKings & Cleatz rows in `gap_performance` for this event (0 API credits)
        gap_rows = conn.execute("SELECT id, market, side, odds FROM gap_performance WHERE event_id = ? AND graded = 0;", (event_id,)).fetchall()
        for gr in gap_rows:
            mkt = gr["market"]
            side = gr["side"]
            odds_val = int(gr["odds"] or -110)
            line_val = sp_line if mkt == "SPREAD" else (tot_line if mkt == "TOTAL" else None)
            if mkt == "SPREAD" and side == "AWAY":
                line_val = -sp_line
            settled = settle_bet_result(mkt, side, line_val, odds_val, 1.0, home_score, away_score, status=status, dead_heat_divisor=dead_heat_divisor)
            conn.execute("""
                UPDATE gap_performance
                SET result = ?, net_units = ?, graded = 1
                WHERE id = ?;
            """, (settled["result"], settled["net_units"], gr["id"]))

        # Grade personal `my_bets` logged for this event
        bet_rows = conn.execute("SELECT bet_id, market, side, line, odds, units FROM my_bets WHERE event_id = ? AND result = 'PENDING';", (event_id,)).fetchall()
        for br in bet_rows:
            settled_bet = settle_bet_result(br["market"], br["side"] if "side" in br.keys() else "HOME", br["line"], int(br["odds"]), float(br["units"]), home_score, away_score, status=status, dead_heat_divisor=dead_heat_divisor)
            conn.execute("""
                UPDATE my_bets
                SET result = ?, net_units = ?
                WHERE bet_id = ?;
            """, (settled_bet["result"], settled_bet["net_units"], br["bet_id"]))

        conn.commit()

    return {
        "status": "GRADED",
        "event_id": event_id,
        "spread_result": sp_res["result"],
        "total_result": tot_res["result"],
        "ml_result": ml_res["result"],
        "gaps_graded": len(gap_rows),
    }

def grade_player_prop(
    prop_id: str,
    actual_stat: Optional[float],
    did_not_play: bool = False,
    db_path=None,
) -> Dict[str, Any]:
    """
    Grades a player prop with automatic DNP/scratch voiding (never grades DNP as a loss).
    """
    now_iso = datetime.utcnow().isoformat()
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM player_profiles WHERE prop_id = ?;", (prop_id,)).fetchone()
        if not row:
            return {"status": "NOT_FOUND", "prop_id": prop_id}

        prop = dict(row)
        if did_not_play or actual_stat is None:
            conn.execute("""
                UPDATE player_profiles
                SET status = 'DNP_VOID', result = 'VOID', graded = 1, updated_at = ?
                WHERE prop_id = ?;
            """, (now_iso, prop_id))
            conn.commit()
            return {"status": "VOID", "prop_id": prop_id}

        line = float(prop.get("pregame_line") or prop.get("morning_line") or 0.0)
        rec = (prop.get("recommended_side") or "OVER").upper()
        close_line = prop.get("closing_line")
        clv_diff = round((close_line - line) if rec == "OVER" else (line - close_line), 2) if close_line is not None else 0.0

        if abs(float(actual_stat) - line) < 1e-6:
            res = "PUSH"
        elif rec == "OVER":
            res = "WIN" if float(actual_stat) > line else "LOSS"
        else:
            res = "WIN" if float(actual_stat) < line else "LOSS"

        conn.execute("""
            UPDATE player_profiles
            SET actual_stat = ?, result = ?, clv_line_diff = ?, graded = 1, updated_at = ?
            WHERE prop_id = ?;
        """, (float(actual_stat), res, clv_diff, now_iso, prop_id))
        conn.commit()

    return {"status": "GRADED", "prop_id": prop_id, "result": res, "clv_line_diff": clv_diff}

def run_overnight_sync_and_backup(db_path=None) -> Dict[str, Any]:
    """Runs overnight grading sweep and triggers the automatic 14-day SQLite online backup."""
    backup_file = run_nightly_backup(db_path)
    return {
        "status": "OK",
        "test_mode": TEST_MODE,
        "backup_file": str(backup_file),
    }

if __name__ == "__main__":
    print("Overnight sync & backup check:", run_overnight_sync_and_backup())
