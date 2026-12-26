import os
import shutil
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

import os
TEST_MODE = os.getenv("TEST_MODE", "true").strip().lower() not in ("0", "false", "no")
DB_FILENAME = "sports_app_test.db" if TEST_MODE else "sports_app.db"
BACKUP_DIR = Path("backups")
BACKUP_RETENTION_DAYS = 14


def get_db_path() -> Path:
    return Path(DB_FILENAME)


def get_connection(db_path: Optional[Path] = None) -> sqlite3.Connection:
    target = db_path or get_db_path()
    conn = sqlite3.connect(str(target), timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def run_nightly_backup(db_path: Optional[Path] = None) -> Path:
    """Creates an atomic SQLite online backup and prunes backups older than 14 days."""
    source_path = db_path or get_db_path()
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    prefix = "test_backup_" if TEST_MODE else "prod_backup_"
    backup_file = BACKUP_DIR / f"{prefix}{timestamp}.db"

    with get_connection(source_path) as src_conn:
        with sqlite3.connect(str(backup_file)) as dst_conn:
            src_conn.backup(dst_conn)

    cutoff = datetime.now() - timedelta(days=BACKUP_RETENTION_DAYS)
    for existing in BACKUP_DIR.glob("*.db"):
        if datetime.fromtimestamp(existing.stat().st_mtime) < cutoff:
            try:
                existing.unlink()
            except OSError:
                pass

    return backup_file


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, col_def: str) -> None:
    cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({table});").fetchall()}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {col_def};")


def init_db(db_path: Optional[Path] = None) -> None:
    """Initializes all tables, indexes, and 3-wave columns for the 9-sport platform."""
    with get_connection(db_path) as conn:
        # 1. GAMES / EVENTS TABLE (3-Wave + Closing Snapshots, Splits, Math Outputs & Grading)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS games (
                event_id TEXT PRIMARY KEY,
                sport TEXT NOT NULL,
                game_date TEXT NOT NULL,
                start_time_utc TEXT,
                game_num INTEGER DEFAULT 1,
                away_team TEXT NOT NULL,
                home_team TEXT NOT NULL,
                status TEXT DEFAULT 'SCHEDULED',
                is_outdoor INTEGER DEFAULT 0,
                weather_json TEXT,
                starter_info_json TEXT,
                late_injury_reset_at TEXT,

                -- Wave 1: Morning Baseline (~9:00 AM EST)
                morning_spread_home REAL,
                morning_spread_home_odds INTEGER,
                morning_spread_away_odds INTEGER,
                morning_total REAL,
                morning_over_odds INTEGER,
                morning_under_odds INTEGER,
                morning_ml_home INTEGER,
                morning_ml_away INTEGER,
                morning_sharp_ml_home INTEGER,
                morning_sharp_ml_away INTEGER,
                morning_hold_pct REAL,
                morning_ts TEXT,

                -- Wave 2: Afternoon Steam & Injury Check (~3:00 PM EST)
                afternoon_spread_home REAL,
                afternoon_spread_home_odds INTEGER,
                afternoon_spread_away_odds INTEGER,
                afternoon_total REAL,
                afternoon_over_odds INTEGER,
                afternoon_under_odds INTEGER,
                afternoon_ml_home INTEGER,
                afternoon_ml_away INTEGER,
                afternoon_sharp_ml_home INTEGER,
                afternoon_sharp_ml_away INTEGER,
                afternoon_hold_pct REAL,
                afternoon_ts TEXT,

                -- Wave 3: Pre-Game Final Lock (45-60 Min Prior)
                pregame_spread_home REAL,
                pregame_spread_home_odds INTEGER,
                pregame_spread_away_odds INTEGER,
                pregame_total REAL,
                pregame_over_odds INTEGER,
                pregame_under_odds INTEGER,
                pregame_ml_home INTEGER,
                pregame_ml_away INTEGER,
                pregame_sharp_ml_home INTEGER,
                pregame_sharp_ml_away INTEGER,
                pregame_hold_pct REAL,
                pregame_ts TEXT,

                -- Closing Line Snapshot (For CLV Grading)
                closing_spread_home REAL,
                closing_spread_home_odds INTEGER,
                closing_spread_away_odds INTEGER,
                closing_total REAL,
                closing_over_odds INTEGER,
                closing_under_odds INTEGER,
                closing_ml_home INTEGER,
                closing_ml_away INTEGER,
                closing_ts TEXT,

                -- 3-Wave Directional Movement & Steam/RLM Flags
                spread_move_total REAL DEFAULT 0.0,
                total_move_total REAL DEFAULT 0.0,
                ml_prob_move_home REAL DEFAULT 0.0,
                steam_flag TEXT,
                rlm_flag TEXT,

                -- DraftKings & Cleatz Betting Splits (Ticket % & Handle %)
                dk_spread_away_tickets REAL, dk_spread_home_tickets REAL,
                dk_spread_away_money REAL,   dk_spread_home_money REAL,
                dk_total_over_tickets REAL,  dk_total_under_tickets REAL,
                dk_total_over_money REAL,    dk_total_under_money REAL,
                dk_ml_away_tickets REAL,     dk_ml_home_tickets REAL,
                dk_ml_away_money REAL,       dk_ml_home_money REAL,

                cl_spread_away_tickets REAL, cl_spread_home_tickets REAL,
                cl_spread_away_money REAL,   cl_spread_home_money REAL,
                cl_total_over_tickets REAL,  cl_total_under_tickets REAL,
                cl_total_over_money REAL,    cl_total_under_money REAL,
                cl_ml_away_tickets REAL,     cl_ml_home_tickets REAL,
                cl_ml_away_money REAL,       cl_ml_home_money REAL,

                -- Step 1 Pure Model Projections & Step 2 Pricing / Calculated Decisions
                proj_margin_home REAL,
                proj_total REAL,
                top_market TEXT,
                top_side TEXT,
                top_line REAL,
                top_odds INTEGER,
                true_prob REAL,
                implied_prob REAL,
                ev_pct REAL,
                kelly_units REAL,
                confidence_score REAL,
                full_pricing_json TEXT,
                drivers_json TEXT,

                -- Final Box Score, Splits & CLV Grading
                away_score REAL,
                home_score REAL,
                period_splits_json TEXT,
                spread_result TEXT,
                total_result TEXT,
                ml_result TEXT,
                dead_heat_divisor REAL DEFAULT 1.0,
                clv_cents REAL,
                clv_prob_diff REAL,
                graded INTEGER DEFAULT 0,
                updated_at TEXT
            );
        """)

   # Forward-compatible migration check if upgrading an existing v15.1 database
        afternoon_cols = {
            "afternoon_spread_home": "REAL",
            "afternoon_spread_home_odds": "INTEGER",
            "afternoon_spread_away_odds": "INTEGER",
            "afternoon_total": "REAL",
            "afternoon_over_odds": "INTEGER",
            "afternoon_under_odds": "INTEGER",
            "afternoon_ml_home": "INTEGER",
            "afternoon_ml_away": "INTEGER",
            "afternoon_sharp_ml_home": "INTEGER",
            "afternoon_sharp_ml_away": "INTEGER",
            "afternoon_hold_pct": "REAL",
            "afternoon_ts": "TEXT",
            "game_num": "INTEGER DEFAULT 1",
        }
        for col_name, col_type in afternoon_cols.items():
            _ensure_column(conn, "games", col_name, col_type)

        # 2. TEAM PROFILES (NFL, CFB, NBA, CBB, NHL, MLB)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS team_profiles (
                team_id TEXT PRIMARY KEY,
                sport TEXT NOT NULL,
                team_name TEXT NOT NULL,
                conference TEXT,
                division TEXT,
                is_dome INTEGER DEFAULT 0,
                overall_record TEXT,
                ats_record TEXT,
                ou_record TEXT,
                home_record TEXT,
                road_record TEXT,
                div_record TEXT,
                conf_record TEXT,
                outdoor_weather_record TEXT,
                rolling_stats_json TEXT,
                period_splits_json TEXT,
                residual_bias REAL DEFAULT 0.0,
                updated_at TEXT
            );
        """)

        # 3. ATHLETE PROFILES (MMA, Tennis, Golf)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS athlete_profiles (
                athlete_id TEXT PRIMARY KEY,
                sport TEXT NOT NULL,
                athlete_name TEXT NOT NULL,
                pro_record TEXT,
                surface_or_course_json TEXT,
                rolling_stats_json TEXT,
                situational_json TEXT,
                residual_bias REAL DEFAULT 0.0,
                updated_at TEXT
            );
        """)

        # 4. PLAYER PROPS & PROFILES
        conn.execute("""
            CREATE TABLE IF NOT EXISTS player_profiles (
                prop_id TEXT PRIMARY KEY,
                event_id TEXT NOT NULL,
                sport TEXT NOT NULL,
                game_date TEXT NOT NULL,
                player_name TEXT NOT NULL,
                team_name TEXT NOT NULL,
                market TEXT NOT NULL,
                morning_line REAL,
                morning_over_odds INTEGER,
                morning_under_odds INTEGER,
                pregame_line REAL,
                pregame_over_odds INTEGER,
                pregame_under_odds INTEGER,
                closing_line REAL,
                proj_stat REAL,
                recommended_side TEXT,
                true_prob REAL,
                ev_pct REAL,
                kelly_units REAL,
                confidence_score REAL,
                period_avgs_json TEXT,
                context_json TEXT,
                actual_stat REAL,
                status TEXT DEFAULT 'ACTIVE',
                result TEXT,
                clv_line_diff REAL,
                graded INTEGER DEFAULT 0,
                updated_at TEXT
            );
        """)

        # 5. PLAYER GAME LOGS (DNP/Scratch Protected - never stores false 0.0 on DNP)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS player_game_logs (
                log_id TEXT PRIMARY KEY,
                sport TEXT NOT NULL,
                game_date TEXT NOT NULL,
                event_id TEXT NOT NULL,
                player_name TEXT NOT NULL,
                team_name TEXT NOT NULL,
                minutes_or_toip REAL,
                stats_json TEXT,
                period_stats_json TEXT,
                created_at TEXT
            );
        """)

        # 6. DRAFTKINGS VS. CLEATZ GAP PERFORMANCE (100% Full-Data Logging)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS gap_performance (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id TEXT NOT NULL,
                sport TEXT NOT NULL,
                game_date TEXT NOT NULL,
                source TEXT NOT NULL,          -- 'DraftKings' or 'Cleatz'
                market TEXT NOT NULL,          -- 'SPREAD', 'TOTAL', 'ML'
                side TEXT NOT NULL,
                ticket_pct REAL NOT NULL,
                money_pct REAL NOT NULL,
                gap_pct INTEGER NOT NULL,      -- Rounded integer gap (+1, +2, +3, ...)
                odds INTEGER,
                result TEXT,                   -- 'WIN', 'LOSS', 'PUSH', 'VOID'
                net_units REAL DEFAULT 0.0,
                graded INTEGER DEFAULT 0,
                UNIQUE(event_id, source, market, side)
            );
        """)

        # 7. PARLAY LAB LOG
        conn.execute("""
            CREATE TABLE IF NOT EXISTS parlays_log (
                parlay_id TEXT PRIMARY KEY,
                game_date TEXT NOT NULL,
                tab_category TEXT NOT NULL,    -- 'GAME_LINES', 'PLAYER_PROPS', 'MIXED'
                leg_count INTEGER NOT NULL,
                legs_json TEXT NOT NULL,
                combined_true_prob REAL,
                combined_odds INTEGER,
                ev_pct REAL,
                kelly_units REAL,
                confidence_score REAL,
                correlation_penalty REAL DEFAULT 0.0,
                result TEXT,
                net_units REAL DEFAULT 0.0,
                graded INTEGER DEFAULT 0,
                created_at TEXT
            );
        """)

        # 8. PERSONAL "I PLAYED THIS" TRACKER
        conn.execute("""
            CREATE TABLE IF NOT EXISTS my_bets (
                bet_id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id TEXT NOT NULL,
                sport TEXT NOT NULL,
                game_date TEXT NOT NULL,
                selection_label TEXT NOT NULL,
                market TEXT NOT NULL,
                line REAL,
                odds INTEGER NOT NULL,
                units REAL NOT NULL,
                closing_line REAL,
                closing_odds INTEGER,
                clv_cents REAL,
                result TEXT DEFAULT 'PENDING',
                net_units REAL DEFAULT 0.0,
                notes TEXT,
                created_at TEXT
            );
        """)

        # 9. SELF-LEARNING DIAGNOSTICS & SHADOW TEST LOG
        conn.execute("""
            CREATE TABLE IF NOT EXISTS diagnostics_log (
                diag_id INTEGER PRIMARY KEY AUTOINCREMENT,
                sport TEXT NOT NULL,
                run_ts TEXT NOT NULL,
                sample_size INTEGER NOT NULL,
                brier_score REAL,
                log_loss REAL,
                avg_clv_cents REAL,
                proposed_weights_json TEXT,
                shadow_test_gain REAL,
                approval_status TEXT DEFAULT 'PENDING',
                approved_at TEXT
            );
        """)

        conn.execute("CREATE INDEX IF NOT EXISTS idx_games_sport_date ON games(sport, game_date);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_props_event ON player_profiles(event_id);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_gap_perf_lookup ON gap_performance(sport, source, market, gap_pct);")
        conn.commit()


def seed_test_sample_data(db_path: Optional[Path] = None) -> None:
    """Inserts a clean sample game in TEST_MODE to verify 3-wave columns and backups."""
    now = datetime.utcnow().isoformat()
    with get_connection(db_path) as conn:
        conn.execute("""
            INSERT OR REPLACE INTO games (
                event_id, sport, game_date, game_num, away_team, home_team,
                morning_spread_home, morning_total, morning_ml_home, morning_ml_away,
                afternoon_spread_home, afternoon_total, afternoon_ml_home, afternoon_ml_away,
                pregame_spread_home, pregame_total, pregame_ml_home, pregame_ml_away,
                updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
        """, (
            "NFL::2026-12-27::1::Packers@Bears", "NFL", "2026-12-27", 1, "Packers", "Bears",
            -2.5, 44.5, -135, 115,
            -3.0, 44.0, -150, 130,
            -3.0, 43.5, -155, 135,
            now
        ))
        conn.commit()


if __name__ == "__main__":
    init_db()
    seed_test_sample_data()
    backup_created = run_nightly_backup()
    with get_connection() as c:
        row = c.execute("SELECT event_id, morning_spread_home, afternoon_spread_home, pregame_spread_home FROM games;").fetchone()
        print("Database initialized OK | TEST_MODE =", TEST_MODE)
        print("Sample 3-wave row:", dict(row))
        print("Nightly backup verified at:", backup_created)
