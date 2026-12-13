import os
import json
import math
from datetime import datetime, timedelta
import pytz
import requests
import pandas as pd

CT = pytz.timezone("America/Chicago")
os.makedirs("data", exist_ok=True)

SLATE_FILE = "data/live_slate.json"
LOG_FILE = "data/model_tracker.csv"
HISTORY_FILE = "data/final_results_history.csv"
GAP_STATS_FILE = "data/individual_gap_results.csv"
SP_FILE = "data/vsin_dk_cleatz_manual.json"

SPORT_MAP = {
    "NFL": ("americanfootball_nfl", "football", "nfl"),
    "NBA": ("basketball_nba", "basketball", "nba"),
    "NHL": ("icehockey_nhl", "hockey", "nhl"),
    "MLB": ("baseball_mlb", "baseball", "mlb"),
    "NCAAF": ("americanfootball_ncaaf", "football", "college-football"),
    "NCAAB": ("basketball_ncaab", "basketball", "mens-college-basketball"),
    "UFC": ("mma_mixed_martial_arts", "mma", "ufc"),
    "TENNIS": ("tennis_atp_us_open", "tennis", "atp"),
    "GOLF": ("golf_pga_championship_winner", "golf", "pga"),
}

def safe_float(val, default=0.0):
    try:
        if val is None:
            return default
        cleaned = str(val).replace("%", "").strip()
        if cleaned == "" or cleaned.lower() == "nan":
            return default
        num = float(cleaned)
        return default if (math.isnan(num) or math.isinf(num)) else num
    except Exception:
        return default

def safe_int(val, default=0):
    try:
        if val is None:
            return default
        cleaned = str(val).replace("%", "").strip()
        if cleaned == "" or cleaned.lower() == "nan":
            return default
        num = float(cleaned)
        if math.isnan(num) or math.isinf(num):
            return default
        return int(round(num))
    except Exception:
        return default

def raw_implied_prob(odds):
    o = safe_float(odds, -110.0)
    if -100.0 < o < 100.0:
        o = -110.0
    return (-o) / (-o + 100.0) if o < 0 else 100.0 / (o + 100.0)

def remove_vig_probs(odds_away, odds_home):
    pa = raw_implied_prob(odds_away)
    ph = raw_implied_prob(odds_home)
    tot = pa + ph
    if tot <= 0:
        return 50.0, 50.0
    return round((pa / tot) * 100.0, 1), round((ph / tot) * 100.0, 1)

def grade_single_market(mkt_type, side_key, a_sc, h_sc, c_sp, c_tot):
    if side_key == "EVEN":
        return "SKIP"
    if mkt_type == "SPREAD":
        if c_sp == 0:
            return "SKIP"
        margin = (h_sc + c_sp) - a_sc
        if margin == 0:
            return "➖ PUSH"
        return "✅ WON" if ((side_key == "HOME" and margin > 0) or (side_key == "AWAY" and margin < 0)) else "❌ LOST"
    if mkt_type == "TOTAL":
        if c_tot <= 0:
            return "SKIP"
        tot_sc = a_sc + h_sc
        if tot_sc == c_tot:
            return "➖ PUSH"
        return "✅ WON" if ((side_key == "OVER" and tot_sc > c_tot) or (side_key == "UNDER" and tot_sc < c_tot)) else "❌ LOST"
    if a_sc == h_sc:
        return "➖ PUSH"
    return "✅ WON" if ((side_key == "HOME" and h_sc > a_sc) or (side_key == "AWAY" and a_sc > h_sc)) else "❌ LOST"

def fetch_espn_scoreboard(sp, lg, days_back=7):
    evs, seen, now = [], set(), datetime.now(CT)
    dot = chr(46)
    host = f"https://site{dot}api{dot}espn{dot}com"
    extra = "&groups=50" if lg in ("mens-college-basketball", "college-football") else ""
    for d in range(-days_back, 2):
        ds = (now + timedelta(days=d)).strftime("%Y%m%d")
        try:
            r = requests.get(f"{host}/apis/site/v2/sports/{sp}/{lg}/scoreboard?dates={ds}&limit=500{extra}", timeout=8)
            if r.status_code == 200:
                for e in r.json().get("events", []):
                    eid = str(e.get("id", ""))
                    if eid and eid not in seen:
                        seen.add(eid)
                        evs.append(e)
        except Exception:
            pass
    return evs

def build_espn_lookup():
    espn_lookup = {}
    for lg, (_, sp, elg) in SPORT_MAP.items():
        if lg in ("GOLF", "UFC", "TENNIS"):
            continue
        for e in fetch_espn_scoreboard(sp, elg, days_back=7):
            comp = (e.get("competitions") or [{}])[0]
            cs = comp.get("competitors") or []
            if len(cs) < 2:
                continue
            hc = next((c for c in cs if c.get("homeAway") == "home"), cs[0])
            ac = next((c for c in cs if c.get("homeAway") == "away"), cs[1])
            ht = (hc.get("team") or {}).get("displayName", "Home")
            at = (ac.get("team") or {}).get("displayName", "Away")
            st_type = (e.get("status") or {}).get("type") or {}
            info = {
                "state": str(st_type.get("state") or "pre").lower(),
                "detail": str(st_type.get("shortDetail") or st_type.get("description") or ""),
                "h_score": safe_float(hc.get("score"), 0.0),
                "a_score": safe_float(ac.get("score"), 0.0),
            }
            espn_lookup[str(e.get("id", ""))] = info
            espn_lookup[f"{at.lower()}|{ht.lower()}"] = info
    return espn_lookup

GRADER_PART1_DONE = True

def grade_all_games(games_list=None):
    now_ct = datetime.now(CT)
    today_str = now_ct.strftime("%Y-%m-%d")

    if games_list is None:
        if os.path.exists(SLATE_FILE):
            try:
                with open(SLATE_FILE, "r") as f:
                    payload = json.load(f)
                    games_list = (payload.get("games") or []) if isinstance(payload, dict) else []
            except Exception:
                games_list = []
        else:
            games_list = []

    store = {}
    if os.path.exists(SP_FILE):
        try:
            with open(SP_FILE, "r") as f:
                loaded = json.load(f)
                if isinstance(loaded, dict):
                    store = loaded
        except Exception:
            store = {}

    espn_lookup = build_espn_lookup()
    hist_df = pd.read_csv(HISTORY_FILE) if os.path.exists(HISTORY_FILE) else pd.DataFrame()
    done_ids = set(hist_df["game_id"].astype(str)) if (not hist_df.empty and "game_id" in hist_df.columns) else set()
    gap_df = pd.read_csv(GAP_STATS_FILE) if os.path.exists(GAP_STATS_FILE) else pd.DataFrame()
    done_uids = set(gap_df["uid"].astype(str)) if (not gap_df.empty and "uid" in gap_df.columns) else set()
    old_log_df = pd.read_csv(LOG_FILE) if os.path.exists(LOG_FILE) else pd.DataFrame()

    new_hist, new_gaps, tracker_rows = [], [], []

    for idx, g in enumerate(games_list):
        if not isinstance(g, dict):
            continue
        gid = str(g.get("id", idx))
        lg = str(g.get("league") or "").upper()
        away = str(g.get("away") or "Away").strip() or "Away"
        home = str(g.get("home") or "Home").strip() or "Home"
        mkey = f"{away.lower()}|{home.lower()}"

        live = espn_lookup.get(gid) or espn_lookup.get(mkey) or {}
        state = str(live.get("state") or g.get("state") or "pre").lower()
        detail_low = str(live.get("detail") or g.get("clock") or "").lower()
        a_sc = live["a_score"] if "a_score" in live else safe_float(g.get("a_score"), 0.0)
        h_sc = live["h_score"] if "h_score" in live else safe_float(g.get("h_score"), 0.0)

        sv = store.get(gid) or store.get(mkey) or {}
        if not isinstance(sv, dict):
            sv = {}

        sb, sm = safe_int(sv.get("sp_b"), 50), safe_int(sv.get("sp_m"), 50)
        tb, tm = safe_int(sv.get("tot_b"), 50), safe_int(sv.get("tot_m"), 50)
        mb, mm = safe_int(sv.get("ml_b"), 50), safe_int(sv.get("ml_m"), 50)
        c_sp = safe_float(sv.get("cur_sp"), safe_float(g.get("current_spread"), 0.0))
        c_tot = safe_float(sv.get("cur_tot"), safe_float(g.get("current_total"), 0.0))
        c_mla = safe_int(sv.get("cur_mla"), safe_int(g.get("ml_away"), -110))
        c_mlh = safe_int(sv.get("cur_mlh"), safe_int(g.get("ml_home"), -110))

        sp_diff, tot_diff, ml_diff = sm - sb, tm - tb, mm - mb
        nv_a, nv_h = remove_vig_probs(c_mla, c_mlh)
        sp_side = away if sp_diff > 0 else (home if sp_diff < 0 else "Even")
        tot_side = "Over" if tot_diff > 0 else ("Under" if tot_diff < 0 else "Even")
        ml_side = away if ml_diff > 0 else (home if ml_diff < 0 else "Even")

        cands = [
            (abs(sp_diff), "SPREAD", "AWAY" if sp_diff > 0 else "HOME", f"{away} {-c_sp:+.1f}" if sp_diff > 0 else f"{home} {c_sp:+.1f}"),
            (abs(tot_diff), "TOTAL", "OVER" if tot_diff > 0 else "UNDER", f"Over {c_tot}" if tot_diff > 0 else f"Under {c_tot}"),
            (abs(ml_diff), "ML", "AWAY" if ml_diff > 0 else "HOME", f"{away} ML ({c_mla:+d})" if ml_diff > 0 else f"{home} ML ({c_mlh:+d})"),
        ]
        max_gap, mkt_t, s_k, best_pick = max(cands, key=lambda x: x[0])
        if max_gap == 0:
            mkt_t, s_k = "ML", ("HOME" if nv_h >= nv_a else "AWAY")
            best_pick = f"{home} ML ({c_mlh:+d})" if nv_h >= nv_a else f"{away} ML ({c_mla:+d})"

        verd = "STRONG PLAY" if max_gap >= 15 else ("LEAN" if max_gap >= 8 else "PASS")
        hp = round(min(91.0, max(nv_a, nv_h) + max_gap * 0.60), 1)

        is_aborted = any(w in state or w in detail_low for w in ("postpon", "cancel", "suspend", "delay"))
        is_valid_final = (state == "post") and (not is_aborted) and not (lg in ("NFL", "NBA", "NCAAF", "NCAAB") and a_sc == 0 and h_sc == 0)
        grade = grade_single_market(mkt_t, s_k, a_sc, h_sc, c_sp, c_tot) if is_valid_final else ("POSTPONED" if is_aborted else "PENDING")

        tracker_rows.append({
            "date": today_str, "league": lg, "matchup": f"{away} @ {home}",
            "score": f"{int(a_sc)}-{int(h_sc)}" if state in ("in", "post") else "Pre",
            "line_score": g.get("linescore", ""), "no_vig_prob": f"{nv_a}% / {nv_h}%",
            "pick": best_pick, "result": grade, "verdict": verd, "hit_prob": hp,
        })

        if not is_valid_final:
            continue

        if gid not in done_ids:
            done_ids.add(gid)
            new_hist.append({
                "game_id": gid, "date": today_str, "league": lg, "matchup": f"{away} @ {home}",
                "final_score": f"{int(a_sc)}-{int(h_sc)}", "line_score": g.get("linescore", ""),
                "pick": best_pick, "verdict": verd, "result": grade,
                "spread_gap": f"{abs(sp_diff)}% ({sp_side})", "total_gap": f"{abs(tot_diff)}% ({tot_side})",
                "ml_gap": f"{abs(ml_diff)}% ({ml_side})", "hit_prob": hp,
            })

        for m_name, g_num, sk, pl in [
            ("SPREAD", abs(sp_diff), "AWAY" if sp_diff > 0 else ("HOME" if sp_diff < 0 else "EVEN"), f"{sp_side} {-c_sp:+.1f}" if sp_diff > 0 else f"{sp_side} {c_sp:+.1f}"),
            ("TOTAL", abs(tot_diff), "OVER" if tot_diff > 0 else ("UNDER" if tot_diff < 0 else "EVEN"), f"{tot_side} {c_tot}"),
            ("ML", abs(ml_diff), "AWAY" if ml_diff > 0 else ("HOME" if ml_diff < 0 else "EVEN"), f"{ml_side} ML"),
        ]:
            uid = f"{today_str}_{mkey}_{m_name}"
            if sk == "EVEN" or uid in done_uids:
                continue
            m_res = grade_single_market(m_name, sk, a_sc, h_sc, c_sp, c_tot)
            if m_res != "SKIP":
                done_uids.add(uid)
                new_gaps.append({
                    "uid": uid, "date": today_str, "league": lg, "matchup": f"{away} @ {home}",
                    "market": m_name, "gap_number": int(g_num), "pick": pl, "result": m_res,
                })

    if tracker_rows:
        new_log_df = pd.DataFrame(tracker_rows)
        if not old_log_df.empty and {"date", "matchup"}.issubset(old_log_df.columns):
            pd.concat([old_log_df, new_log_df], ignore_index=True).drop_duplicates(subset=["date", "matchup"], keep="last").to_csv(LOG_FILE, index=False)
        else:
            new_log_df.drop_duplicates(subset=["date", "matchup"], keep="last").to_csv(LOG_FILE, index=False)

    if new_hist:
        pd.concat([hist_df, pd.DataFrame(new_hist)], ignore_index=True).drop_duplicates(subset=["game_id"]).to_csv(HISTORY_FILE, index=False)
    if new_gaps:
        pd.concat([gap_df, pd.DataFrame(new_gaps)], ignore_index=True).drop_duplicates(subset=["uid"]).to_csv(GAP_STATS_FILE, index=False)

    return len(new_hist), len(new_gaps)

if __name__ == "__main__":
    grade_all_games()

