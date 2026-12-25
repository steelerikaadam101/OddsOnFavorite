import re
from typing import Dict

# Clean Mascot Names for Pro Leagues (NFL, NBA, NHL, MLB)
PRO_TEAM_ALIASES: Dict[str, Dict[str, str]] = {
    "NFL": {
        "arizona": "Cardinals", "arizona cardinals": "Cardinals", "ari": "Cardinals", "cardinals": "Cardinals",
        "atlanta": "Falcons", "atlanta falcons": "Falcons", "atl": "Falcons", "falcons": "Falcons",
        "baltimore": "Ravens", "baltimore ravens": "Ravens", "bal": "Ravens", "ravens": "Ravens",
        "buffalo": "Bills", "buffalo bills": "Bills", "buf": "Bills", "bills": "Bills",
        "carolina": "Panthers", "carolina panthers": "Panthers", "car": "Panthers", "panthers": "Panthers",
        "chicago": "Bears", "chicago bears": "Bears", "chi": "Bears", "bears": "Bears",
        "cincinnati": "Bengals", "cincinnati bengals": "Bengals", "cin": "Bengals", "bengals": "Bengals",
        "cleveland": "Browns", "cleveland browns": "Browns", "cle": "Browns", "browns": "Browns",
        "dallas": "Cowboys", "dallas cowboys": "Cowboys", "dal": "Cowboys", "cowboys": "Cowboys",
        "denver": "Broncos", "denver broncos": "Broncos", "den": "Broncos", "broncos": "Broncos",
        "detroit": "Lions", "detroit lions": "Lions", "det": "Lions", "lions": "Lions",
        "green bay": "Packers", "green bay packers": "Packers", "gb": "Packers", "packers": "Packers",
        "houston": "Texans", "houston texans": "Texans", "hou": "Texans", "texans": "Texans",
        "indianapolis": "Colts", "indianapolis colts": "Colts", "ind": "Colts", "colts": "Colts",
        "jacksonville": "Jaguars", "jacksonville jaguars": "Jaguars", "jax": "Jaguars", "jaguars": "Jaguars",
        "kansas city": "Chiefs", "kansas city chiefs": "Chiefs", "kc": "Chiefs", "chiefs": "Chiefs",
        "las vegas": "Raiders", "las vegas raiders": "Raiders", "lv": "Raiders", "raiders": "Raiders",
        "los angeles chargers": "Chargers", "la chargers": "Chargers", "lac": "Chargers", "chargers": "Chargers",
        "los angeles rams": "Rams", "la rams": "Rams", "lar": "Rams", "rams": "Rams",
        "miami": "Dolphins", "miami dolphins": "Dolphins", "mia": "Dolphins", "dolphins": "Dolphins",
        "minnesota": "Vikings", "minnesota vikings": "Vikings", "min": "Vikings", "vikings": "Vikings",
        "new england": "Patriots", "new england patriots": "Patriots", "ne": "Patriots", "patriots": "Patriots",
        "new orleans": "Saints", "new orleans saints": "Saints", "no": "Saints", "saints": "Saints",
        "new york giants": "Giants", "ny giants": "Giants", "nyg": "Giants", "giants": "Giants",
        "new york jets": "Jets", "ny jets": "Jets", "nyj": "Jets", "jets": "Jets",
        "philadelphia": "Eagles", "philadelphia eagles": "Eagles", "phi": "Eagles", "eagles": "Eagles",
        "pittsburgh": "Steelers", "pittsburgh steelers": "Steelers", "pit": "Steelers", "steelers": "Steelers",
        "san francisco": "49ers", "san francisco 49ers": "49ers", "sf": "49ers", "49ers": "49ers",
        "seattle": "Seahawks", "seattle seahawks": "Seahawks", "sea": "Seahawks", "seahawks": "Seahawks",
        "tampa bay": "Buccaneers", "tampa bay buccaneers": "Buccaneers", "tb": "Buccaneers", "buccaneers": "Buccaneers", "bucs": "Buccaneers",
        "tennessee": "Titans", "tennessee titans": "Titans", "ten": "Titans", "titans": "Titans",
        "washington": "Commanders", "washington commanders": "Commanders", "was": "Commanders", "commanders": "Commanders",
    },
    "NBA": {
        "atlanta hawks": "Hawks", "atl": "Hawks", "hawks": "Hawks",
        "boston celtics": "Celtics", "bos": "Celtics", "celtics": "Celtics",
        "brooklyn nets": "Nets", "bkn": "Nets", "nets": "Nets",
        "charlotte hornets": "Hornets", "cha": "Hornets", "hornets": "Hornets",
        "chicago bulls": "Bulls", "chi": "Bulls", "bulls": "Bulls",
        "cleveland cavaliers": "Cavaliers", "cle": "Cavaliers", "cavaliers": "Cavaliers", "cavs": "Cavaliers",
        "dallas mavericks": "Mavericks", "dal": "Mavericks", "mavericks": "Mavericks", "mavs": "Mavericks",
        "denver nuggets": "Nuggets", "den": "Nuggets", "nuggets": "Nuggets",
        "detroit pistons": "Pistons", "det": "Pistons", "pistons": "Pistons",
        "golden state warriors": "Warriors", "gsw": "Warriors", "warriors": "Warriors",
        "houston rockets": "Rockets", "hou": "Rockets", "rockets": "Rockets",
        "indiana pacers": "Pacers", "ind": "Pacers", "pacers": "Pacers",
        "los angeles clippers": "Clippers", "la clippers": "Clippers", "lac": "Clippers", "clippers": "Clippers",
        "los angeles lakers": "Lakers", "la lakers": "Lakers", "lal": "Lakers", "lakers": "Lakers",
        "memphis grizzlies": "Grizzlies", "mem": "Grizzlies", "grizzlies": "Grizzlies",
        "miami heat": "Heat", "mia": "Heat", "heat": "Heat",
        "milwaukee bucks": "Bucks", "mil": "Bucks", "bucks": "Bucks",
        "minnesota timberwolves": "Timberwolves", "min": "Timberwolves", "timberwolves": "Timberwolves", "wolves": "Timberwolves",
        "new orleans pelicans": "Pelicans", "nop": "Pelicans", "pelicans": "Pelicans",
        "new york knicks": "Knicks", "nyk": "Knicks", "knicks": "Knicks",
        "oklahoma city thunder": "Thunder", "okc": "Thunder", "thunder": "Thunder",
        "orlando magic": "Magic", "orl": "Magic", "magic": "Magic",
        "philadelphia 76ers": "76ers", "phi": "76ers", "76ers": "76ers", "sixers": "76ers",
        "phoenix suns": "Suns", "phx": "Suns", "suns": "Suns",
        "portland trail blazers": "Trail Blazers", "por": "Trail Blazers", "trail blazers": "Trail Blazers", "blazers": "Trail Blazers",
        "sacramento kings": "Kings", "sac": "Kings", "kings": "Kings",
        "san antonio spurs": "Spurs", "sas": "Spurs", "spurs": "Spurs",
        "toronto raptors": "Raptors", "tor": "Raptors", "raptors": "Raptors",
        "utah jazz": "Jazz", "uta": "Jazz", "jazz": "Jazz",
        "washington wizards": "Wizards", "was": "Wizards", "wizards": "Wizards",
    },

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
