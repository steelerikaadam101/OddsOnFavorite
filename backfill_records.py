import re, json, sqlite3, urllib.request
from datetime import datetime, timezone
from team_mapper import normalize_entity

DB_PATH = "sports_app.db"
ESPN_BASE = "https://site.api.espn.com/apis/v2/sports"
TR_BASE = "https://teamrankings.com"

ESPN_STANDINGS = {
    "NFL": f"{ESPN_BASE}/football/nfl/standings",
    "CFB": f"{ESPN_BASE}/football/college-football/standings",
    "NBA": f"{ESPN_BASE}/basketball/nba/standings",
    "CBB": f"{ESPN_BASE}/basketball/mens-college-basketball/standings",
    "NHL": f"{ESPN_BASE}/hockey/nhl/standings",
}

TR_ATS_URLS = {
    "NFL": f"{TR_BASE}/nfl/trends/ats_trends/",
    "CFB": f"{TR_BASE}/ncf/trends/ats_trends/",
    "NBA": f"{TR_BASE}/nba/trends/ats_trends/",
    "CBB": f"{TR_BASE}/ncb/trends/ats_trends/",
    "NHL": f"{TR_BASE}/nhl/trends/ats_trends/",
}

TR_OU_URLS = {
    "NFL": f"{TR_BASE}/nfl/trends/ou_trends/",
    "CFB": f"{TR_BASE}/ncf/trends/ou_trends/",
    "NBA": f"{TR_BASE}/nba/trends/ou_trends/",
    "CBB": f"{TR_BASE}/ncb/trends/ou_trends/",
    "NHL": f"{TR_BASE}/nhl/trends/ou_trends/",
}

def fetch_url(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.read().decode("utf-8", errors="ignore")

def parse_tr_table(html: str) -> dict:
    out = {}
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", html, flags=re.S | re.I)
    for row in rows:
        cells = [re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, flags=re.S | re.I)]
        if len(cells) >= 2:
            team = cells[0].strip()
            rec = cells[1].strip()
            if team and re.match(r"^\d+-\d+(-\d+)?$", rec):
                out[team] = rec
    return out

def extract_espn_entries(node: dict, conf_name: str = "", out: list = None):
    if out is None:
        out = []
    cur_conf = node.get("name") or node.get("abbreviation") or conf_name
    if "standings" in node and isinstance(node["standings"], dict):
        for ent in node["standings"].get("entries", []):
            tm = ent.get("team", {})
            tname = tm.get("displayName") or tm.get("name") or ""
            stats = {s.get("name"): s.get("displayValue") for s in ent.get("stats", [])}
            out.append({
                "team_name": tname,
                "conference": cur_conf,
                "overall": stats.get("overall") or stats.get("record") or "0-0",
                "home": stats.get("Home") or stats.get("home") or "0-0",
                "away": stats.get("Road") or stats.get("Away") or stats.get("away") or "0-0",
                "conf": stats.get("vs. Conf.") or stats.get("Conference") or "0-0",
            })
    for ch in node.get("children", []):
        extract_espn_entries(ch, cur_conf, out)
    return out


def _tr_clean(s):
    import re, unicodedata
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode("ascii").lower()
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    s = s.replace("la clippers", "los angeles clippers").replace("la lakers", "los angeles lakers")
    s = s.replace("okla city", "oklahoma city").replace("golden st", "golden state")
    for a, b in [(" st ", " state "), (" st", " state"), ("se ", "southeast "), ("sw ", "southwest "), ("nw ", "northwest "), ("ne ", "northeast "), ("csu ", "cal state "), ("n ", "north "), ("s ", "south "), ("e ", "east "), ("w ", "west "), ("cent ", "central "), ("miss ", "mississippi "), ("wash ", "washington "), ("mich ", "michigan "), ("ill ", "illinois "), ("ind ", "indiana "), ("ala ", "alabama "), ("ark ", "arkansas "), ("colo ", "colorado "), ("conn ", "connecticut "), ("fla ", "florida "), ("ga ", "georgia "), ("kan ", "kansas "), ("ky ", "kentucky "), ("la ", "louisiana "), ("mass ", "massachusetts "), ("minn ", "minnesota "), ("mo ", "missouri "), ("neb ", "nebraska "), ("nev ", "nevada "), ("okla ", "oklahoma "), ("ore ", "oregon "), ("penn ", "pennsylvania "), ("tenn ", "tennessee "), ("tex ", "texas "), ("va ", "virginia "), ("wis ", "wisconsin ")]:
        if s.startswith(a):
            s = b + s[len(a):]
        s = s.replace(" " + a, " " + b)
    return re.sub(r"\s+", " ", s).strip()

def _lookup_tr(sport, tname, norm, raw_map):
    if not raw_map:
        return "0-0-0"
    for k, v in raw_map.items():
        if normalize_entity(sport, k) == norm:
            return v
    target = _tr_clean(tname)
    for k, v in sorted(raw_map.items(), key=lambda x: len(x[0]), reverse=True):
        ck = _tr_clean(k)
        if ck and (target == ck or target.startswith(ck + " ")):
            return v
    return "0-0-0"

def run_backfill():
    conn = sqlite3.connect(DB_PATH)
    now_iso = datetime.now(timezone.utc).isoformat()
    total_saved = 0

    for sport, url in ESPN_STANDINGS.items():
        try:
            data = json.loads(fetch_url(url))
            entries = extract_espn_entries(data)
        except Exception as e:
            print(f"⚠️ {sport} ESPN standings skipped: {e}")
            entries = []

        ats_map, ou_map = {}, {}
        try:
            raw_ats = parse_tr_table(fetch_url(TR_ATS_URLS[sport]))
            for k, v in raw_ats.items():
                ats_map[normalize_entity(sport, k)] = v
        except Exception as e:
            print(f"⚠️ {sport} ATS trends skipped: {e}")

        try:
            raw_ou = parse_tr_table(fetch_url(TR_OU_URLS[sport]))
            for k, v in raw_ou.items():
                ou_map[normalize_entity(sport, k)] = v
        except Exception as e:
            print(f"⚠️ {sport} O/U trends skipped: {e}")

        sport_count = 0
        for e in entries:
            tname = e["team_name"]
            if not tname:
                continue
            norm = normalize_entity(sport, tname)
            tid = f"{sport}::{norm}"
            ats_rec = _lookup_tr(sport, tname, norm, raw_ats if "raw_ats" in locals() else {})
            ou_rec = _lookup_tr(sport, tname, norm, raw_ou if "raw_ou" in locals() else {})

            conn.execute(
                """
                INSERT OR REPLACE INTO team_profiles (
                    team_id, sport, team_name, conference, overall_record, ats_record,
                    ou_record, home_record, road_record, away_record, conf_record, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tid, sport, tname, e["conference"], e["overall"], ats_rec,
                    ou_rec, e["home"], e["away"], e["away"], e["conf"], now_iso
                ),
            )
            sport_count += 1
            total_saved += 1
        print(f"✅ {sport}: Backfilled {sport_count} teams (SU + ATS={len(ats_map)} + O/U={len(ou_map)})")

    conn.commit()
    conn.close()
    print(f"🎯 Total team profiles updated: {total_saved}")

if __name__ == "__main__":
    run_backfill()
