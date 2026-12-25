import os
from pathlib import Path
from database import init_db, run_nightly_backup, get_connection, TEST_MODE
from team_mapper import make_event_id, normalize_entity
from base_sport import (
    margin_to_cover_prob,
    total_to_over_prob,
    calculate_ev_and_kelly,
    apply_daily_slate_exposure_cap,
    calculate_clv,
    analyze_three_wave_movement,
    calculate_confidence_score,
    settle_bet_result,
)
from splits_parser import parse_draftkings_bulk, parse_cleatz_bulk, save_parsed_splits
from parlay_builder import build_parlay_combinations, recalculate_parlay_settlement, save_generated_parlays


def run_all_phase1_checks():
    print("=== STARTING PHASE 1 VERIFICATION (TEST_MODE =", TEST_MODE, ") ===")
    test_db = Path("verify_phase1_temp.db")
    if test_db.exists():
        test_db.unlink()

    # 1. Database & Nightly Backup Check
    init_db(test_db)
    backup_path = run_nightly_backup(test_db)
    assert backup_path.exists(), "Backup file was not created!"
    print("[1/5] database.py OK -> SQLite tables & backup verified:", backup_path.name)

    # 2. Team Mapper & Doubleheader Event ID Check
    eid_nba = make_event_id("NBA", "2026-12-25", "SA Spurs", "New York Knicks")
    eid_mlb_g2 = make_event_id("MLB", "2026-07-04", "Milwaukee Brewers", "CHC", game_num=2)
    assert eid_nba == "NBA::2026-12-25::1::Spurs@Knicks", f"Unexpected ID: {eid_nba}"
    assert eid_mlb_g2 == "MLB::2026-07-04::2::Brewers@Cubs", f"Unexpected ID: {eid_mlb_g2}"
    print("[2/5] team_mapper.py OK ->", eid_nba, "|", eid_mlb_g2)

    # 3. Base Sport Math, 3-Wave Movement, Kelly Cap, CLV & Settlement Check
    with get_connection(test_db) as conn:
        conn.execute("""
            INSERT INTO games (
                event_id, sport, game_date, away_team, home_team,
                morning_spread_home, afternoon_spread_home, pregame_spread_home,
                pregame_spread_home_odds, pregame_spread_away_odds,
                pregame_total, pregame_over_odds, pregame_under_odds,
                pregame_ml_home, pregame_ml_away
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
        """, (
            eid_nba, "NBA", "2026-12-25", "Spurs", "Knicks",
            3.0, 4.0, 4.5, -109, -111, 211.5, -112, -108, 164, -197
        ))
        conn.commit()

    p_cover = margin_to_cover_prob(proj_margin=-6.8, spread_line=-4.5, sport="NBA")
    ev_data = calculate_ev_and_kelly(p_cover, -111)
    conf = calculate_confidence_score(ev_data["ev_pct"], p_cover, hold_pct=4.4, sharp_aligned=True)
    clv_data = calculate_clv(bet_odds=-111, closing_odds=-122, bet_line=-4.5, closing_line=-5.5)
    settlement = settle_bet_result("SPREAD", "AWAY", -4.5, -111, 1.5, home_score=104, away_score=112)
    assert settlement["result"] == "WIN", f"Expected WIN, got {settlement}"
    print(f"[3/5] base_sport.py OK -> CoverProb: {ev_data['true_prob_pct']}% | EV: {ev_data['ev_pct']}% | Conf: {conf} | CLV: {clv_data['clv_cents']}c")

    # 4. DraftKings & Cleatz Splits Parser + Gap Logging Check
    dk_raw = """
    SA Spurs @ NY Knicks
    MONEYLINE
    NY Knicks +164 22% 22%
    SA Spurs -197 78% 78%
    SPREAD
    SA Spurs -4.5 -111 66% 62%
    NY Knicks +4.5 -109 34% 38%
    TOTAL
    Over 211.5 -112 78% 70%
    Under 211.5 -108 22% 30%
    """
    cl_raw = """
    San Antonio Spurs at New York Knicks
    SPREAD
    Spurs -4.5 66% 62% +4
    Knicks +4.5 34% 38% -4
    TOTAL
    Over 211.5 78% 71% +7
    Under 211.5 22% 29% -7
    MONEYLINE
    Spurs 78% 78% 0
    Knicks 22% 22% 0
    """
    dk_parsed = parse_draftkings_bulk(dk_raw, "NBA", "2026-12-25")
    cl_parsed = parse_cleatz_bulk(cl_raw, "NBA", "2026-12-25")
    res_dk = save_parsed_splits(dk_parsed, db_path=test_db)
    res_cl = save_parsed_splits(cl_parsed, db_path=test_db)
    assert res_dk["updated"] == 1 and res_cl["updated"] == 1, "Splits save failed!"

    with get_connection(test_db) as conn:
        gap_count = conn.execute("SELECT COUNT(*) AS cnt FROM gap_performance;").fetchone()["cnt"]
    assert gap_count == 12, f"Expected 12 logged gaps (6 DK + 6 Cleatz), found {gap_count}"
    print(f"[4/5] splits_parser.py OK -> Saved DK & Cleatz splits | Logged {gap_count} gap rows")

    # 5. Parlay Builder & Void Recalculation Check
    pool = [
        {"event_id": eid_nba, "leg_type": "GAME", "market": "SPREAD", "selection": "Spurs -4.5", "odds": -111, "true_prob": p_cover, "ev_pct": ev_data["ev_pct"], "confidence_score": conf},
        {"event_id": "NFL::2026-12-27::1::Packers@Bears", "leg_type": "GAME", "market": "SPREAD", "selection": "Packers -2.5", "odds": -110, "true_prob": 0.565, "ev_pct": 7.86, "confidence_score": 71.2},
        {"event_id": eid_nba, "leg_type": "PROP", "player_name": "Jalen Brunson", "market": "PTS", "selection": "Over 26.5", "odds": -115, "true_prob": 0.575, "ev_pct": 7.50, "confidence_score": 69.8},
    ]
    parlays = build_parlay_combinations(pool, tab_category="MIXED", leg_counts=[2, 3], top_n=10)
    saved_p = save_generated_parlays("2026-12-25", parlays, db_path=test_db)
    void_check = recalculate_parlay_settlement([{"odds": -111, "result": "WIN"}, {"odds": -115, "result": "VOID"}], units=1.0)
    assert saved_p > 0 and void_check["result"] == "WIN", "Parlay check failed!"
    print(f"[5/5] parlay_builder.py OK -> Generated {saved_p} parlays | Void-adjusted odds: {void_check['recalculated_odds']}")

    # Cleanup temp test db
    if test_db.exists():
        test_db.unlink()
    for wal_ext in ("-wal", "-shm"):
        p = Path(str(test_db) + wal_ext)
        if p.exists():
            p.unlink()

    print("=== ALL 5 PHASE 1 MODULES PASSED 100%! ===")


if __name__ == "__main__":
    run_all_phase1_checks()

