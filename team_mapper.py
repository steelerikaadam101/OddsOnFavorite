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

   "NHL": {
        "anaheim ducks": "Ducks", "ana": "Ducks", "ducks": "Ducks",
        "boston bruins": "Bruins", "bos": "Bruins", "bruins": "Bruins",
        "buffalo sabres": "Sabres", "buf": "Sabres", "sabres": "Sabres",
        "calgary flames": "Flames", "cgy": "Flames", "flames": "Flames",
        "carolina hurricanes": "Hurricanes", "car": "Hurricanes", "hurricanes": "Hurricanes", "canes": "Hurricanes",
        "chicago blackhawks": "Blackhawks", "chi": "Blackhawks", "blackhawks": "Blackhawks",
        "colorado avalanche": "Avalanche", "col": "Avalanche", "avalanche": "Avalanche", "avs": "Avalanche",
        "columbus blue jackets": "Blue Jackets", "cbj": "Blue Jackets", "blue jackets": "Blue Jackets",
        "dallas stars": "Stars", "dal": "Stars", "stars": "Stars",
        "detroit red wings": "Red Wings", "det": "Red Wings", "red wings": "Red Wings",
        "edmonton oilers": "Oilers", "edm": "Oilers", "oilers": "Oilers",
        "florida panthers": "Panthers", "fla": "Panthers", "panthers": "Panthers",
        "los angeles kings": "Kings", "lak": "Kings", "kings": "Kings",
        "minnesota wild": "Wild", "min": "Wild", "wild": "Wild",
        "montreal canadiens": "Canadiens", "mtl": "Canadiens", "canadiens": "Canadiens", "habs": "Canadiens",
        "nashville predators": "Predators", "nsh": "Predators", "predators": "Predators", "preds": "Predators",
        "new jersey devils": "Devils", "njd": "Devils", "devils": "Devils",
        "new york islanders": "Islanders", "nyi": "Islanders", "islanders": "Islanders",
        "new york rangers": "Rangers", "nyr": "Rangers", "rangers": "Rangers",
        "ottawa senators": "Senators", "ott": "Senators", "senators": "Senators", "sens": "Senators",
        "philadelphia flyers": "Flyers", "phi": "Flyers", "flyers": "Flyers",
        "pittsburgh penguins": "Penguins", "pit": "Penguins", "penguins": "Penguins", "pens": "Penguins",
        "san jose sharks": "Sharks", "sjs": "Sharks", "sharks": "Sharks",
        "seattle kraken": "Kraken", "sea": "Kraken", "kraken": "Kraken",
        "st louis blues": "Blues", "stl": "Blues", "blues": "Blues",
        "tampa bay lightning": "Lightning", "tbl": "Lightning", "lightning": "Lightning", "bolts": "Lightning",
        "toronto maple leafs": "Maple Leafs", "tor": "Maple Leafs", "maple leafs": "Maple Leafs", "leafs": "Maple Leafs",
        "utah hockey club": "Utah HC", "utah mammoth": "Mammoth", "uta": "Utah HC",
        "vancouver canucks": "Canucks", "van": "Canucks", "canucks": "Canucks",
        "vegas golden knights": "Golden Knights", "vgk": "Golden Knights", "golden knights": "Golden Knights",
        "washington capitals": "Capitals", "wsh": "Capitals", "capitals": "Capitals", "caps": "Capitals",
        "winnipeg jets": "Jets", "wpg": "Jets", "jets": "Jets",
    },
    "MLB": {
        "arizona diamondbacks": "Diamondbacks", "ari": "Diamondbacks", "diamondbacks": "Diamondbacks", "dbacks": "Diamondbacks",
        "atlanta braves": "Braves", "atl": "Braves", "braves": "Braves",
        "baltimore orioles": "Orioles", "bal": "Orioles", "orioles": "Orioles",
        "boston red sox": "Red Sox", "bos": "Red Sox", "red sox": "Red Sox",
        "chicago cubs": "Cubs", "chc": "Cubs", "cubs": "Cubs",
        "chicago white sox": "White Sox", "chw": "White Sox", "white sox": "White Sox",
        "cincinnati reds": "Reds", "cin": "Reds", "reds": "Reds",
        "cleveland guardians": "Guardians", "cle": "Guardians", "guardians": "Guardians",
        "colorado rockies": "Rockies", "col": "Rockies", "rockies": "Rockies",
        "detroit tigers": "Tigers", "det": "Tigers", "tigers": "Tigers",
        "houston astros": "Astros", "hou": "Astros", "astros": "Astros",
        "kansas city royals": "Royals", "kc": "Royals", "royals": "Royals",
        "los angeles angels": "Angels", "laa": "Angels", "angels": "Angels",
        "los angeles dodgers": "Dodgers", "lad": "Dodgers", "dodgers": "Dodgers",
        "miami marlins": "Marlins", "mia": "Marlins", "marlins": "Marlins",
        "milwaukee brewers": "Brewers", "mil": "Brewers", "brewers": "Brewers",
        "minnesota twins": "Twins", "min": "Twins", "twins": "Twins",
        "new york mets": "Mets", "nym": "Mets", "mets": "Mets",
        "new york yankees": "Yankees", "nyy": "Yankees", "yankees": "Yankees",
        "athletics": "Athletics", "oakland athletics": "Athletics", "sacramento athletics": "Athletics", "ath": "Athletics", "oak": "Athletics",
        "philadelphia phillies": "Phillies", "phi": "Phillies", "phillies": "Phillies",
        "pittsburgh pirates": "Pirates", "pit": "Pirates", "pirates": "Pirates",
        "san diego padres": "Padres", "sd": "Padres", "padres": "Padres",
        "san francisco giants": "Giants", "sf": "Giants", "giants": "Giants",
        "seattle mariners": "Mariners", "sea": "Mariners", "mariners": "Mariners",
        "st louis cardinals": "Cardinals", "stl": "Cardinals", "cardinals": "Cardinals",
        "tampa bay rays": "Rays", "tb": "Rays", "rays": "Rays",
        "texas rangers": "Rangers", "tex": "Rangers", "rangers": "Rangers",
        "toronto blue jays": "Blue Jays", "tor": "Blue Jays", "blue jays": "Blue Jays", "jays": "Blue Jays",
        "washington nationals": "Nationals", "was": "Nationals", "nationals": "Nationals", "nats": "Nationals",
    },
}

# Common College School Normalizations (CFB & CBB -> Clean School Name)
COLLEGE_SCHOOL_ALIASES: Dict[str, str] = {
    "alabama crimson tide": "Alabama", "bama": "Alabama",
    "ohio state buckeyes": "Ohio State", "osu": "Ohio State",
    "georgia bulldogs": "Georgia", "uga": "Georgia",
    "michigan wolverines": "Michigan",
    "texas longhorns": "Texas",
    "notre dame fighting irish": "Notre Dame",
    "duke blue devils": "Duke",
    "north carolina tar heels": "North Carolina", "unc": "North Carolina",
    "kansas jayhawks": "Kansas", "ku": "Kansas",
    "kentucky wildcats": "Kentucky", "uk": "Kentucky",
    "uconn huskies": "UConn", "connecticut huskies": "UConn", "connecticut": "UConn",
    "gonzaga bulldogs": "Gonzaga",
    "purdue boilermakers": "Purdue",
    "houston cougars": "Houston",
    "wisconsin badgers": "Wisconsin",
    "marquette golden eagles": "Marquette",
    "penn state nittany lions": "Penn State",
    "oregon ducks": "Oregon",
    "usc trojans": "USC", "southern california": "USC",
    "ucla bruins": "UCLA",
    "lsu tigers": "LSU",
    "ole miss rebels": "Ole Miss", "mississippi": "Ole Miss",
    "tennessee volunteers": "Tennessee",
    "florida gators": "Florida",
    "auburn tigers": "Auburn",
    "michigan state spartans": "Michigan State",
    "iowa hawkeyes": "Iowa",
    "iowa state cyclones": "Iowa State",
}


def _clean_key(raw: str) -> str:
    cleaned = re.sub(r"[^\w\s\-']", "", raw.strip().lower())
    return re.sub(r"\s+", " ", cleaned)


def normalize_entity(sport: str, raw_name: str) -> str:
    """
    Normalizes entity names across all 9 sports:
    - NFL, NBA, NHL, MLB -> Clean Mascot Name (e.g., 'Packers', 'Bucks', 'Brewers')
    - CFB, CBB -> Clean School Name (e.g., 'Wisconsin', 'Duke')
    - MMA, Tennis, Golf -> Clean Full Name (e.g., 'Islam Makhachev', 'Jannik Sinner')
    """
    sport_up = sport.strip().upper()
    if not raw_name:
        return ""

    key = _clean_key(raw_name)

    if sport_up in PRO_TEAM_ALIASES:
        sport_map = PRO_TEAM_ALIASES[sport_up]
        if key in sport_map:
            return sport_map[key]
        return raw_name.strip().split()[-1].title()

    if sport_up in {"CFB", "CBB"}:
        if key in COLLEGE_SCHOOL_ALIASES:
            return COLLEGE_SCHOOL_ALIASES[key]
        parts = raw_name.strip().split()
        if len(parts) > 1:
            return " ".join(parts[:-1]).title()
        return raw_name.strip().title()

    # MMA, TENNIS, GOLF -> Clean Full Name
    return " ".join(part.capitalize() for part in raw_name.strip().split())


def make_event_id(
    sport: str,
    game_date: str,
    away_raw: str,
    home_raw: str,
    game_num: int = 1,
) -> str:
    """
    Generates a doubleheader-safe canonical event ID:
    SPORT::DATE::GAME_NUM::AWAY@HOME
    """
    sport_up = sport.strip().upper()
    date_clean = game_date.strip()[:10]
    away_clean = normalize_entity(sport_up, away_raw)
    home_clean = normalize_entity(sport_up, home_raw)
    gnum = max(1, int(game_num))
    return f"{sport_up}::{date_clean}::{gnum}::{away_clean}@{home_clean}"


if __name__ == "__main__":
    print("NFL:", make_event_id("NFL", "2026-12-27", "Green Bay Packers", "CHI"))
    print("CBB:", make_event_id("CBB", "2026-12-27", "Duke Blue Devils", "North Carolina Tar Heels"))
    print("MLB DH G2:", make_event_id("MLB", "2026-07-04", "Milwaukee Brewers", "CHC", game_num=2))
    print("MMA:", make_event_id("MMA", "2026-12-27", "islam makhachev", "arman tsarukyan"))
