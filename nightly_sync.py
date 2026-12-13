import os
import json
import shutil
from datetime import datetime
import pytz

CT = pytz.timezone("America/Chicago")
DATA_DIR = "data"
BACKUP_DIR = os.path.join(DATA_DIR, "backups")
os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(BACKUP_DIR, exist_ok=True)

SLATE_FILE = os.path.join(DATA_DIR, "live_slate.json")
PROPS_FILE = os.path.join(DATA_DIR, "live_props.json")
LOG_FILE = os.path.join(DATA_DIR, "model_tracker.csv")
HISTORY_FILE = os.path.join(DATA_DIR, "final_results_history.csv")
GAP_STATS_FILE = os.path.join(DATA_DIR, "individual_gap_results.csv")
SP_FILE = os.path.join(DATA_DIR, "vsin_dk_cleatz_manual.json")

ALL_TRACKED_FILES = [SLATE_FILE, PROPS_FILE, LOG_FILE, HISTORY_FILE, GAP_STATS_FILE, SP_FILE]

def is_valid_data_file(fpath):
    if not os.path.exists(fpath) or os.path.getsize(fpath) <= 10:
        return False
    try:
        if fpath.endswith(".json"):
            with open(fpath, "r") as f:
                data = json.load(f)
            if not data:
                return False
            if fpath == SLATE_FILE and isinstance(data, dict) and len(data.get("games") or []) == 0:
                return False
            if fpath == PROPS_FILE and isinstance(data, dict) and len(data.get("props") or []) == 0:
                return False
            return True
        if fpath.endswith(".csv"):
            with open(fpath, "r") as f:
                lines = [ln for ln in f.readlines() if ln.strip()]
            return len(lines) > 1
    except Exception:
        return False
    return True

def backup_existing_files():
    """Creates safe backups of all valid JSON and CSV data files."""
    for fpath in ALL_TRACKED_FILES:
        if is_valid_data_file(fpath):
            try:
                dst = os.path.join(BACKUP_DIR, f"{os.path.basename(fpath)}.bak")
                shutil.copy2(fpath, dst)
            except Exception as e:
                print(f"[Backup Warning] Could not back up {fpath}: {e}")

def restore_if_corrupted(fpath):
    """Restores a file from its .bak copy if a write left it empty, header-only, or invalid."""
    bak = os.path.join(BACKUP_DIR, f"{os.path.basename(fpath)}.bak")
    if not os.path.exists(bak):
        return
    if not is_valid_data_file(fpath):
        try:
            shutil.copy2(bak, fpath)
            print(f"[Restore] Recovered {fpath} from backup.")
        except Exception as e:
            print(f"[Restore Error] {fpath}: {e}")

def step1_run_scanner():
    print("[1/4] Running scanner.py...")
    try:
        from scanner import run_scan
        payload = run_scan()
        games = (payload or {}).get("games") or []
        print(f"      Scanned {len(games)} games.")
        restore_if_corrupted(SLATE_FILE)
        restore_if_corrupted(LOG_FILE)
        if not games and os.path.exists(SLATE_FILE):
            with open(SLATE_FILE, "r") as f:
                games = (json.load(f) or {}).get("games") or []
        return games
    except Exception as e:
        print(f"[1/4 Error] scanner.py failed: {e}")
        restore_if_corrupted(SLATE_FILE)
        if os.path.exists(SLATE_FILE):
            try:
                with open(SLATE_FILE, "r") as f:
                    return (json.load(f) or {}).get("games") or []
            except Exception:
                pass
        return []

def step2_sync_splits(games_list):
    print("[2/4] Syncing splits_feed.py...")
    try:
        from splits_feed import pull_vsin_dk_cleatz, match_game_to_feed, load_manual, save_manual
        manual = load_manual()
        added = 0
        for idx, g in enumerate(games_list):
            if not isinstance(g, dict):
                continue
            lg = g.get("league", "")
            gid = str(g.get("id", idx))
            away = str(g.get("away") or "Away").strip()
            home = str(g.get("home") or "Home").strip()
            mkey = f"{away.lower()}|{home.lower()}"
            if gid in manual or mkey in manual:
                continue
            feed_map = pull_vsin_dk_cleatz(lg)
            matched, is_away = match_game_to_feed(away, home, feed_map)
            if matched:
                entry = {
                    "sp_m": matched["sp_m"] if is_away else (100 - matched["sp_m"]),
                    "sp_b": matched["sp_b"] if is_away else (100 - matched["sp_b"]),
                    "tot_m": matched["tot_m"],
                    "tot_b": matched["tot_b"],
                    "ml_m": matched["ml_m"] if is_away else (100 - matched["ml_m"]),
                    "ml_b": matched["ml_b"] if is_away else (100 - matched["ml_b"]),
                    "source": matched.get("source", "Live Feed"),
                    "locked_manual": False,
                }
                manual[gid] = entry
                manual[mkey] = entry
                added += 1
        if added > 0:
            save_manual(manual)
        restore_if_corrupted(SP_FILE)
        print(f"      Added live splits for {added} new game(s).")
    except Exception as e:
        print(f"[2/4 Error] splits_feed.py failed: {e}")
        restore_if_corrupted(SP_FILE)

def step3_scan_props(games_list):
    print("[3/4] Running props_engine.py...")
    try:
        from props_engine import scan_player_props
        res = scan_player_props(games_list)
        props_cnt = len((res or {}).get("props") or [])
        restore_if_corrupted(PROPS_FILE)
        print(f"      Tracked {props_cnt} player prop(s).")
    except Exception as e:
        print(f"[3/4 Error] props_engine.py failed: {e}")
        restore_if_corrupted(PROPS_FILE)

def step4_run_grader(games_list):
    print("[4/4] Running grader.py...")
    try:
        from grader import grade_all_games
        new_hist, new_gaps = grade_all_games(games_list)
        restore_if_corrupted(HISTORY_FILE)
        restore_if_corrupted(GAP_STATS_FILE)
        restore_if_corrupted(LOG_FILE)
        print(f"      Graded {new_hist} final game(s) and {new_gaps} individual gap market(s).")
    except Exception as e:
        print(f"[4/4 Error] grader.py failed: {e}")
        restore_if_corrupted(HISTORY_FILE)
        restore_if_corrupted(GAP_STATS_FILE)

def run_nightly():
    now_str = datetime.now(CT).strftime("%Y-%m-%d %I:%M %p CT")
    print(f"=== OddsOnFavorite Nightly Sync Started ({now_str}) ===")
    backup_existing_files()
    games = step1_run_scanner()
    step2_sync_splits(games)
    step3_scan_props(games)
    step4_run_grader(games)
    backup_existing_files()
    print(f"=== Nightly Sync Completed Safely ({datetime.now(CT).strftime('%I:%M %p CT')}) ===")

if __name__ == "__main__":
    run_nightly()
