import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
from database import get_connection
from team_mapper import make_event_id, normalize_entity

def _extract_pcts(text: str) -> List[float]:
    return [float(m) for m in re.findall(r"(\d{1,3}(?:\.\d+)?)\s*%", text)]

def _extract_odds(text: str) -> Optional[int]:
    m = re.search(r"(?<!\d)([+-]\d{3,4})(?!\d)", text)
    return int(m.group(1)) if m else None

def _extract_line(text: str) -> Optional[float]:
    # Matches spread lines (-4.5, +4.5) or total numbers (211.5)
    m = re.search(r"([+-]?\d{1,3}(?:\.\d+)?)", text)
    return float(m.group(1)) if m else None

def parse_draftkings_bulk(raw_text: str, sport: str, game_date: str) -> List[Dict[str, Any]]:
    """
    Parses bulk copy-paste from DraftKings Network Splits page:
    Header: 'Away Team @ Home Team'
    Market Order: MONEYLINE -> SPREAD -> TOTAL
    Columns: SELECTION | ODDS | HANDLE % | BETS %
    """
    sport_up = sport.strip().upper()
    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
    parsed_games: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None
    section: Optional[str] = None
    row_buffer: List[str] = []

    def _flush_section():
        nonlocal row_buffer
        if not current or not section or not row_buffer:
            row_buffer = []
            return

        # Group lines into 2 selection rows per market
        combined = "\n".join(row_buffer)
        pcts = _extract_pcts(combined)
        # Expecting 4 percentages per market: [row1_handle, row1_bets, row2_handle, row2_bets]
        if len(pcts) >= 4:
            r1_handle, r1_bets, r2_handle, r2_bets = pcts[0], pcts[1], pcts[2], pcts[3]
            if section == "MONEYLINE":
                # Identify which row is home vs away
                row1_text = row_buffer[0]
                is_r1_home = normalize_entity(sport_up, row1_text.split("+")[0].split("-")[0]) == current["home_team"]
                if is_r1_home:
                    current["dk_ml_home_money"], current["dk_ml_home_tickets"] = r1_handle, r1_bets
                    current["dk_ml_away_money"], current["dk_ml_away_tickets"] = r2_handle, r2_bets
                else:
                    current["dk_ml_away_money"], current["dk_ml_away_tickets"] = r1_handle, r1_bets
                    current["dk_ml_home_money"], current["dk_ml_home_tickets"] = r2_handle, r2_bets

            elif section == "SPREAD":
                row1_text = row_buffer[0]
                team_part = re.sub(r"[+-]\d+(?:\.\d+)?.*$", "", row1_text).strip()
                is_r1_home = normalize_entity(sport_up, team_part) == current["home_team"]
                if is_r1_home:
                    current["dk_spread_home_money"], current["dk_spread_home_tickets"] = r1_handle, r1_bets
                    current["dk_spread_away_money"], current["dk_spread_away_tickets"] = r2_handle, r2_bets
                else:
                    current["dk_spread_away_money"], current["dk_spread_away_tickets"] = r1_handle, r1_bets
                    current["dk_spread_home_money"], current["dk_spread_home_tickets"] = r2_handle, r2_bets

            elif section == "TOTAL":
                is_r1_over = "over" in combined.lower().split("%")[0]
                if is_r1_over:
                    current["dk_total_over_money"], current["dk_total_over_tickets"] = r1_handle, r1_bets
                    current["dk_total_under_money"], current["dk_total_under_tickets"] = r2_handle, r2_bets
                else:
                    current["dk_total_under_money"], current["dk_total_under_tickets"] = r1_handle, r1_bets
                    current["dk_total_over_money"], current["dk_total_over_tickets"] = r2_handle, r2_bets

        row_buffer = []

    for ln in lines:
        # Detect matchup header: "SA Spurs @ NY Knicks"
        if "@" in ln and not any(k in ln.upper() for k in ["MONEYLINE", "SPREAD", "TOTAL", "ODDS", "HANDLE"]):
            _flush_section()
            if current:
                parsed_games.append(current)
            parts = ln.split("@", 1)
            away_clean = normalize_entity(sport_up, parts[0])
            home_clean = normalize_entity(sport_up, parts[1])
            current = {
                "event_id": make_event_id(sport_up, game_date, away_clean, home_clean),
                "sport": sport_up,
                "game_date": game_date,
                "source": "DraftKings",
                "away_team": away_clean,
                "home_team": home_clean,
            }
            section = None
            continue

        up = ln.upper()
        if up in {"MONEYLINE", "SPREAD", "TOTAL"}:
            _flush_section()
            section = up
            continue

        if up.startswith("SELECTION") or up.startswith("BEST ") or up.startswith("FRI ") or up.startswith("SAT ") or up.startswith("SUN ") or up.startswith("MON ") or up.startswith("TUE ") or up.startswith("WED ") or up.startswith("THU "):
            continue

        if current and section:
            row_buffer.append(ln)

    _flush_section()
    if current:
        parsed_games.append(current)

    return parsed_games or _vparse(raw_text,sport,game_date,"DraftKings")

def parse_cleatz_bulk(raw_text: str, sport: str, game_date: str) -> List[Dict[str, Any]]:
    """
    Parses copy-paste from Cleatz Public Betting pages:
      1) Single-tab full-page or single-card copy ("BYU vs Georgia", 2 pcts: Bets % then Handle %)
      2) Multi-section copy ("Away at Home", SPREAD / TOTAL / MONEYLINE headers, 4 pcts)
    Always maps Handle % -> *_money and Bets % -> *_tickets.
    """
    sport_up = sport.strip().upper()
    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
    parsed_games: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None
    section: Optional[str] = None
    page_market: Optional[str] = None
    row_buffer: List[str] = []

    def _infer_market_from_card(buf: List[str], combined_low: str) -> Optional[str]:
        if re.search(r"\b(over|under)\s+\d", combined_low):
            return "TOTAL"
        if page_market in ("SPREAD", "TOTAL", "MONEYLINE"):
            return page_market
        first_line = buf[0] if buf else ""
        if re.search(r"[+-]\d+(?:\.5)?\b", first_line):
            return "SPREAD"
        return "MONEYLINE"

    def _flush_cleatz_section():
        nonlocal row_buffer
        if not current or not row_buffer:
            row_buffer = []
            return

        # Filter out sharp-money badge lines so "(SPREAD)"/"(TOTAL)" badges don't pollute parsing
        clean_buf = [
            b for b in row_buffer
            if not b.upper().startswith("SHARP MONEY")
            and "TO WIN" not in b.upper()
            and "PARTNER LINKS" not in b.upper()
        ]
        if not clean_buf:
            row_buffer = []
            return

        combined = "\n".join(clean_buf)
        pcts = _extract_pcts(combined)
        mkt = section or _infer_market_from_card(clean_buf, combined.lower())

        # Case A: 4 percentages (both sides shown: row1_handle, row1_bets, row2_handle, row2_bets)
        if len(pcts) >= 4 and mkt in ("SPREAD", "TOTAL", "MONEYLINE"):
            r1_handle, r1_bets, r2_handle, r2_bets = pcts[0], pcts[1], pcts[2], pcts[3]
            row_text = clean_buf[0]
            if mkt == "SPREAD":
                team_part = re.sub(r"[+-]?\d+(?:\.\d+)?%", "", row_text).strip()
                team_part = re.sub(r"[+-]\d+(?:\.5)?$", "", team_part).strip()
                is_r1_home = normalize_entity(sport_up, team_part) == current["home_team"]
                if is_r1_home:
                    current["cl_spread_home_money"], current["cl_spread_home_tickets"] = r1_handle, r1_bets
                    current["cl_spread_away_money"], current["cl_spread_away_tickets"] = r2_handle, r2_bets
                else:
                    current["cl_spread_away_money"], current["cl_spread_away_tickets"] = r1_handle, r1_bets
                    current["cl_spread_home_money"], current["cl_spread_home_tickets"] = r2_handle, r2_bets
            elif mkt == "TOTAL":
                is_r1_over = "over" in combined.lower().split("%")[0]
                if is_r1_over:
                    current["cl_total_over_money"], current["cl_total_over_tickets"] = r1_handle, r1_bets
                    current["cl_total_under_money"], current["cl_total_under_tickets"] = r2_handle, r2_bets
                else:
                    current["cl_total_under_money"], current["cl_total_under_tickets"] = r1_handle, r1_bets
                    current["cl_total_over_money"], current["cl_total_over_tickets"] = r2_handle, r2_bets
            elif mkt == "MONEYLINE":
                team_part = re.sub(r"[+-]?\d+(?:\.\d+)?%", "", row_text).strip()
                is_r1_home = normalize_entity(sport_up, team_part) == current["home_team"]
                if is_r1_home:
                    current["cl_ml_home_money"], current["cl_ml_home_tickets"] = r1_handle, r1_bets
                    current["cl_ml_away_money"], current["cl_ml_away_tickets"] = r2_handle, r2_bets
                else:
                    current["cl_ml_away_money"], current["cl_ml_away_tickets"] = r1_handle, r1_bets
                    current["cl_ml_home_money"], current["cl_ml_home_tickets"] = r2_handle, r2_bets

        # Case B: 2 percentages (Cleatz single-side card: Bets X% first, Handle Y% second)
        elif len(pcts) >= 2 and mkt in ("SPREAD", "TOTAL", "MONEYLINE"):
            low = combined.lower()
            if "handle" in low and "bets" in low and low.index("handle") < low.index("bets"):
                s1_handle, s1_bets = pcts[0], pcts[1]
            else:
                s1_bets, s1_handle = pcts[0], pcts[1]
            s2_bets = round(100.0 - s1_bets, 1)
            s2_handle = round(100.0 - s1_handle, 1)

            row_text = clean_buf[0]
            if mkt == "SPREAD":
                team_part = re.sub(r"[+-]\d+(?:\.5)?\b", "", row_text).strip()
                is_s1_home = normalize_entity(sport_up, team_part) == current["home_team"]
                if is_s1_home:
                    current["cl_spread_home_money"], current["cl_spread_home_tickets"] = s1_handle, s1_bets
                    current["cl_spread_away_money"], current["cl_spread_away_tickets"] = s2_handle, s2_bets
                else:
                    current["cl_spread_away_money"], current["cl_spread_away_tickets"] = s1_handle, s1_bets
                    current["cl_spread_home_money"], current["cl_spread_home_tickets"] = s2_handle, s2_bets
            elif mkt == "TOTAL":
                is_s1_over = "over" in row_text.lower()
                if is_s1_over:
                    current["cl_total_over_money"], current["cl_total_over_tickets"] = s1_handle, s1_bets
                    current["cl_total_under_money"], current["cl_total_under_tickets"] = s2_handle, s2_bets
                else:
                    current["cl_total_under_money"], current["cl_total_under_tickets"] = s1_handle, s1_bets
                    current["cl_total_over_money"], current["cl_total_over_tickets"] = s2_handle, s2_bets
            elif mkt == "MONEYLINE":
                is_s1_home = normalize_entity(sport_up, row_text) == current["home_team"]
                if is_s1_home:
                    current["cl_ml_home_money"], current["cl_ml_home_tickets"] = s1_handle, s1_bets
                    current["cl_ml_away_money"], current["cl_ml_away_tickets"] = s2_handle, s2_bets
                else:
                    current["cl_ml_away_money"], current["cl_ml_away_tickets"] = s1_handle, s1_bets
                    current["cl_ml_home_money"], current["cl_ml_home_tickets"] = s2_handle, s2_bets

        row_buffer = []

    for ln in lines:
        up_clean = ln.replace("|", "").strip().upper()

        # Detect Cleatz top tab bar if copied via Ctrl+A (e.g., "Spread Total Moneyline" or standalone tab)
        if up_clean in ("SPREAD TOTAL MONEYLINE", "SPREAD TOTAL ML"):
            continue
        if up_clean in ("SPREAD", "TOTAL", "MONEYLINE"):
            if current and row_buffer:
                _flush_cleatz_section()
                section = up_clean
            else:
                page_market = up_clean
            continue

        # Detect matchup header: "BYU vs Georgia" or "San Antonio Spurs at New York Knicks"
        if re.search(r"\s+(?:vs\.?|at|@)\s+", ln, flags=re.IGNORECASE) and "updated" not in ln.lower() and "price per" not in ln.lower():
            clean_header = re.split(r"\b(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\b|\d{1,2}:\d{2}\s*(?:AM|PM)", ln, maxsplit=1, flags=re.IGNORECASE)[0].strip()
            parts = re.split(r"\s+(?:vs\.?|at|@)\s+", clean_header, maxsplit=1, flags=re.IGNORECASE)
            if len(parts) == 2 and len(parts[0]) <= 40 and len(parts[1]) <= 40:
                _flush_cleatz_section()
                if current:
                    parsed_games.append(current)
                away_clean = normalize_entity(sport_up, parts[0])
                home_clean = normalize_entity(sport_up, parts[1])
                current = {
                    "event_id": make_event_id(sport_up, game_date, away_clean, home_clean),
                    "sport": sport_up,
                    "game_date": game_date,
                    "source": "cleatz",
                    "away_team": away_clean,
                    "home_team": home_clean,
                }
                section = None
                continue

        if any(skip in up_clean for skip in ["GAP", "REVENUE", "MARKET MOVEMENT", "FADE PUBLIC", "PRICE PER"]):
            continue

        if current:
            row_buffer.append(ln)

    _flush_cleatz_section()
    if current:
        parsed_games.append(current)

    return parsed_games or _vparse(raw_text, sport, game_date, "Cleatz")

def save_parsed_splits(parsed_games: List[Dict[str, Any]], db_path=None) -> Dict[str, int]:
    """
    Saves DraftKings or Cleatz splits into `games` and logs every individual gap %
    into `gap_performance` (0 API credits). Protects LIVE/FINAL games from overwrites.
    """
    updated = 0
    skipped_live = 0
    now = datetime.utcnow().isoformat()

    with get_connection(db_path) as conn:
        for item in parsed_games:
            eid = item["event_id"]
            row = conn.execute("SELECT status, pregame_spread_home_odds, pregame_spread_away_odds, pregame_over_odds, pregame_under_odds, pregame_ml_home, pregame_ml_away FROM games WHERE event_id = ?;", (eid,)).fetchone()
            if row and (dict(row).get("status") or "").upper() in ("LIVE", "IN_PROGRESS", "FINAL", "COMPLETED"):
                skipped_live += 1
                continue
            if row and (dict(row).get("status") or "").upper() in {"LIVE", "IN_PROGRESS", "FINAL", "COMPLETED"}:
                skipped_live += 1
                continue

            source = item["source"]
            prefix = "dk" if source == "DraftKings" else "cl"
            fields = [
                f"{prefix}_spread_away_tickets", f"{prefix}_spread_home_tickets",
                f"{prefix}_spread_away_money",   f"{prefix}_spread_home_money",
                f"{prefix}_total_over_tickets",  f"{prefix}_total_under_tickets",
                f"{prefix}_total_over_money",    f"{prefix}_total_under_money",
                f"{prefix}_ml_away_tickets",     f"{prefix}_ml_home_tickets",
                f"{prefix}_ml_away_money",       f"{prefix}_ml_home_money",
            ]
            set_clauses = [f"{f} = ?" for f in fields if f in item]
            values = [item[f] for f in fields if f in item]
            if not set_clauses:
                continue

            set_clauses.append("updated_at = ?")
            values.extend([now, eid])
            conn.execute(f"UPDATE games SET {', '.join(set_clauses)} WHERE event_id = ?;", values)

            # Log 100% of positive/zero/negative gaps into gap_performance for Stage 2 learning
            gap_pairs = [
                ("SPREAD", "AWAY", item.get(f"{prefix}_spread_away_tickets"), item.get(f"{prefix}_spread_away_money"), (row["pregame_spread_away_odds"] if row else None)),
                ("SPREAD", "HOME", item.get(f"{prefix}_spread_home_tickets"), item.get(f"{prefix}_spread_home_money"), (row["pregame_spread_home_odds"] if row else None)),
                ("TOTAL",  "OVER", item.get(f"{prefix}_total_over_tickets"),  item.get(f"{prefix}_total_over_money"),  (row["pregame_over_odds"] if row else None)),
                ("TOTAL",  "UNDER",item.get(f"{prefix}_total_under_tickets"), item.get(f"{prefix}_total_under_money"), (row["pregame_under_odds"] if row else None)),
                ("ML",     "AWAY", item.get(f"{prefix}_ml_away_tickets"),     item.get(f"{prefix}_ml_away_money"),     (row["pregame_ml_away"] if row else None)),
                ("ML",     "HOME", item.get(f"{prefix}_ml_home_tickets"),     item.get(f"{prefix}_ml_home_money"),     (row["pregame_ml_home"] if row else None)),
            ]
            for mkt, side, tix, mon, odds in gap_pairs:
                if tix is not None and mon is not None:
                    gap_int = int(round(mon - tix))
                    conn.execute("""
                        INSERT OR REPLACE INTO gap_performance (
                            event_id, sport, game_date, source, market, side,
                            ticket_pct, money_pct, gap_pct, odds
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """, (eid, item["sport"], item["game_date"], source, mkt, side, tix, mon, gap_int, odds))

            updated += 1
        conn.commit()

    return {"updated": updated, "skipped_live": skipped_live}

if __name__ == "__main__":
    sample_dk = """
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
    sample_cl = """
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
    print("DK Parsed:", parse_draftkings_bulk(sample_dk, "NBA", "2026-12-25"))
    print("Cleatz Parsed:", parse_cleatz_bulk(sample_cl, "NBA", "2026-12-25"))

def _vparse(raw,sp,dt,src):
 ls=[x.strip() for x in raw.splitlines() if x.strip()]
 pfx="dk" if src=="DraftKings" else "cl"
 ent=[];i=0
 while i<len(ls):
  if not re.match(r"^[+-]?\d+(\.\d+)?%?$",ls[i]):
   ps=[];j=i+1
   while j<len(ls) and len(ps)<2:
    m=re.match(r"^(\d{1,3}(?:\.\d+)?)%$",ls[j])
    if m: ps.append(float(m.group(1)))
    elif not re.match(r"^[+-]?\d+(\.\d+)?$",ls[j]): break
    j+=1
   if len(ps)==2: ent.append((ls[i],ps[0],ps[1]));i=j;continue
  i+=1
 tms=[e for e in ent if not e[0].lower().startswith(("over","under"))]
 if len(tms)<2: return []
 a=normalize_team_name(tms[0][0],sp) if "normalize_team_name" in globals() else tms[0][0]
 h=normalize_team_name(tms[1][0],sp) if "normalize_team_name" in globals() else tms[1][0]
 return [{"event_id":f"{sp}::{dt}::1::{a}@{h}","sport":sp,"game_date":dt,"source":src,"away_team":a,"home_team":h,f"{pfx}_spread_away_money":tms[0][1],f"{pfx}_spread_away_tickets":tms[0][2],f"{pfx}_spread_home_money":tms[1][1],f"{pfx}_spread_home_tickets":tms[1][2]}]


def sync_splits_to_github_backup() -> bool:
    import os, json, base64, urllib.request
    token = ""
    try:
        if os.path.exists(".streamlit/secrets.toml") or os.path.exists(os.path.expanduser("~/.streamlit/secrets.toml")):
            import streamlit as st
            token = st.secrets.get("GITHUB_TOKEN", "")
    except Exception:
        pass
    if not token:
        token = os.environ.get("GITHUB_TOKEN", "")
    if not token:
        return False

    conn = get_connection()
    rows = [dict(r) for r in conn.execute("SELECT * FROM gap_performance").fetchall()]
    conn.close()
    content_b64 = base64.b64encode(json.dumps(rows, indent=2, default=str).encode("utf-8")).decode("utf-8")

    api_url = "https://" + "https://github.com"
    headers = {
        "Authorization": f"token {token}",
        "Accept": "application/vnd.github+json",
        "User-Agent": "OddsOnFavorite-App",
    }
    sha = None
    try:
        req = urllib.request.Request(api_url, headers=headers)
        with urllib.request.urlopen(req, timeout=10) as resp:
            sha = json.loads(resp.read().decode("utf-8")).get("sha")
    except Exception:
        pass

    payload = {"message": "Auto-backup gap_performance splits [skip ci]", "content": content_b64}
    if sha:
        payload["sha"] = sha
    put_req = urllib.request.Request(api_url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="PUT")
    try:
        with urllib.request.urlopen(put_req, timeout=15):
            return True
    except Exception:
        return False


def restore_splits_from_github_backup() -> int:
    import os, json
    if not os.path.exists("splits_backup.json"):
        return 0
    try:
        with open("splits_backup.json", "r") as f:
            rows = json.load(f)
    except Exception:
        return 0
    if not rows:
        return 0
    conn = get_connection()
    cols = [r[1] for r in conn.execute("PRAGMA table_info(gap_performance)").fetchall()]
    restored = 0
    for row in rows:
        valid = {k: v for k, v in row.items() if k in cols}
        if not valid:
            continue
        keys = ", ".join(valid.keys())
        qs = ", ".join(["?"] * len(valid))
        conn.execute(f"INSERT OR REPLACE INTO gap_performance ({keys}) VALUES ({qs})", list(valid.values()))
        restored += 1
    conn.commit()
    conn.close()
    print(f"✅ Restored {restored} split rows from splits_backup.json")
    return restored
