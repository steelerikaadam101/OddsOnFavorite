import os
import json
import time
import re
import base64
from datetime import datetime, timedelta
import pytz
import requests
import pandas as pd
import streamlit as st

st.set_page_config(page_title="OddsOnFavorite", page_icon="⚡", layout="wide")
CT = pytz.timezone("America/Chicago")
os.makedirs("data", exist_ok=True)

SLATE_FILE = "data/live_slate.json"
LOG_FILE = "data/model_tracker.csv"
HISTORY_FILE = "data/final_results_history.csv"
GAP_STATS_FILE = "data/individual_gap_results.csv"
PRED_COMPARE_FILE = "data/predicted_vs_actual_scores.csv"
SP_FILE = "data/vsin_dk_cleatz_manual.json"
PROPS_FILE = "data/live_props.json"
PROP_SP_FILE = "data/prop_splits.json"
PROP_HIST_FILE = "data/prop_results_history.csv"
PROP_GAP_STATS_FILE = "data/prop_individual_gap_results.csv"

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
        if val is None or str(val).strip() == "":
            return default
        return float(str(val).replace("%", "").strip())
    except Exception:
        return default

def safe_int(val, default=0):
    try:
        if val is None or str(val).strip() == "":
            return default
        return int(round(float(str(val).replace("%", "").strip())))
    except Exception:
        return default

def raw_implied_prob(odds):
    o = safe_float(odds, -110.0)
    if -100.0 < o < 100.0:
        o = -110.0
    return (-o) / (-o + 100.0) if o < 0 else 100.0 / (o + 100.0)

def american_to_prob(odds):
    return round(raw_implied_prob(odds) * 100.0, 1)

def remove_vig_probs(odds_away, odds_home):
    pa = raw_implied_prob(odds_away)
    pb = raw_implied_prob(odds_home)
    tot = pa + pb
    if tot <= 0:
        return 50.0, 50.0
    return round((pa / tot) * 100.0, 1), round((pb / tot) * 100.0, 1)

def format_linescores(lg, a_ls, h_ls):
    if not a_ls and not h_ls:
        return ""
    n = max(len(a_ls), len(h_ls))
    if lg == "MLB":
        a_str = "-".join(str(safe_int(x.get("value", 0))) for x in a_ls)
        h_str = "-".join(str(safe_int(x.get("value", 0))) for x in h_ls)
        return f"Innings: Away [{a_str}] vs Home [{h_str}]"
    prefix = "P" if lg == "NHL" else ("H" if lg == "NCAAB" else "Q")
    parts = []
    for i in range(n):
        av = safe_int(a_ls[i].get("value", 0)) if i < len(a_ls) else 0
        hv = safe_int(h_ls[i].get("value", 0)) if i < len(h_ls) else 0
        lbl = f"OT{i - 3}" if (lg in ("NFL", "NBA", "NCAAF") and i >= 4) else (f"OT{i - 2}" if (lg == "NHL" and i >= 3) else f"{prefix}{i + 1}")
        parts.append(f"{lbl}: {av}-{hv}")
    return " | ".join(parts)

def fetch_espn(sp, lg, days_back=7):
    evs, seen, now = [], set(), datetime.now(CT)
    dot = chr(46)
    host = f"https://site{dot}api{dot}espn{dot}com"
    extra = "&groups=50" if lg in ("mens-college-basketball", "college-football") else ""
    for d in range(-days_back, 3):
        ds = (now + timedelta(days=d)).strftime("%Y%m%d")
        try:
            r = requests.get(f"{host}/apis/site/v2/sports/{sp}/{lg}/scoreboard?dates={ds}&limit=500{extra}", timeout=7)
            if r.status_code == 200:
                for e in r.json().get("events", []):
                    if e.get("id") and e["id"] not in seen:
                        seen.add(e["id"])
                        evs.append(e)
        except Exception:
            pass
    return evs

def parse_espn_live_map(lg, eevs):
    live_map = {}
    for e in eevs:
        comp = (e.get("competitions") or [{}])[0]
        cs = comp.get("competitors") or []
        st_obj = (e.get("status") or {}).get("type") or {}
        state = st_obj.get("state", "pre")
        detail = st_obj.get("shortDetail") or st_obj.get("description") or ""
        if len(cs) >= 2:
            hc = next((c for c in cs if c.get("homeAway") == "home"), cs[0])
            ac = next((c for c in cs if c.get("homeAway") == "away"), cs[1])
            ht = (hc.get("team") or hc.get("athlete") or {}).get("displayName", "Home")
            at = (ac.get("team") or ac.get("athlete") or {}).get("displayName", "Away")
            h_rec = ((hc.get("records") or [{}])[0]).get("summary", "")
            a_rec = ((ac.get("records") or [{}])[0]).get("summary", "")
            h_sc = str(hc.get("score") or "0")
            a_sc = str(ac.get("score") or "0")
            ls_txt = format_linescores(lg, ac.get("linescores") or [], hc.get("linescores") or [])
            info = {"state": state, "detail": detail, "h_score": h_sc, "a_score": a_sc, "h_rec": h_rec, "a_rec": a_rec, "linescore": ls_txt}
            live_map[str(e.get("id", ""))] = info
            live_map[f"{at.lower()}|{ht.lower()}"] = info
    return live_map

APP_PART1_DONE = True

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

def evaluate_game_pick(g, sv):
    sb, sm = safe_int(sv.get("sp_b"), 50), safe_int(sv.get("sp_m"), 50)
    tb, tm = safe_int(sv.get("tot_b"), 50), safe_int(sv.get("tot_m"), 50)
    mb, mm = safe_int(sv.get("ml_b"), 50), safe_int(sv.get("ml_m"), 50)
    c_sp = safe_float(sv["cur_sp"]) if "cur_sp" in sv else safe_float(g.get("current_spread"), 0.0)
    c_tot = safe_float(sv["cur_tot"]) if "cur_tot" in sv else safe_float(g.get("current_total"), 0.0)
    c_mlh = safe_int(sv["cur_mlh"]) if "cur_mlh" in sv else safe_int(g.get("ml_home"), -110)
    c_mla = safe_int(sv["cur_mla"]) if "cur_mla" in sv else safe_int(g.get("ml_away"), -110)
    o_sp = safe_float(g.get("open_spread"), 0.0) or c_sp
    o_tot = safe_float(g.get("open_total"), 0.0) or c_tot

    sp_diff, tot_diff, ml_diff = sm - sb, tm - tb, mm - mb
    candidates = []
    if c_sp != 0 or sp_diff != 0:
        candidates.append((abs(sp_diff), "SPREAD", "AWAY" if sp_diff > 0 else "HOME", f"{g['away']} {-c_sp:+.1f}" if sp_diff > 0 else f"{g['home']} {c_sp:+.1f}"))
    if c_tot > 0 or tot_diff != 0:
        candidates.append((abs(tot_diff), "TOTAL", "OVER" if tot_diff > 0 else "UNDER", f"Over {c_tot}" if tot_diff > 0 else f"Under {c_tot}"))
    candidates.append((abs(ml_diff), "ML", "AWAY" if ml_diff > 0 else "HOME", f"{g['away']} ML ({c_mla:+d})" if ml_diff > 0 else f"{g['home']} ML ({c_mlh:+d})"))

    max_gap, mkt_type, side_key, best_pick = max(candidates, key=lambda x: x[0])
    sp_move, tot_move = c_sp - o_sp, c_tot - o_tot
    nv_away, nv_home = remove_vig_probs(c_mla, c_mlh)

    if max_gap == 0:
        if c_sp != 0 and abs(sp_move) >= abs(tot_move) and sp_move != 0:
            mkt_type = "SPREAD"
            side_key = "HOME" if sp_move < 0 else "AWAY"
            best_pick = f"{g['home']} {c_sp:+.1f}" if side_key == "HOME" else f"{g['away']} {-c_sp:+.1f}"
        elif c_tot > 0 and tot_move != 0:
            mkt_type = "TOTAL"
            side_key = "OVER" if tot_move > 0 else "UNDER"
            best_pick = f"Over {c_tot}" if side_key == "OVER" else f"Under {c_tot}"
        else:
            mkt_type = "ML"
            side_key = "HOME" if nv_home >= nv_away else "AWAY"
            best_pick = f"{g['home']} ML ({c_mlh:+d})" if side_key == "HOME" else f"{g['away']} ML ({c_mla:+d})"

    base_prob = nv_home if side_key == "HOME" else (nv_away if side_key == "AWAY" else 52.0)
    move_pts = abs(sp_move) if mkt_type == "SPREAD" else (abs(tot_move) if mkt_type == "TOTAL" else 0.0)
    hit_prob = round(min(92.0, max(50.0, base_prob + (max_gap * 0.60) + (move_pts * 2.5))), 1)
    verdict = "STRONG PLAY" if (max_gap >= 15 or move_pts >= 2.0) else ("LEAN" if (max_gap >= 8 or move_pts >= 1.0 or base_prob >= 64.0) else "PASS")
    return {
        "sb": sb, "sm": sm, "tb": tb, "tm": tm, "mb": mb, "mm": mm,
        "c_sp": c_sp, "c_tot": c_tot, "c_mlh": c_mlh, "c_mla": c_mla,
        "o_sp": o_sp, "o_tot": o_tot, "nv_away": nv_away, "nv_home": nv_home,
        "sp_diff": sp_diff, "tot_diff": tot_diff, "ml_diff": ml_diff,
        "max_gap": max_gap, "mkt_type": mkt_type, "side_key": side_key,
        "best_pick": best_pick, "verdict": verdict, "hit_prob": hit_prob,
    }

def run_scan():
    key = st.secrets.get("ODDS_API_KEY", "").strip() if hasattr(st, "secrets") else os.environ.get("ODDS_API_KEY", "").strip()
    now = datetime.now(CT)
    prev = {}
    if os.path.exists(SLATE_FILE):
        try:
            with open(SLATE_FILE, "r") as f:
                for g in (json.load(f).get("games") or []):
                    if isinstance(g, dict) and g.get("id"):
                        prev[str(g["id"])] = g
        except Exception:
            pass
    dot = chr(46)
    games, seen_pairs, host = [], set(), f"https://api{dot}the-odds-api{dot}com"
    for lg, (okey, esp, elg) in SPORT_MAP.items():
        eevs = fetch_espn(esp, elg, days_back=7)
        lmap = parse_espn_live_map(lg, eevs)
        revs = []
        if key:
            try:
                r = requests.get(f"{host}/v4/sports/{okey}/odds", params={"apiKey": key, "regions": "us", "markets": "h2h" if lg == "GOLF" else "h2h,spreads,totals", "oddsFormat": "american"}, timeout=8)
                if r.status_code == 200:
                    revs = r.json()
            except Exception:
                pass
        for ev in revs:
            gid = str(ev.get("id", f"{lg}_{ev.get('home_team', '')}"))
            home, away = ev.get("home_team") or "Home", ev.get("away_team") or "Away"
            pair = f"{away.lower()}|{home.lower()}"
            seen_pairs.add(pair)
            sp, tot, mlh, mla = 0.0, 0.0, -110, -110
            for m in ((ev.get("bookmakers") or [{}])[0].get("markets") or []):
                if m.get("key") == "h2h":
                    for o in m.get("outcomes") or []:
                        if o.get("name") == home or lg == "GOLF": mlh = safe_int(o.get("price"), -110)
                        elif o.get("name") == away: mla = safe_int(o.get("price"), -110)
                elif m.get("key") == "spreads":
                    for o in m.get("outcomes") or []:
                        if o.get("name") == home: sp = safe_float(o.get("point"), 0.0)
                elif m.get("key") == "totals":
                    for o in m.get("outcomes") or []:
                        if o.get("name") == "Over": tot = safe_float(o.get("point"), 0.0)
            old = prev.get(gid, {})
            osp, otot = safe_float(old.get("open_spread"), sp), safe_float(old.get("open_total"), tot)
            st_str = "Upcoming"
            try:
                st_str = datetime.fromisoformat(ev["commence_time"].replace("Z", "+00:00")).astimezone(CT).strftime("%a %I:%M %p CT")
            except Exception:
                pass
            linfo = lmap.get(gid) or lmap.get(pair) or {}
            games.append({
                "id": gid, "league": lg, "home": home, "away": away, "start_ct": st_str,
                "open_spread": osp, "current_spread": sp, "open_total": otot, "current_total": tot,
                "ml_home": mlh, "ml_away": mla, "state": linfo.get("state", "pre"), "clock": linfo.get("detail", ""),
                "h_score": linfo.get("h_score", "0"), "a_score": linfo.get("a_score", "0"),
                "h_rec": linfo.get("h_rec", ""), "a_rec": linfo.get("a_rec", ""), "linescore": linfo.get("linescore", ""),
            })
        for e in eevs:
            comp = (e.get("competitions") or [{}])[0]
            cs = comp.get("competitors") or []
            if len(cs) >= 2:
                hc = next((c for c in cs if c.get("homeAway") == "home"), cs[0])
                ac = next((c for c in cs if c.get("homeAway") == "away"), cs[1])
                ht, at = (hc.get("team") or hc.get("athlete") or {}).get("displayName", "Home"), (ac.get("team") or ac.get("athlete") or {}).get("displayName", "Away")
                pair = f"{at.lower()}|{ht.lower()}"
                if pair in seen_pairs:
                    continue
                seen_pairs.add(pair)
                gid = str(e.get("id", f"{lg}_{ht}"))
                odds_obj = (comp.get("odds") or [{}])[0]
                sp, tot = safe_float(odds_obj.get("spread"), 0.0), safe_float(odds_obj.get("overUnder"), 0.0)
                mlh = safe_int((odds_obj.get("homeTeamOdds") or {}).get("moneyLine"), -110)
                mla = safe_int((odds_obj.get("awayTeamOdds") or {}).get("moneyLine"), -110)
                old = prev.get(gid, {})
                osp, otot = safe_float(old.get("open_spread"), sp), safe_float(old.get("open_total"), tot)
                st_str = "Upcoming"
                try:
                    st_str = datetime.fromisoformat(e.get("date", "").replace("Z", "+00:00")).astimezone(CT).strftime("%a %I:%M %p CT")
                except Exception:
                    pass
                linfo = lmap.get(gid) or lmap.get(pair) or {}
                games.append({
                    "id": gid, "league": lg, "home": ht, "away": at, "start_ct": st_str,
                    "open_spread": osp, "current_spread": sp, "open_total": otot, "current_total": tot,
                    "ml_home": mlh, "ml_away": mla, "state": linfo.get("state", "pre"), "clock": linfo.get("detail", ""),
                    "h_score": linfo.get("h_score", "0"), "a_score": linfo.get("a_score", "0"),
                    "h_rec": linfo.get("h_rec", ""), "a_rec": linfo.get("a_rec", ""), "linescore": linfo.get("linescore", ""),
                })
    if not games and prev:
        games = list(prev.values())
    payload = {"updated_ct": now.strftime("%b %d • %I:%M %p CT"), "scanned_ts": time.time(), "games": games}
    with open(SLATE_FILE, "w") as f:
        json.dump(payload, f, indent=2)
    return payload

APP_PART2_DONE = True

def sync_all_records(games_list, store):
    now = datetime.now(CT)
    today_str = now.strftime("%Y-%m-%d")
    hist_df = pd.read_csv(HISTORY_FILE) if os.path.exists(HISTORY_FILE) else pd.DataFrame()
    done_ids = set(hist_df["game_id"].astype(str)) if (not hist_df.empty and "game_id" in hist_df.columns) else set()
    gap_df = pd.read_csv(GAP_STATS_FILE) if os.path.exists(GAP_STATS_FILE) else pd.DataFrame()
    done_uids = set(gap_df["uid"].astype(str)) if (not gap_df.empty and "uid" in gap_df.columns) else set()

    new_hist, new_gaps, tracker_rows = [], [], []
    for idx, g in enumerate(games_list):
        gid = str(g.get("id", idx))
        mkey = f"{g.get('away','').lower()}|{g.get('home','').lower()}"
        sv = store.get(gid) or store.get(mkey) or {}
        ev = evaluate_game_pick(g, sv)
        state = g.get("state", "pre")
        a_sc, h_sc = safe_float(g.get("a_score"), 0.0), safe_float(g.get("h_score"), 0.0)
        is_final = (state == "post") and not (g.get("league") in ("NFL", "NBA", "NCAAF", "NCAAB") and a_sc == 0 and h_sc == 0)
        grade = grade_single_market(ev["mkt_type"], ev["side_key"], a_sc, h_sc, ev["c_sp"], ev["c_tot"]) if is_final else "PENDING"

        tracker_rows.append({
            "date": today_str, "league": g.get("league", ""), "matchup": f"{g.get('away','')} @ {g.get('home','')}",
            "score": f"{int(a_sc)}-{int(h_sc)}" if state in ("in", "post") else "Pre",
            "line_score": g.get("linescore", ""), "no_vig_prob": f"{ev['nv_away']}% / {ev['nv_home']}%",
            "pick": ev["best_pick"], "result": grade, "verdict": ev["verdict"], "hit_prob": ev["hit_prob"],
        })
        if not is_final:
            continue
        if gid not in done_ids:
            done_ids.add(gid)
            new_hist.append({
                "game_id": gid, "date": today_str, "league": g.get("league", ""),
                "matchup": f"{g.get('away','')} @ {g.get('home','')}", "final_score": f"{int(a_sc)}-{int(h_sc)}",
                "line_score": g.get("linescore", ""), "pick": ev["best_pick"], "verdict": ev["verdict"],
                "result": grade, "hit_prob": ev["hit_prob"],
            })
        for m_name, diff_v, pl_txt in [
            ("SPREAD", ev["sp_diff"], f"{g.get('away','')} {-ev['c_sp']:+.1f}" if ev["sp_diff"] > 0 else f"{g.get('home','')} {ev['c_sp']:+.1f}"),
            ("TOTAL", ev["tot_diff"], f"Over {ev['c_tot']}" if ev["tot_diff"] > 0 else f"Under {ev['c_tot']}"),
            ("ML", ev["ml_diff"], f"{g.get('away','')} ML" if ev["ml_diff"] > 0 else f"{g.get('home','')} ML"),
        ]:
            sk = ("OVER" if diff_v > 0 else ("UNDER" if diff_v < 0 else "EVEN")) if m_name == "TOTAL" else ("AWAY" if diff_v > 0 else ("HOME" if diff_v < 0 else "EVEN"))
            uid = f"{today_str}_{mkey}_{m_name}"
            if sk == "EVEN" or uid in done_uids:
                continue
            m_res = grade_single_market(m_name, sk, a_sc, h_sc, ev["c_sp"], ev["c_tot"])
            if m_res != "SKIP":
                done_uids.add(uid)
                new_gaps.append({
                    "uid": uid, "date": today_str, "league": g.get("league", ""),
                    "matchup": f"{g.get('away','')} @ {g.get('home','')}", "market": m_name,
                    "gap_number": int(abs(diff_v)), "pick": pl_txt, "result": m_res,
                })
    if tracker_rows:
        pd.DataFrame(tracker_rows).drop_duplicates(subset=["date", "matchup"], keep="last").to_csv(LOG_FILE, index=False)
    if new_hist:
        pd.concat([hist_df, pd.DataFrame(new_hist)], ignore_index=True).drop_duplicates(subset=["game_id"]).to_csv(HISTORY_FILE, index=False)
    if new_gaps:
        pd.concat([gap_df, pd.DataFrame(new_gaps)], ignore_index=True).drop_duplicates(subset=["uid"]).to_csv(GAP_STATS_FILE, index=False)

st.markdown("<style>.stApp{background:#0B0F19;color:#F1F5F9;}.g-card{background:#131A2A;border:1px solid #1E293B;border-radius:12px;padding:12px;margin-bottom:10px;}</style>", unsafe_allow_html=True)
st.title("⚡ OddsOnFavorite — Live Sharp Edge & Splits Tracker")

if not os.path.exists(SLATE_FILE):
    with st.spinner("Scanning live games..."):
        run_scan()

slate = json.load(open(SLATE_FILE, "r")) if os.path.exists(SLATE_FILE) else {"updated_ct": "Not scanned", "games": []}
all_g = slate.get("games", [])
sp_data = json.load(open(SP_FILE, "r")) if os.path.exists(SP_FILE) else {}

c_top1, c_top2, c_top3 = st.columns([2, 1, 1])
with c_top1:
    st.caption(f"Last Updated: **{slate.get('updated_ct', '')}** • {len(all_g)} Games Active")
with c_top2:
    if st.button("⚡ Scan Now", use_container_width=True, type="primary"):
        with st.spinner("Updating live odds & scores..."):
            run_scan()
        st.rerun()
with c_top3:
    lg_filter = st.selectbox("League", ["ALL", "NFL", "NBA", "NHL", "MLB", "NCAAF", "NCAAB", "UFC", "TENNIS", "GOLF"], label_visibility="collapsed")

sync_all_records(all_g, sp_data)

with st.expander("🏆 Individual Gap Win/Loss Record (1%, 2%, 3%+)", expanded=False):
    if os.path.exists(GAP_STATS_FILE):
        gdf = pd.read_csv(GAP_STATS_FILE)
        if not gdf.empty and "gap_number" in gdf.columns:
            rows_summary = []
            for g_num in sorted(gdf["gap_number"].unique()):
                sub = gdf[gdf["gap_number"] == g_num]
                w = int((sub["result"] == "✅ WON").sum())
                l = int((sub["result"] == "❌ LOST").sum())
                p = int((sub["result"] == "➖ PUSH").sum())
                tot = w + l
                rows_summary.append({"Gap %": f"{int(g_num)}%", "Won": w, "Lost": l, "Push": p, "Win %": f"{round(w / tot * 100, 1) if tot else 0.0}%"})
            st.dataframe(pd.DataFrame(rows_summary), use_container_width=True, hide_index=True)
        else:
            st.info("No graded gap results yet—games grade automatically once ESPN marks them FINAL.")
    else:
        st.info("No graded gap results yet—games grade automatically once ESPN marks them FINAL.")

APP_PART3_DONE = True

MASTER_TEAM_MAP = {
    "NBA": {
        "atl": "atlanta hawks", "atlanta": "atlanta hawks", "hawks": "atlanta hawks",
        "bos": "boston celtics", "boston": "boston celtics", "celtics": "boston celtics",
        "bkn": "brooklyn nets", "brk": "brooklyn nets", "brooklyn": "brooklyn nets", "nets": "brooklyn nets",
        "cha": "charlotte hornets", "cho": "charlotte hornets", "charlotte": "charlotte hornets", "hornets": "charlotte hornets",
        "chi": "chicago bulls", "chicago": "chicago bulls", "bulls": "chicago bulls",
        "cle": "cleveland cavaliers", "cleveland": "cleveland cavaliers", "cavs": "cleveland cavaliers", "cavaliers": "cleveland cavaliers",
        "dal": "dallas mavericks", "dallas": "dallas mavericks", "mavs": "dallas mavericks", "mavericks": "dallas mavericks",
        "den": "denver nuggets", "denver": "denver nuggets", "nuggets": "denver nuggets",
        "det": "detroit pistons", "detroit": "detroit pistons", "pistons": "detroit pistons",
        "gsw": "golden state warriors", "gs": "golden state warriors", "gs warriors": "golden state warriors", "golden state": "golden state warriors", "warriors": "golden state warriors",
        "hou": "houston rockets", "houston": "houston rockets", "rockets": "houston rockets",
        "ind": "indiana pacers", "indiana": "indiana pacers", "pacers": "indiana pacers",
        "lac": "los angeles clippers", "la clippers": "los angeles clippers", "clippers": "los angeles clippers",
        "lal": "los angeles lakers", "la lakers": "los angeles lakers", "lakers": "los angeles lakers",
        "mem": "memphis grizzlies", "memphis": "memphis grizzlies", "grizzlies": "memphis grizzlies",
        "mia": "miami heat", "miami": "miami heat", "heat": "miami heat",
        "mil": "milwaukee bucks", "milwaukee": "milwaukee bucks", "bucks": "milwaukee bucks",
        "min": "minnesota timberwolves", "minnesota": "minnesota timberwolves", "wolves": "minnesota timberwolves", "timberwolves": "minnesota timberwolves",
        "nop": "new orleans pelicans", "no": "new orleans pelicans", "no pelicans": "new orleans pelicans", "new orleans": "new orleans pelicans", "pelicans": "new orleans pelicans",
        "nyk": "new york knicks", "ny knicks": "new york knicks", "knicks": "new york knicks",
        "okc": "oklahoma city thunder", "oklahoma city": "oklahoma city thunder", "thunder": "oklahoma city thunder",
        "orl": "orlando magic", "orlando": "orlando magic", "magic": "orlando magic",
        "phi": "philadelphia 76ers", "philadelphia": "philadelphia 76ers", "sixers": "philadelphia 76ers", "76ers": "philadelphia 76ers",
        "phx": "phoenix suns", "pho": "phoenix suns", "phoenix": "phoenix suns", "suns": "phoenix suns",
        "por": "portland trail blazers", "portland": "portland trail blazers", "blazers": "portland trail blazers", "trail blazers": "portland trail blazers",
        "sac": "sacramento kings", "sacramento": "sacramento kings", "kings": "sacramento kings",
        "sas": "san antonio spurs", "sa": "san antonio spurs", "sa spurs": "san antonio spurs", "san antonio": "san antonio spurs", "spurs": "san antonio spurs",
        "tor": "toronto raptors", "toronto": "toronto raptors", "raptors": "toronto raptors",
        "uta": "utah jazz", "utah": "utah jazz", "jazz": "utah jazz",
        "was": "washington wizards", "wsh": "washington wizards", "washington": "washington wizards", "wizards": "washington wizards",
    },
    "NFL": {
        "ari": "arizona cardinals", "atl": "atlanta falcons", "bal": "baltimore ravens", "buf": "buffalo bills",
        "car": "carolina panthers", "chi": "chicago bears", "cin": "cincinnati bengals", "cle": "cleveland browns",
        "dal": "dallas cowboys", "den": "denver broncos", "det": "detroit lions", "gb": "green bay packers",
        "hou": "houston texans", "ind": "indianapolis colts", "jac": "jacksonville jaguars", "jax": "jacksonville jaguars",
        "kc": "kansas city chiefs", "lv": "las vegas raiders", "lac": "los angeles chargers", "la chargers": "los angeles chargers",
        "lar": "los angeles rams", "la rams": "los angeles rams", "mia": "miami dolphins", "min": "minnesota vikings",
        "ne": "new england patriots", "no": "new orleans saints", "nyg": "new york giants", "ny giants": "new york giants",
        "nyj": "new york jets", "ny jets": "new york jets", "phi": "philadelphia eagles", "pit": "pittsburgh steelers",
        "sf": "san francisco 49ers", "sea": "seattle seahawks", "tb": "tampa bay buccaneers", "ten": "tennessee titans",
        "was": "washington commanders", "wsh": "washington commanders",
    },
}

APP_PART4A_DONE = True

MASTER_TEAM_MAP["NHL"] = {
    "ana": "anaheim ducks", "ari": "utah hockey club", "uta": "utah hockey club", "bos": "boston bruins",
    "buf": "buffalo sabres", "cgy": "calgary flames", "car": "carolina hurricanes", "chi": "chicago blackhawks",
    "col": "colorado avalanche", "cbj": "columbus blue jackets", "dal": "dallas stars", "det": "detroit red wings",
    "edm": "edmonton oilers", "fla": "florida panthers", "lak": "los angeles kings", "la kings": "los angeles kings",
    "min": "minnesota wild", "mtl": "montreal canadiens", "nsh": "nashville predators", "njd": "new jersey devils",
    "nj devils": "new jersey devils", "nyi": "new york islanders", "ny islanders": "new york islanders",
    "nyr": "new york rangers", "ny rangers": "new york rangers", "ott": "ottawa senators", "phi": "philadelphia flyers",
    "pit": "pittsburgh penguins", "sjs": "san jose sharks", "sj sharks": "san jose sharks", "sea": "seattle kraken",
    "stl": "st. louis blues", "st louis": "st. louis blues", "tbl": "tampa bay lightning", "tb lightning": "tampa bay lightning",
    "tor": "toronto maple leafs", "van": "vancouver canucks", "vgk": "vegas golden knights", "was": "washington capitals",
    "wsh": "washington capitals", "wpg": "winnipeg jets",
}

MASTER_TEAM_MAP["MLB"] = {
    "ari": "arizona diamondbacks", "atl": "atlanta braves", "bal": "baltimore orioles", "bos": "boston red sox",
    "chc": "chicago cubs", "chw": "chicago white sox", "cws": "chicago white sox", "cin": "cincinnati reds",
    "cle": "cleveland guardians", "col": "colorado rockies", "det": "detroit tigers", "hou": "houston astros",
    "kc": "kansas city royals", "laa": "los angeles angels", "la angels": "los angeles angels",
    "lad": "los angeles dodgers", "la dodgers": "los angeles dodgers", "mia": "miami marlins",
    "mil": "milwaukee brewers", "min": "minnesota twins", "nym": "new york mets", "ny mets": "new york mets",
    "nyy": "new york yankees", "ny yankees": "new york yankees", "oak": "oakland athletics", "ath": "athletics",
    "phi": "philadelphia phillies", "pit": "pittsburgh pirates", "sd": "san diego padres",
    "sf": "san francisco giants", "sea": "seattle mariners", "stl": "st. louis cardinals",
    "tb": "tampa bay rays", "tex": "texas rangers", "tor": "toronto blue jays", "was": "washington nationals", "wsh": "washington nationals",
}

CITY_ALIASES = {
    "was": "washington", "wsh": "washington", "cha": "charlotte", "lal": "los angeles lakers",
    "lac": "los angeles clippers", "nyk": "new york knicks", "bkn": "brooklyn", "gsw": "golden state",
    "gs": "golden state", "sas": "san antonio", "sa": "san antonio", "nop": "new orleans",
    "no": "new orleans", "okc": "oklahoma city", "phx": "phoenix", "por": "portland",
    "uta": "utah", "min": "minnesota", "den": "denver", "dal": "dallas", "hou": "houston",
    "mem": "memphis", "sac": "sacramento", "ind": "indiana", "mil": "milwaukee", "cle": "cleveland",
    "det": "detroit", "chi": "chicago", "atl": "atlanta", "mia": "miami", "orl": "orlando",
    "phi": "philadelphia", "bos": "boston", "tor": "toronto", "tb": "tampa bay", "gb": "green bay",
    "kc": "kansas city", "sf": "san francisco", "lv": "las vegas", "ne": "new england",
    "nyg": "new york giants", "nyj": "new york jets", "lar": "los angeles rams", "jac": "jacksonville",
    "jax": "jacksonville", "sd": "san diego", "stl": "st. louis", "njd": "new jersey",
    "nyi": "new york islanders", "nyr": "new york rangers", "cbj": "columbus", "vgk": "vegas",
    "wpg": "winnipeg", "cgy": "calgary", "edm": "edmonton", "van": "vancouver", "mtl": "montreal",
    "ott": "ottawa", "fla": "florida", "car": "carolina", "pit": "pittsburgh", "nsh": "nashville",
    "ari": "arizona", "col": "colorado", "sea": "seattle", "ana": "anaheim", "sjs": "san jose", "buf": "buffalo",
}

def normalize_team_name(name, sport="ALL"):
    tk = re.sub(r"^(Moneyline|Spread|Puck Line|Point Spread|Run Line|Total|Selection|Odds|Handle|Bets|Gap)\s+", "", str(name or "").strip(), flags=re.I)
    tk = re.sub(r"\s+", " ", tk).strip().lower().replace("’", "'")
    if not tk:
        return ""
    sp_up = str(sport or "ALL").upper()
    if sp_up in MASTER_TEAM_MAP and tk in MASTER_TEAM_MAP[sp_up]:
        return MASTER_TEAM_MAP[sp_up][tk]
    if sp_up == "ALL":
        for lg_k in ("NBA", "NFL", "NHL", "MLB"):
            if tk in MASTER_TEAM_MAP[lg_k]:
                return MASTER_TEAM_MAP[lg_k][tk]
    if sp_up in ("NCAAF", "NCAAB", "ALL"):
        tk = re.sub(r"\bst\.?\b", "state", tk)
        tk = re.sub(r"\bunc\b", "north carolina", tk)
        tk = re.sub(r"\buconn\b", "connecticut", tk)
        tk = re.sub(r"\bumass\b", "massachusetts", tk)
        tk = re.sub(r"\bupenn\b", "pennsylvania", tk)
        tk = re.sub(r"\bmiss\.?\b", "mississippi", tk)
    parts = tk.split()
    if parts and parts[0] in CITY_ALIASES:
        tk = f"{CITY_ALIASES[parts[0]]} {' '.join(parts[1:])}".strip()
    return tk

APP_PART4B_DONE = True

def smart_match_team(raw_name, games_list, active_lg="ALL"):
    tk_clean = re.sub(
        r"^(Moneyline|Spread|Puck Line|Point Spread|Run Line|Total|Selection|Odds|Handle|Bets|Gap)\s+",
        "", str(raw_name or "").strip(), flags=re.I
    ).strip()
    if len(tk_clean) < 2:
        return None
    ordered = sorted(
        enumerate(games_list),
        key=lambda x: 0 if (active_lg != "ALL" and x[1].get("league") == active_lg) else 1
    )
    for idx, gm in ordered:
        gm_lg = str(gm.get("league") or "ALL").upper()
        tk = normalize_team_name(tk_clean, gm_lg)
        aw = normalize_team_name(gm.get("away", ""), gm_lg)
        hm = normalize_team_name(gm.get("home", ""), gm_lg)
        if tk and aw and (tk == aw or tk in aw or aw in tk):
            return str(gm.get("id", idx)), True
        if tk and hm and (tk == hm or tk in hm or hm in tk):
            return str(gm.get("id", idx)), False
    for idx, gm in ordered:
        gm_lg = str(gm.get("league") or "ALL").upper()
        tk = normalize_team_name(tk_clean, gm_lg)
        tk_last = tk.split()[-1] if tk else ""
        aw = normalize_team_name(gm.get("away", ""), gm_lg)
        hm = normalize_team_name(gm.get("home", ""), gm_lg)
        if aw and len(tk_last) >= 4 and tk_last == aw.split()[-1]:
            return str(gm.get("id", idx)), True
        if hm and len(tk_last) >= 4 and tk_last == hm.split()[-1]:
            return str(gm.get("id", idx)), False
    return None

def parse_cleatz_and_tables(raw_text, games_list, store, active_lg="ALL"):
    updated_ids, unmatched = set(), []
    parsed_headers = 0
    norm_txt = raw_text.replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-")
    norm_txt = re.sub(r"\(\d{1,2}-\d{1,2}\)", " ", norm_txt)

    lines = [ln.strip() for ln in norm_txt.splitlines() if ln.strip()]
    rows, cur_row = [], []
    skip_exact = {
        "moneyline", "spread", "total", "puck line", "point spread", "run line",
        "selection", "odds", "handle", "bets", "gap", "matchup", "team",
        "line movement", "splits movement",
    }
    skip_prefixes = (
        "source odds", "bet %", "handle %", "recorded since",
        "ml ", "line movement", "splits movement",
        "sun ", "mon ", "tue ", "wed ", "thu ", "fri ", "sat ",
    )

    for ln in lines:
        low = ln.lower()
        if low in skip_exact or low.startswith(skip_prefixes):
            if cur_row:
                rows.append(" ".join(cur_row))
                cur_row = []
            continue
        is_new = (
            low.startswith(("over ", "under ", "o ", "u "))
            or bool(re.search(r"\b(?:vs\.?|@)\b", low))
            or (bool(re.match(r"^[A-Z0-9][a-zA-Z0-9\.'’&\-\s]{1,}", ln)) and not re.match(r"^[+-]?\d", ln))
        )
        if is_new and cur_row:
            rows.append(" ".join(cur_row))
            cur_row = [ln]
        else:
            cur_row.append(ln)
    if cur_row:
        rows.append(" ".join(cur_row))

    last_gid = None
    for r_str in rows:
        mh = re.match(r"^([A-Z0-9][a-zA-Z0-9\.'’&\-\s]{2,32}?)\s+(?:vs\.?|@)\s+([A-Z0-9][a-zA-Z0-9\.'’&\-\s]{2,32})$", r_str, flags=re.I)
        if mh:
            parsed_headers += 1
            t1, t2 = mh.group(1).strip(), mh.group(2).strip()
            res_m = smart_match_team(t1, games_list, active_lg) or smart_match_team(t2, games_list, active_lg)
            if res_m:
                last_gid = res_m[0]
            else:
                last_gid = None
                lbl = f"{t1} @ {t2}"
                if lbl not in unmatched:
                    unmatched.append(lbl)
            continue

        tm = re.match(r"^(?:Over|O)\s+(\d{1,3}(?:\.5)?)\s+(?:[+-]\d{3,4}\s+)?(\d{1,3})%\s+(\d{1,3})%", r_str, flags=re.I)
        if tm and last_gid:
            cur = store.get(last_gid, {"sp_b": 50, "sp_m": 50, "tot_b": 50, "tot_m": 50, "ml_b": 50, "ml_m": 50})
            cur["cur_tot"], cur["tot_m"], cur["tot_b"] = safe_float(tm.group(1)), safe_int(tm.group(2), 50), safe_int(tm.group(3), 50)
            cur["source"], cur["locked_manual"] = "PASTED (Handle Left • Bets Right)", True
            store[last_gid] = cur
            updated_ids.add(last_gid)
            continue

        um = re.match(r"^(?:Under|U)\s+(\d{1,3}(?:\.5)?)\s+(?:[+-]\d{3,4}\s+)?(\d{1,3})%\s+(\d{1,3})%", r_str, flags=re.I)
        if um and last_gid:
            cur = store.get(last_gid, {"sp_b": 50, "sp_m": 50, "tot_b": 50, "tot_m": 50, "ml_b": 50, "ml_m": 50})
            cur["cur_tot"], cur["tot_m"], cur["tot_b"] = safe_float(um.group(1)), 100 - safe_int(um.group(2), 50), 100 - safe_int(um.group(3), 50)
            cur["source"], cur["locked_manual"] = "PASTED (Handle Left • Bets Right)", True
            store[last_gid] = cur
            updated_ids.add(last_gid)
            continue

        rm = re.match(r"^([A-Z0-9][a-zA-Z0-9\.'’&\-\s]{1,34}?)\s+(?:([+-]\d{1,2}(?:\.5)?)\s+)?(?:([+-]\d{3,4})\s+)?(\d{1,3})%\s+(\d{1,3})%", r_str)
        if not rm:
            continue
        raw_team = rm.group(1).strip()
        res = smart_match_team(raw_team, games_list, active_lg)
        if not res:
            if raw_team not in unmatched:
                unmatched.append(raw_team)
            continue
        gid, is_aw = res
        last_gid = gid
        sp_str, odds_str, han_pct, bet_pct = rm.group(2), rm.group(3), safe_int(rm.group(4), 50), safe_int(rm.group(5), 50)
        cur = store.get(gid, {"sp_b": 50, "sp_m": 50, "tot_b": 50, "tot_m": 50, "ml_b": 50, "ml_m": 50})
        if sp_str:
            sp_num = safe_float(sp_str)
            cur["cur_sp"] = -sp_num if is_aw else sp_num
            cur["sp_m"] = han_pct if is_aw else (100 - han_pct)
            cur["sp_b"] = bet_pct if is_aw else (100 - bet_pct)
        elif odds_str:
            ov = safe_int(odds_str, -110)
            if is_aw:
                cur["cur_mla"], cur["ml_m"], cur["ml_b"] = ov, han_pct, bet_pct
            else:
                cur["cur_mlh"], cur["ml_m"], cur["ml_b"] = ov, 100 - han_pct, 100 - bet_pct
        else:
            cur["ml_m"] = han_pct if is_aw else (100 - han_pct)
            cur["ml_b"] = bet_pct if is_aw else (100 - bet_pct)
        cur["source"], cur["locked_manual"] = "PASTED (Handle Left • Bets Right)", True
        store[gid] = cur
        updated_ids.add(gid)

    for idx, gm in enumerate(games_list):
        gid = str(gm.get("id", idx))
        if gid in store:
            aw_raw, hm_raw = str(gm.get("away") or ""), str(gm.get("home") or "")
            gm_lg = str(gm.get("league") or "ALL").upper()
            store[f"{aw_raw.lower()}|{hm_raw.lower()}"] = store[gid]
            store[f"{normalize_team_name(aw_raw, gm_lg)}|{normalize_team_name(hm_raw, gm_lg)}"] = store[gid]
    return len(updated_ids), parsed_headers, unmatched

APP_PART5A_DONE = True

st.divider()
st.subheader("📊 Money Splits & Odds Updater (Handle Left • Bets Right)")
with st.expander("📋 Quick-Paste Cleatz / VSiN / DraftKings Splits", expanded=True):
    raw_txt = st.text_area("Paste splits text here:", height=110)
    if st.button("⚡ Apply Pasted Splits & Odds", use_container_width=True, type="primary") and raw_txt.strip():
        if not all_g:
            st.error("❌ Active slate is empty (0 games loaded)—tap ⚡ Scan Now at the top first!")
        else:
            cnt, hdr_cnt, missed = parse_cleatz_and_tables(raw_txt, all_g, sp_data, lg_filter)
            sync_all_records(all_g, sp_data)
            with open(SP_FILE, "w") as f:
                json.dump(sp_data, f, indent=2)
            if cnt > 0:
                st.success(f"✅ Parsed {max(cnt, hdr_cnt)} matchup(s) from text → Matched & updated {cnt} game(s) on today's slate!")
            else:
                st.warning(f"⚠️ Parsed {hdr_cnt} matchup(s) from text, but 0 matched today's {len(all_g)} scanned games. Check league filter ('ALL') or unmatched names below.")
            if missed:
                st.warning(f"⚠️ Unmatched team(s): {', '.join(missed)}")
            time.sleep(1.5)
            st.rerun()

filt_g = all_g if lg_filter == "ALL" else [g for g in all_g if str(g.get("league") or "").upper() == lg_filter]

if not filt_g:
    st.info("No games loaded for this league—tap **⚡ Scan Now** above.")

for idx, g in enumerate(filt_g):
    gid = str(g.get("id", idx))
    lg = str(g.get("league") or "").upper()
    away_n = str(g.get("away") or "Away").strip()
    home_n = str(g.get("home") or "Home").strip()
    mkey = f"{away_n.lower()}|{home_n.lower()}"
    norm_mkey = f"{normalize_team_name(away_n, lg)}|{normalize_team_name(home_n, lg)}"

    sv = sp_data.get(gid) or sp_data.get(mkey) or sp_data.get(norm_mkey) or {}
    ev = evaluate_game_pick(g, sv)
    state = g.get("state", "pre")
    badge = "🔴 LIVE" if state == "in" else ("🏁 FINAL" if state == "post" else f"🕒 {g.get('start_ct', 'Upcoming')}")
    score_line = f" • **{away_n} {g.get('a_score', 0)} @ {home_n} {g.get('h_score', 0)}**" if state in ("in", "post") else ""

    with st.expander(f"[{lg}] {away_n} @ {home_n} — {badge} | 🔥 {ev['max_gap']}% Max Gap • {ev['verdict']}: {ev['best_pick']} ({ev['hit_prob']}%)"):
        st.markdown(f"**Status:** {badge} ({g.get('clock', '')}){score_line}")
        if g.get("linescore"):
            st.caption(f"Box Score: {g['linescore']}")
        st.caption(f"No-Vig Fair Prob: {away_n} {ev['nv_away']}% / {home_n} {ev['nv_home']}% | Spread: {ev['c_sp']:+.1f} | Total: {ev['c_tot']} | ML: {ev['c_mla']:+d} / {ev['c_mlh']:+d}")

        for m_lbl, a_lbl, h_lbl, m_a, b_a in [
            ("Spread", away_n.split()[-1], home_n.split()[-1], ev["sm"], ev["sb"]),
            ("Total (O/U)", "Over", "Under", ev["tm"], ev["tb"]),
            ("Moneyline", away_n.split()[-1], home_n.split()[-1], ev["mm"], ev["mb"]),
        ]:
            m_h, b_h = 100 - m_a, 100 - b_a
            diff = m_a - b_a
            gap = abs(diff)
            lean_s = a_lbl if diff > 0 else (h_lbl if diff < 0 else "Even")
            tag = f"🔥 {gap}% GAP → {lean_s}" if gap >= 15 else (f"⚡ {gap}% Lean → {lean_s}" if gap >= 8 else f"{gap}% Gap")
            st.markdown(f"""
            <div style="margin:5px 0 9px 0; font-size:0.84rem;">
                <div style="display:flex; justify-content:space-between; flex-wrap:wrap; gap:6px;">
                    <span><b>{m_lbl}:</b> {a_lbl} {m_a}% Handle / {b_a}% Bets</span>
                    <span>{h_lbl} {m_h}% Handle / {b_h}% Bets &nbsp;|&nbsp; <b>{tag}</b></span>
                </div>
                <div style="width:100%; height:9px; background:#1E293B; border-radius:99px; overflow:hidden; display:flex; margin-top:3px;">
                    <div style="background:#38BDF8; height:100%; width:{m_a}%"></div>
                    <div style="background:#818CF8; height:100%; width:{m_h}%"></div>
                </div>
            </div>
            """, unsafe_allow_html=True)

def mask_token_info(tok):
    if not tok:
        return "EMPTY (length=0)"
    if len(tok) <= 8:
        return f"{tok[:2]}...{tok[-2:]} (length={len(tok)})"
    return f"{tok[:4]}...{tok[-4:]} (length={len(tok)})"

def get_github_credentials():
    token = ""
    repo = "steelerikaadam101/OddsOnFavorite"
    if hasattr(st, "secrets"):
        for key_name in ("GITHUB_TOKEN", "GH_TOKEN", "GITHUB_PAT", "github_token"):
            val = st.secrets.get(key_name)
            if val and str(val).strip():
                token = str(val).strip().strip('"').strip("'")
                break
        repo_val = st.secrets.get("GITHUB_REPO")
        if repo_val and str(repo_val).strip():
            repo = str(repo_val).strip().strip('"').strip("'")
    if not token:
        for key_name in ("GITHUB_TOKEN", "GH_TOKEN", "GITHUB_PAT"):
            val = os.environ.get(key_name, "").strip()
            if val:
                token = val.strip('"').strip("'")
                break
    return token, repo

def push_files_to_github():
    gh_token, repo = get_github_credentials()
    if not gh_token:
        return False, "Missing GITHUB_TOKEN in Streamlit Secrets.", []

    dot = chr(46)
    api_root = f"https://api{dot}github{dot}com"
    headers = {
        "Authorization": f"Bearer {gh_token}",
        "Accept": "application/vnd.github+json",
    }

    try:
        u_chk = requests.get(f"{api_root}/user", headers=headers, timeout=8)
        if u_chk.status_code == 401:
            diag = mask_token_info(gh_token)
            return False, f"GitHub rejected token (HTTP 401: Bad credentials). Secret read: `{diag}`. Verify it is an active token in Streamlit Secrets with no extra characters.", []
    except Exception as ex:
        return False, f"Network error reaching GitHub API: {ex}", []

    candidates = [
        "data/live_slate.json", "data/live_props.json", "data/model_tracker.csv",
        "data/final_results_history.csv", "data/individual_gap_results.csv",
        "data/predicted_vs_actual_scores.csv", "data/vsin_dk_cleatz_manual.json",
        "data/prop_splits.json", "data/prop_results_history.csv", "data/prop_individual_gap_results.csv",
    ]

    found_paths, missing_paths = [], []
    for rel_path in candidates:
        base_name = os.path.basename(rel_path)
        if os.path.exists(rel_path) and os.path.getsize(rel_path) > 0:
            found_paths.append((rel_path, rel_path))
        elif os.path.exists(base_name) and os.path.getsize(base_name) > 0:
            found_paths.append((base_name, rel_path))
        else:
            missing_paths.append(rel_path)

    if not found_paths:
        return False, "No local database files exist yet—tap ⚡ Scan Now at the top first to generate them!", missing_paths

    saved_cnt, last_err = 0, ""
    for local_path, remote_path in found_paths:
        with open(local_path, "rb") as f:
            b64_str = base64.b64encode(f.read()).decode("utf-8")
        api_url = f"{api_root}/repos/{repo}/contents/{remote_path}"
        sha = None
        try:
            chk = requests.get(api_url, headers=headers, timeout=8)
            if chk.status_code == 200:
                sha = chk.json().get("sha")
        except Exception:
            pass
        payload = {"message": f"Sync {remote_path} ({datetime.now(CT).strftime('%b %d %I:%M %p CT')})", "content": b64_str}
        if sha:
            payload["sha"] = sha
        try:
            res = requests.put(api_url, headers=headers, json=payload, timeout=10)
            if res.status_code in (200, 201):
                saved_cnt += 1
            else:
                err_msg = res.json().get("message", "") if res.content else ""
                last_err = f"HTTP {res.status_code} on {repo}/{remote_path}: {err_msg}"
        except Exception as ex:
            last_err = str(ex)

    if saved_cnt == 0:
        diag = mask_token_info(gh_token)
        return False, f"GitHub upload failed ({last_err}). Token read: `{diag}`.", missing_paths
    return True, f"Saved {saved_cnt} database file(s) permanently to {repo}!", missing_paths

st.divider()
if st.button("☁️ 1-Click Save All Results, Gaps & Splits Directly to GitHub", use_container_width=True, type="primary"):
    with st.spinner("Syncing to GitHub..."):
        ok, msg, missing_list = push_files_to_github()
    if ok:
        st.success(msg)
    else:
        st.warning(msg)
    if missing_list:
        st.caption(f"Skipped not-yet-created files: {', '.join(missing_list)}")

APP_REBUILD_COMPLETE = True






