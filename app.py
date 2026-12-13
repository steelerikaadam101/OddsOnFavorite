import os, json, time, re, base64
from datetime import datetime, timedelta
import pytz, requests, pandas as pd, streamlit as st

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
        return float(val)
    except Exception:
        return default

def safe_int(val, default=0):
    try:
        if val is None or str(val).strip() == "":
            return default
        return int(float(val))
    except Exception:
        return default

def raw_implied_prob(odds):
    o = safe_float(odds, -110.0)
    if o == 0:
        return 0.5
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

CLEAN_PART1_DONE = True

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
            mkt_type, side_key = "SPREAD", ("HOME" if sp_move < 0 else "AWAY")
            best_pick = f"{g['home']} {c_sp:+.1f}" if sp_move < 0 else f"{g['away']} {-c_sp:+.1f}"
        elif c_tot > 0 and tot_move != 0:
            mkt_type, side_key = "TOTAL", ("OVER" if tot_move > 0 else "UNDER")
            best_pick = f"Over {c_tot}" if tot_move > 0 else f"Under {c_tot}"
        else:
            mkt_type, side_key = "ML", ("HOME" if nv_home >= nv_away else "AWAY")
            best_pick = f"{g['home']} ML ({c_mlh:+d})" if nv_home >= nv_away else f"{g['away']} ML ({c_mla:+d})"

    base_fair = nv_away if side_key == "AWAY" else (nv_home if side_key == "HOME" else 50.0)
    move_boost = min(12.0, (abs(sp_move) * 2.5) + (abs(tot_move) * 1.5))
    dyn_prob = round(min(91.0, max(50.0, base_fair) + move_boost + (max_gap * 0.60)), 1)
    dyn_verd = "STRONG PLAY" if (max_gap >= 15 or abs(sp_move) >= 2.0 or abs(tot_move) >= 3.0) else ("LEAN" if (max_gap >= 8 or abs(sp_move) >= 1.0 or base_fair >= 64.0) else "PASS")

    grade = "PENDING"
    if g.get("state") == "post":
        grade = grade_single_market(mkt_type, side_key, safe_float(g.get("a_score"), 0.0), safe_float(g.get("h_score"), 0.0), c_sp, c_tot)
    return max_gap, best_pick, dyn_verd, dyn_prob, grade, sp_diff, tot_diff, ml_diff, nv_away, nv_home

PART2A_DONE = True

def project_game_scores(g, sv):
    lg = g.get("league", "")
    c_sp = safe_float(sv["cur_sp"]) if "cur_sp" in sv else safe_float(g.get("current_spread"), 0.0)
    c_tot = safe_float(sv["cur_tot"]) if "cur_tot" in sv else safe_float(g.get("current_total"), 0.0)
    if c_tot <= 0:
        defaults = {"NFL": 44.5, "NBA": 224.5, "NHL": 6.0, "MLB": 8.5, "NCAAF": 52.5, "NCAAB": 144.5}
        c_tot = defaults.get(lg, 0.0)
    if c_tot <= 0:
        return None
    sp_gap = (safe_int(sv.get("sp_m"), 50) - safe_int(sv.get("sp_b"), 50)) / 100.0
    tot_gap = (safe_int(sv.get("tot_m"), 50) - safe_int(sv.get("tot_b"), 50)) / 100.0
    adj_tot = round(c_tot + (tot_gap * 4.5), 1)
    adj_home_margin = round((-c_sp) - (sp_gap * 3.0), 1)
    proj_h = round(max(0.0, (adj_tot + adj_home_margin) / 2.0), 1)
    proj_a = round(max(0.0, (adj_tot - adj_home_margin) / 2.0), 1)

    if lg == "MLB":
        w = [0.12, 0.11, 0.12, 0.12, 0.11, 0.11, 0.11, 0.10, 0.10]
        seg_str = f"Proj Innings: Away [{'-'.join(str(round(proj_a*x,1)) for x in w)}] vs Home [{'-'.join(str(round(proj_h*x,1)) for x in w)}]"
    elif lg == "NHL":
        w = [0.30, 0.35, 0.35]
        seg_str = " | ".join([f"P{i+1}: {round(proj_a*w[i],1)}-{round(proj_h*w[i],1)}" for i in range(3)])
    elif lg == "NCAAB":
        w = [0.48, 0.52]
        seg_str = " | ".join([f"H{i+1}: {round(proj_a*w[i],1)}-{round(proj_h*w[i],1)}" for i in range(2)])
    else:
        w = [0.23, 0.27, 0.24, 0.26]
        seg_str = " | ".join([f"Q{i+1}: {round(proj_a*w[i],1)}-{round(proj_h*w[i],1)}" for i in range(4)])

    return {
        "proj_a": proj_a, "proj_h": proj_h, "proj_tot": round(proj_a + proj_h, 1),
        "seg_str": seg_str,
        "summary": f"🔮 Model Proj: {g['away']} {proj_a} - {g['home']} {proj_h} (Total {round(proj_a + proj_h, 1)}) | {seg_str}"
    }

def sync_all_records(games_list, store):
    if not games_list:
        return
    now_ct = datetime.now(CT)
    active_rows, new_hist, new_gaps, new_cmp = [], [], [], []

    existing = pd.read_csv(HISTORY_FILE) if os.path.exists(HISTORY_FILE) else pd.DataFrame()
    done_ids = set(existing["game_id"].astype(str)) if (not existing.empty and "game_id" in existing.columns) else set()
    gap_existing = pd.read_csv(GAP_STATS_FILE) if os.path.exists(GAP_STATS_FILE) else pd.DataFrame()
    done_gap_keys = set(gap_existing["uid"].astype(str)) if (not gap_existing.empty and "uid" in gap_existing.columns) else set()
    cmp_existing = pd.read_csv(PRED_COMPARE_FILE) if os.path.exists(PRED_COMPARE_FILE) else pd.DataFrame()
    done_cmp_ids = set(cmp_existing["game_id"].astype(str)) if (not cmp_existing.empty and "game_id" in cmp_existing.columns) else set()

    for idx, g in enumerate(games_list):
        gid = str(g.get("id", idx))
        mkey = f"{g.get('away','').lower()}|{g.get('home','').lower()}"
        sv = store.get(gid) or store.get(mkey) or {}
        if sv:
            store[gid] = sv
            store[mkey] = sv

        c_sp = safe_float(sv["cur_sp"]) if "cur_sp" in sv else safe_float(g.get("current_spread"), 0.0)
        c_tot = safe_float(sv["cur_tot"]) if "cur_tot" in sv else safe_float(g.get("current_total"), 0.0)
        max_gap, best_pick, dyn_verd, dyn_prob, grade, sp_diff, tot_diff, ml_diff, nv_a, nv_h = evaluate_game_pick(g, sv)

        sp_side = g["away"] if sp_diff > 0 else (g["home"] if sp_diff < 0 else "Even")
        tot_side = "Over" if tot_diff > 0 else ("Under" if tot_diff < 0 else "Even")
        ml_side = g["away"] if ml_diff > 0 else (g["home"] if ml_diff < 0 else "Even")
        a_sc, h_sc = safe_float(g.get("a_score"), 0.0), safe_float(g.get("h_score"), 0.0)
        sc_str = f"{int(a_sc)}-{int(h_sc)}" if g.get("state") in ("in", "post") else "Pre"

        active_rows.append({
            "date": now_ct.strftime("%Y-%m-%d"), "league": g["league"], "matchup": f"{g['away']} @ {g['home']}",
            "score": sc_str, "line_score": g.get("linescore", ""), "no_vig_prob": f"{nv_a}% / {nv_h}%",
            "pick": best_pick, "result": grade, "spread_gap": f"{abs(sp_diff)}% ({sp_side})",
            "total_gap": f"{abs(tot_diff)}% ({tot_side})", "ml_gap": f"{abs(ml_diff)}% ({ml_side})",
            "verdict": dyn_verd, "hit_prob": dyn_prob,
        })

        if g.get("state") == "post":
            if gid not in done_ids:
                done_ids.add(gid)
                new_hist.append({
                    "game_id": gid, "date": now_ct.strftime("%Y-%m-%d"), "league": g["league"],
                    "matchup": f"{g['away']} @ {g['home']}", "final_score": f"{int(a_sc)}-{int(h_sc)}",
                    "line_score": g.get("linescore", ""), "pick": best_pick, "verdict": dyn_verd, "result": grade,
                    "spread_gap": f"{abs(sp_diff)}% ({sp_side})", "total_gap": f"{abs(tot_diff)}% ({tot_side})",
                    "ml_gap": f"{abs(ml_diff)}% ({ml_side})", "hit_prob": dyn_prob,
                })

            for m_name, g_num, s_key, p_lbl in [
                ("SPREAD", abs(sp_diff), "AWAY" if sp_diff > 0 else ("HOME" if sp_diff < 0 else "EVEN"), f"{sp_side} {-c_sp:+.1f}" if sp_diff > 0 else f"{sp_side} {c_sp:+.1f}"),
                ("TOTAL", abs(tot_diff), "OVER" if tot_diff > 0 else ("UNDER" if tot_diff < 0 else "EVEN"), f"{tot_side} {c_tot}"),
                ("ML", abs(ml_diff), "AWAY" if ml_diff > 0 else ("HOME" if ml_diff < 0 else "EVEN"), f"{ml_side} ML"),
            ]:
                uid = f"{mkey}_{m_name}"
                if s_key == "EVEN" or uid in done_gap_keys:
                    continue
                m_res = grade_single_market(m_name, s_key, a_sc, h_sc, c_sp, c_tot)
                if m_res != "SKIP":
                    done_gap_keys.add(uid)
                    new_gaps.append({
                        "uid": uid, "date": now_ct.strftime("%Y-%m-%d"), "league": g["league"],
                        "matchup": f"{g['away']} @ {g['home']}", "market": m_name,
                        "gap_number": int(g_num), "pick": p_lbl, "result": m_res,
                    })

            if gid not in done_cmp_ids:
                proj = project_game_scores(g, sv)
                if proj:
                    done_cmp_ids.add(gid)
                    act_tot = a_sc + h_sc
                    new_cmp.append({
                        "game_id": gid, "date": now_ct.strftime("%Y-%m-%d"), "league": g["league"],
                        "matchup": f"{g['away']} @ {g['home']}",
                        "pred_final": f"{proj['proj_a']}-{proj['proj_h']} (Tot {proj['proj_tot']})",
                        "actual_final": f"{int(a_sc)}-{int(h_sc)} (Tot {int(act_tot)})",
                        "total_diff_err": round(abs(act_tot - proj["proj_tot"]), 1),
                        "pred_splits": proj["seg_str"], "actual_splits": g.get("linescore", ""),
                        "model_pick": best_pick, "verdict": dyn_verd,
                        "sharp_gaps": f"Sp:{abs(sp_diff)}% | Tot:{abs(tot_diff)}% | ML:{abs(ml_diff)}%",
                        "pick_result": grade,
                    })

    pd.DataFrame(active_rows).to_csv(LOG_FILE, index=False)
    if new_hist:
        pd.concat([existing, pd.DataFrame(new_hist)], ignore_index=True).to_csv(HISTORY_FILE, index=False)
    if new_gaps:
        pd.concat([gap_existing, pd.DataFrame(new_gaps)], ignore_index=True).to_csv(GAP_STATS_FILE, index=False)
    if new_cmp:
        pd.concat([cmp_existing, pd.DataFrame(new_cmp)], ignore_index=True).to_csv(PRED_COMPARE_FILE, index=False)

PART2B_DONE = True

def run_scan():
    key = st.secrets.get("ODDS_API_KEY", "").strip() if hasattr(st, "secrets") else ""
    now = datetime.now(CT)
    prev = {g.get("id", ""): g for g in (json.load(open(SLATE_FILE)).get("games", []) if os.path.exists(SLATE_FILE) else [])}
    dot = chr(46)
    games, seen_pairs, host = [], set(), f"https://api{dot}the-odds-api{dot}com"

    for lg, (okey, esp, elg) in SPORT_MAP.items():
        eevs = fetch_espn(esp, elg, days_back=7)
        lmap = parse_espn_live_map(lg, eevs)
        revs = []
        if key:
            try:
                r = requests.get(f"{host}/v4/sports/{okey}/odds", params={"apiKey": key, "regions": "us", "markets": "h2h" if lg=="GOLF" else "h2h,spreads,totals", "oddsFormat": "american"}, timeout=8)
                if r.status_code == 200:
                    revs = r.json()
            except Exception:
                pass
        for ev in revs:
            gid = str(ev.get("id", f"{lg}_{ev.get('home_team','')}"))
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
            st_str = "Upcoming"
            try:
                st_str = datetime.fromisoformat(ev["commence_time"].replace("Z","+00:00")).astimezone(CT).strftime("%a %I:%M %p CT")
            except Exception:
                pass
            linfo = lmap.get(gid) or lmap.get(pair) or {}
            games.append({
                "id": gid, "league": lg, "home": home, "away": away, "start_ct": st_str,
                "open_spread": old.get("open_spread", sp), "current_spread": sp,
                "open_total": old.get("open_total", tot), "current_total": tot,
                "ml_home": mlh, "ml_away": mla, "state": linfo.get("state", "pre"), "clock": linfo.get("detail", ""),
                "h_score": linfo.get("h_score", "0"), "a_score": linfo.get("a_score", "0"),
                "h_rec": linfo.get("h_rec", ""), "a_rec": linfo.get("a_rec", ""), "linescore": linfo.get("linescore", ""),
            })

        for e in eevs:
            comp = (e.get("competitions") or [{}])[0]
            cs = comp.get("competitors") or []
            if lg == "GOLF":
                if revs: continue
                gid = str(e.get("id", "GOLF_PGA"))
                games.append({"id": gid, "league": "GOLF", "home": e.get("name", "PGA Tour"), "away": "PGA Tour", "start_ct": "Tournament", "open_spread": 0.0, "current_spread": 0.0, "open_total": 0.0, "current_total": 0.0, "ml_home": 650, "ml_away": 650, "state": "pre", "clock": "", "h_score": "0", "a_score": "0", "h_rec": "", "a_rec": "", "linescore": ""})
            elif len(cs) >= 2:
                hc = next((c for c in cs if c.get("homeAway") == "home"), cs[0])
                ac = next((c for c in cs if c.get("homeAway") == "away"), cs[1])
                ht = (hc.get("team") or hc.get("athlete") or {}).get("displayName", "Home")
                at = (ac.get("team") or ac.get("athlete") or {}).get("displayName", "Away")
                pair = f"{at.lower()}|{ht.lower()}"
                if pair in seen_pairs:
                    continue
                seen_pairs.add(pair)
                gid = str(e.get("id", f"{lg}_{ht}"))
                odds_obj = (comp.get("odds") or [{}])[0]
                sp = safe_float(odds_obj.get("spread"), 0.0)
                tot = safe_float(odds_obj.get("overUnder"), 0.0)
                mlh = safe_int((odds_obj.get("homeTeamOdds") or {}).get("moneyLine"), -110)
                mla = safe_int((odds_obj.get("awayTeamOdds") or {}).get("moneyLine"), -110)
                old = prev.get(gid, {})
                linfo = lmap.get(gid) or lmap.get(pair) or {}
                st_str = "Upcoming"
                try:
                    st_str = datetime.fromisoformat(e.get("date", "").replace("Z", "+00:00")).astimezone(CT).strftime("%a %I:%M %p CT")
                except Exception:
                    pass
                games.append({
                    "id": gid, "league": lg, "home": ht, "away": at, "start_ct": st_str,
                    "open_spread": old.get("open_spread", sp), "current_spread": sp,
                    "open_total": old.get("open_total", tot), "current_total": tot,
                    "ml_home": mlh, "ml_away": mla, "state": linfo.get("state", "pre"), "clock": linfo.get("detail", ""),
                    "h_score": linfo.get("h_score", "0"), "a_score": linfo.get("a_score", "0"),
                    "h_rec": linfo.get("h_rec", ""), "a_rec": linfo.get("a_rec", ""), "linescore": linfo.get("linescore", ""),
                })

    payload = {"updated_ct": now.strftime("%b %d • %I:%M %p CT"), "scanned_ts": time.time(), "games": games}
    json.dump(payload, open(SLATE_FILE, "w"))
    store = json.load(open(SP_FILE)) if os.path.exists(SP_FILE) else {}
    sync_all_records(games, store)
    json.dump(store, open(SP_FILE, "w"))
    return payload

def build_ai_edge_context(games_list, store):
    edge_items = []
    for idx, g in enumerate(games_list):
        if g.get("state") == "post":
            continue
        gid = str(g.get("id", idx))
        mkey = f"{g.get('away','').lower()}|{g.get('home','').lower()}"
        sv = store.get(gid) or store.get(mkey) or {}
        max_gap, best_pick, dyn_verd, dyn_prob, _, sp_diff, tot_diff, ml_diff, nv_a, nv_h = evaluate_game_pick(g, sv)
        if dyn_verd == "PASS" and max_gap == 0:
            continue
        proj = project_game_scores(g, sv)
        edge_items.append({
            "league": g["league"], "matchup": f"{g['away']} @ {g['home']}", "start_ct": g.get("start_ct", ""),
            "no_vig_fair_prob": {"away": f"{nv_a}%", "home": f"{nv_h}%"},
            "sharp_gaps_handle_minus_bets": {"spread_gap": f"{sp_diff:+d}%", "total_gap": f"{tot_diff:+d}%", "ml_gap": f"{ml_diff:+d}%"},
            "verdict": dyn_verd, "recommended_pick": best_pick, "model_hit_prob": f"{dyn_prob}%",
            "projected_score": proj["summary"] if proj else "N/A",
        })
    gap_hist = []
    if os.path.exists(GAP_STATS_FILE):
        gdf = pd.read_csv(GAP_STATS_FILE)
        if not gdf.empty and "gap_number" in gdf.columns:
            for gv, grp in gdf.groupby("gap_number"):
                w, l = int((grp["result"] == "✅ WON").sum()), int((grp["result"] == "❌ LOST").sum())
                if (w + l) > 0:
                    gap_hist.append({"gap_pct": f"{int(gv)}%", "record": f"{w}-{l}", "win_rate": f"{round(w/(w+l)*100,1)}%"})
    return json.dumps({"active_edges": edge_items[:25], "historical_gap_performance": gap_hist}, indent=2)

PART2C_DONE = True

st.markdown("<style>.stApp{background:#0B0F19;color:#F1F5F9;}.card{background:#131A2A;border:1px solid #1E293B;border-radius:12px;padding:12px;margin-bottom:8px;}</style>", unsafe_allow_html=True)

saved = st.session_state.get("slate") or (json.load(open(SLATE_FILE)) if os.path.exists(SLATE_FILE) else {})
if not saved.get("games") or (time.time() - saved.get("scanned_ts", 0)) >= 900:
    with st.spinner("Auto-scanning live slate (15-min refresh)..."):
        st.session_state["slate"] = run_scan()
else:
    st.session_state["slate"] = saved

slate = st.session_state["slate"]
all_g = slate.get("games", [])
sp_data = json.load(open(SP_FILE)) if os.path.exists(SP_FILE) else {}
sync_all_records(all_g, sp_data)
st.markdown('<meta http-equiv="refresh" content="900">', unsafe_allow_html=True)

c1, c2 = st.columns([3, 1])
with c1:
    st.title("⚡ OddsOnFavorite")
    st.caption(f"15-Min Auto-Scan Active • Last Scan: **{slate.get('updated_ct', 'Now')}**")
with c2:
    if st.button("⚡ Scan Now", use_container_width=True, type="primary"):
        with st.spinner("Scanning..."):
            st.session_state["slate"] = run_scan()
        st.rerun()

lg_filter = st.radio("League", ["ALL", "NFL", "NBA", "NHL", "MLB", "NCAAF", "NCAAB", "UFC", "TENNIS", "GOLF"], horizontal=True, label_visibility="collapsed")
t_games, t_props, t_parlay, t_track, t_ai = st.tabs(["⚡ Games", "🎯 Props", "🎰 Parlays", "📊 Tracker", "🤖 AI Analyst"])

def fmt_mkt(name, tix_a, mon_a, side_a, side_h):
    diff = mon_a - tix_a
    gap = abs(diff)
    lean = side_a if diff > 0 else side_h
    a_lbl, h_lbl = side_a.split()[-1], side_h.split()[-1]
    if gap >= 15:
        tag = f"<span style='color:#FBBF24;font-weight:700;'>🔥 {gap}% GAP → {lean}</span>"
    elif gap >= 8:
        tag = f"<span style='color:#38BDF8;font-weight:600;'>⚡ {gap}% Lean → {lean}</span>"
    else:
        tag = f"<span style='color:#94A3B8;'>{gap}% Gap</span>"
    return f"<div><b>{name}:</b> {a_lbl} {mon_a}% Handle / {tix_a}% Bets • {h_lbl} {100-mon_a}% Handle / {100-tix_a}% Bets | {tag}</div>"

with t_games:
    f1, f2 = st.columns(2)
    with f1: only_top = st.toggle("🔥 Top Plays Only", value=False)
    with f2: only_live = st.toggle("🔴 Live Games Only", value=False)

    g_list = [g for g in all_g if (lg_filter == "ALL" or g["league"] == lg_filter)]
    for idx_g, g in enumerate(g_list):
        gid = str(g.get("id", idx_g))
        mkey = f"{g.get('away','').lower()}|{g.get('home','').lower()}"
        state = g.get("state", "pre")
        if only_live and state != "in": continue
        sv = sp_data.get(gid) or sp_data.get(mkey) or {}
        sb, sm = safe_int(sv.get("sp_b"), 50), safe_int(sv.get("sp_m"), 50)
        tb, tm = safe_int(sv.get("tot_b"), 50), safe_int(sv.get("tot_m"), 50)
        mb, mm = safe_int(sv.get("ml_b"), 50), safe_int(sv.get("ml_m"), 50)
        c_sp = safe_float(sv["cur_sp"]) if "cur_sp" in sv else safe_float(g.get("current_spread"), 0.0)
        c_tot = safe_float(sv["cur_tot"]) if "cur_tot" in sv else safe_float(g.get("current_total"), 0.0)
        c_mlh = safe_int(sv["cur_mlh"]) if "cur_mlh" in sv else safe_int(g.get("ml_home"), -110)
        c_mla = safe_int(sv["cur_mla"]) if "cur_mla" in sv else safe_int(g.get("ml_away"), -110)
        o_sp = safe_float(g.get("open_spread"), 0.0) or c_sp
        o_tot = safe_float(g.get("open_total"), 0.0) or c_tot

        max_gap, best_pick, dyn_verd, dyn_prob, grade, _, _, _, nv_a, nv_h = evaluate_game_pick(g, sv)
        if only_top and dyn_verd not in ("STRONG PLAY", "LEAN"): continue

        v_color = "#34D399" if dyn_verd == "STRONG PLAY" else ("#38BDF8" if dyn_verd == "LEAN" else "#94A3B8")
        res_tag = f" [{grade}]" if grade not in ("PENDING", "FINAL", "SKIP") else ""
        verd_badge = f"{dyn_verd} • {best_pick} ({dyn_prob}%){res_tag}" if dyn_verd != "PASS" else f"PASS ({dyn_prob}%){res_tag}"

        clock_txt = g.get("clock", "")
        ls_html = f"<br><span style='font-size:0.78rem;color:#FBBF24;'>📊 {g['linescore']}</span>" if g.get("linescore") else ""
        a_rec = f" <span style='color:#94A3B8;font-size:0.85rem;'>({g['a_rec']})</span>" if g.get("a_rec") else ""
        h_rec = f" <span style='color:#94A3B8;font-size:0.85rem;'>({g['h_rec']})</span>" if g.get("h_rec") else ""

        if state == "in":
            status_badge = f"<span style='color:#F87171;font-weight:700;'>🔴 LIVE • {clock_txt}</span>"
            matchup_line = f"{g['away']}{a_rec} <span style='color:#FBBF24;font-size:1.18rem;'>{g.get('a_score','0')}</span> vs {g['home']}{h_rec} <span style='color:#FBBF24;font-size:1.18rem;'>{g.get('h_score','0')}</span>{ls_html}"
        elif state == "post":
            status_badge = f"<span style='color:#94A3B8;font-weight:700;'>✅ {clock_txt or 'FINAL'}</span>"
            matchup_line = f"{g['away']}{a_rec} <span style='color:#E2E8F0;font-size:1.12rem;'>{g.get('a_score','0')}</span> vs {g['home']}{h_rec} <span style='color:#E2E8F0;font-size:1.12rem;'>{g.get('h_score','0')}</span>{ls_html}"
        else:
            status_badge = f"<b>{g['league']} • {g['start_ct']}</b>"
            matchup_line = f"{g['away']}{a_rec} vs {g['home']}{h_rec}"

        if g["league"] == "GOLF":
            line_txt = f"⛳ Outright Fav: {c_mlh:+d} • Top-5/10/20/H2H"
            right_html = "<div style='color:#94A3B8;font-size:0.8rem;'>⛳ Outright & H2H Market Active</div>"
        elif g["league"] in ("UFC", "TENNIS"):
            line_txt = f"ML: {g['away']} ({c_mla:+d}) vs {g['home']} ({c_mlh:+d}) | No-Vig: {nv_a}% / {nv_h}%"
            right_html = fmt_mkt("ML", mb, mm, g["away"], g["home"])
        else:
            line_txt = f"Spread: Open {o_sp} → {c_sp} | O/U: {o_tot} → {c_tot} | ML: {g['away'][:3].upper()} {c_mla:+d} / {g['home'][:3].upper()} {c_mlh:+d} (No-Vig: {nv_a}%/{nv_h}%)"
            right_html = f"<div style='font-size:0.78rem;line-height:1.55;'>{fmt_mkt('Spread', sb, sm, g['away'], g['home'])}{fmt_mkt('Total', tb, tm, 'Over', 'Under')}{fmt_mkt('ML', mb, mm, g['away'], g['home'])}</div>"

        st.markdown(f"<div class='card' style='display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap;'><div style='flex:1.2;min-width:250px;'>{status_badge} | <span style='color:{v_color};font-weight:700;'>{verd_badge}</span><br><span style='font-size:1.08rem;font-weight:700;'>{matchup_line}</span><br><span style='font-size:0.83rem;color:#38BDF8;'>{line_txt}</span></div><div style='flex:1.2;min-width:270px;background:#0B111E;padding:8px 12px;border-radius:10px;border:1px solid #1E293B;'>{right_html}</div></div>", unsafe_allow_html=True)

    with st.expander("🔮 Model Score Projections (Final Score + Quarter / Period / Inning Breakdown)", expanded=False):
        proj_games = [g for g in g_list if g["league"] in ("NFL", "NBA", "NHL", "MLB", "NCAAF", "NCAAB")]
        for idx_p, g in enumerate(proj_games[:35]):
            gid = str(g.get("id", idx_p))
            mkey = f"{g.get('away','').lower()}|{g.get('home','').lower()}"
            sv = sp_data.get(gid) or sp_data.get(mkey) or {}
            proj = project_game_scores(g, sv)
            if not proj: continue
            _, best_pick, dyn_verd, dyn_prob, _, _, _, _, _, _ = evaluate_game_pick(g, sv)
            act_ls = f"<br><span style='color:#34D399;'>✅ Actual: {g.get('a_score','0')}-{g.get('h_score','0')} | {g.get('linescore','')}</span>" if g.get("state") in ("in", "post") else ""
            st.markdown(f"<div class='card' style='padding:10px 12px;margin-bottom:6px;'><b>{g['league']} • {g['away']} vs {g['home']}</b> | <span style='color:#38BDF8;font-weight:700;'>{dyn_verd}: {best_pick} ({dyn_prob}%)</span><br><span style='color:#FBBF24;font-size:0.86rem;font-weight:600;'>{proj['summary']}</span>{act_ls}</div>", unsafe_allow_html=True)

PART3A_DONE = True

PROP_MARKETS = {
    "NFL": "player_pass_yds,player_rush_yds,player_reception_yds,player_anytime_td",
    "NBA": "player_points,player_rebounds,player_assists,player_threes",
    "NHL": "player_points,player_shots_on_goal,player_goals",
    "MLB": "pitcher_strikeouts,batter_hits,batter_total_bases",
    "NCAAF": "player_pass_yds,player_rush_yds,player_reception_yds",
    "NCAAB": "player_points,player_rebounds,player_assists",
}

STAT_KEY_MAP = {
    "points": ("PTS", "points"), "rebounds": ("REB", "rebounds"), "assists": ("AST", "assists"),
    "threes": ("3PT", "threePointFieldGoalsMade"), "pass yds": ("YDS", "passingYards"),
    "rush yds": ("YDS", "rushingYards"), "rec yds": ("YDS", "receivingYards"),
    "shots on goal": ("SOG", "shotsTotal"), "goals": ("G", "goals"),
    "strikeouts": ("SO", "strikeouts"), "hits": ("H", "hits"),
}

def scan_player_props(games_list):
    key = st.secrets.get("ODDS_API_KEY", "").strip() if hasattr(st, "secrets") else ""
    prev_props = {p["pid"]: p for p in (json.load(open(PROPS_FILE)).get("props", []) if os.path.exists(PROPS_FILE) else [])}
    props_out, dot = [], chr(46)
    host = f"https://api{dot}the-odds-api{dot}com"
    if key:
        for lg, mkts in PROP_MARKETS.items():
            okey = SPORT_MAP[lg][0]
            lg_games = [g for g in games_list if g.get("league") == lg and g.get("state") == "pre" and len(str(g.get("id", ""))) > 15][:5]
            for g in lg_games:
                try:
                    r = requests.get(f"{host}/v4/sports/{okey}/events/{g['id']}/odds", params={"apiKey": key, "regions": "us", "markets": mkts, "oddsFormat": "american"}, timeout=6)
                    if r.status_code != 200: continue
                    for m in ((r.json().get("bookmakers") or [{}])[0].get("markets") or []):
                        m_lbl = m.get("key", "").replace("player_", "").replace("pitcher_", "").replace("batter_", "").replace("_", " ").title()
                        by_player = {}
                        for o in m.get("outcomes") or []:
                            pl = o.get("description") or o.get("name") or "Player"
                            by_player.setdefault(pl, {})[o.get("name", "Over")] = (safe_float(o.get("point"), 0.5), safe_int(o.get("price"), -110))
                        for pl, sides in by_player.items():
                            ov_pt, ov_od = sides.get("Over", sides.get("Yes", (0.5, -110)))
                            un_pt, un_od = sides.get("Under", (ov_pt, -110))
                            pid = f"{g['id']}_{pl}_{m['key']}"
                            old = prev_props.get(pid, {})
                            props_out.append({
                                "pid": pid, "game_id": g["id"], "league": lg, "matchup": f"{g['away']} @ {g['home']}",
                                "player": pl, "stat": m_lbl, "open_line": old.get("open_line", ov_pt), "line": ov_pt,
                                "over_odds": ov_od, "under_odds": un_od, "actual": None,
                            })
                except Exception:
                    pass
    if not props_out and prev_props:
        props_out = list(prev_props.values())
    payload = {"updated_ct": datetime.now(CT).strftime("%b %d • %I:%M %p CT"), "props": props_out}
    json.dump(payload, open(PROPS_FILE, "w"))
    return payload

PART3B1_DONE = True

def sync_and_grade_props(props_list, p_store, auto_espn=True):
    final_by_pair = {f"{g.get('away','').lower()}|{g.get('home','').lower()}": (str(g.get("id", "")), g.get("league", "")) for g in all_g if g.get("state") == "post"}
    dot = chr(46)
    host = f"https://site{dot}api{dot}espn{dot}com"
    box_cache, graded_new = {}, 0

    if auto_espn and props_list:
        for p in props_list:
            pid = str(p.get("pid", ""))
            sv = p_store.get(pid, {})
            if sv.get("actual") is not None or p.get("actual") is not None: continue
            lg = p.get("league", "")
            matchup = str(p.get("matchup", "")).lower()
            if " @ " not in matchup or lg not in SPORT_MAP: continue
            aw_s, hm_s = matchup.split(" @ ", 1)
            mkey = f"{aw_s.strip()}|{hm_s.strip()}"
            if mkey not in final_by_pair: continue
            eid, _ = final_by_pair[mkey]
            if not eid.isdigit(): continue
            if eid not in box_cache:
                _, esp, elg = SPORT_MAP[lg]
                try:
                    r = requests.get(f"{host}/apis/site/v2/sports/{esp}/{elg}/summary?event={eid}", timeout=7)
                    box_cache[eid] = r.json() if r.status_code == 200 else {}
                except Exception:
                    box_cache[eid] = {}
            bs = (box_cache.get(eid) or {}).get("boxscore") or {}
            pl_target, st_target = str(p.get("player", "")).strip().lower(), str(p.get("stat", "")).strip().lower()
            lbl_m, name_m = STAT_KEY_MAP.get(st_target, ("", ""))
            found_val = None
            for grp in bs.get("players") or []:
                for cat in grp.get("statistics") or []:
                    labels = [str(x).upper() for x in (cat.get("labels") or [])]
                    names = [str(x).lower() for x in (cat.get("names") or [])]
                    c_idx = labels.index(lbl_m.upper()) if (lbl_m and lbl_m.upper() in labels) else (names.index(name_m.lower()) if (name_m and name_m.lower() in names) else -1)
                    if c_idx < 0: continue
                    for ath in cat.get("athletes") or []:
                        aname = ((ath.get("athlete") or {}).get("displayName") or "").lower()
                        if pl_target and (pl_target in aname or aname in pl_target):
                            s_arr = ath.get("stats") or []
                            if c_idx < len(s_arr):
                                found_val = safe_float(str(s_arr[c_idx]).split("-")[0], None)
                            break
                    if found_val is not None: break
                if found_val is not None: break
            if found_val is not None:
                sv["actual"] = found_val
                p_store[pid] = sv
                p["actual"] = found_val
                graded_new += 1

    hist_df = pd.read_csv(PROP_HIST_FILE) if os.path.exists(PROP_HIST_FILE) else pd.DataFrame()
    done_pids = set(hist_df["pid"].astype(str)) if (not hist_df.empty and "pid" in hist_df.columns) else set()
    pg_df = pd.read_csv(PROP_GAP_STATS_FILE) if os.path.exists(PROP_GAP_STATS_FILE) else pd.DataFrame()
    done_uids = set(pg_df["uid"].astype(str)) if (not pg_df.empty and "uid" in pg_df.columns) else set()
    new_h, new_pg, now_ct = [], [], datetime.now(CT)

    for p in props_list:
        pid = str(p.get("pid", ""))
        sv = p_store.get(pid, {})
        ov_b, ov_m = safe_int(sv.get("ov_b"), 50), safe_int(sv.get("ov_m"), 50)
        diff = ov_m - ov_b
        gap, side = abs(diff), ("OVER" if diff > 0 else ("UNDER" if diff < 0 else "EVEN"))
        line_val = safe_float(sv.get("line"), safe_float(p.get("line"), 0.5))
        act_v = sv.get("actual") if sv.get("actual") is not None else p.get("actual")
        if act_v is None or side == "EVEN": continue
        act = safe_float(act_v, 0.0)
        res = "➖ PUSH" if act == line_val else ("✅ WON" if ((side == "OVER" and act > line_val) or (side == "UNDER" and act < line_val)) else "❌ LOST")
        pick_lbl = f"{p.get('player')} {'Over' if side == 'OVER' else 'Under'} {line_val} {p.get('stat')}"
        if pid not in done_pids:
            done_pids.add(pid)
            new_h.append({"pid": pid, "date": now_ct.strftime("%Y-%m-%d"), "league": p.get("league", ""), "matchup": p.get("matchup", ""), "pick": pick_lbl, "actual": act, "gap": f"{gap}% ({side.title()})", "result": res})
        uid = f"PROP_{pid}"
        if uid not in done_uids and res != "➖ PUSH":
            done_uids.add(uid)
            new_pg.append({"uid": uid, "date": now_ct.strftime("%Y-%m-%d"), "league": p.get("league", ""), "matchup": p.get("matchup", ""), "stat": p.get("stat", ""), "gap_number": int(gap), "pick": pick_lbl, "result": res})

    if graded_new > 0:
        json.dump(p_store, open(PROP_SP_FILE, "w"))
    if new_h:
        pd.concat([hist_df, pd.DataFrame(new_h)], ignore_index=True).to_csv(PROP_HIST_FILE, index=False)
    if new_pg:
        pd.concat([pg_df, pd.DataFrame(new_pg)], ignore_index=True).to_csv(PROP_GAP_STATS_FILE, index=False)
    return graded_new

with t_props:
    pc1, pc2 = st.columns([3, 1])
    with pc1: st.subheader("🎯 Live Player Props (Handle Left • Bets Right)")
    with pc2:
        if st.button("🎯 Scan Live Props", use_container_width=True, type="primary"):
            with st.spinner("Scanning live player props..."):
                st.session_state["props_data"] = scan_player_props(all_g)
            st.rerun()

    p_payload = st.session_state.get("props_data") or (json.load(open(PROPS_FILE)) if os.path.exists(PROPS_FILE) else {"props": []})
    p_store = json.load(open(PROP_SP_FILE)) if os.path.exists(PROP_SP_FILE) else {}
    all_props = p_payload.get("props", [])

    pt1, pt2 = st.columns(2)
    with pt1: only_top_props = st.toggle("🔥 Top Prop Plays Only (8%+ Gap)", value=False)
    with pt2: auto_prop_grade = st.toggle("🤖 Auto-Grade Props From ESPN Box Scores", value=True)
    sync_and_grade_props(all_props, p_store, auto_espn=auto_prop_grade)

    for idx_p, p in enumerate([x for x in all_props if (lg_filter == "ALL" or x.get("league") == lg_filter)]):
        pid = str(p.get("pid", idx_p))
        sv = p_store.get(pid, {})
        ov_b, ov_m = safe_int(sv.get("ov_b"), 50), safe_int(sv.get("ov_m"), 50)
        c_line, o_line = safe_float(sv.get("line"), safe_float(p.get("line"), 0.5)), safe_float(p.get("open_line"), 0.5)
        ov_od, un_od = safe_int(sv.get("over_odds"), safe_int(p.get("over_odds"), -110)), safe_int(sv.get("under_odds"), safe_int(p.get("under_odds"), -110))
        diff, gap = ov_m - ov_b, abs(ov_m - ov_b)
        lean_side = "Over" if diff >= 0 else "Under"
        nv_ov, nv_un = remove_vig_probs(ov_od, un_od)
        hit_p = round(min(91.0, (nv_ov if lean_side == "Over" else nv_un) + gap * 0.60), 1)
        verd = "STRONG PLAY" if gap >= 15 else ("LEAN" if gap >= 8 else "PASS")
        if only_top_props and verd == "PASS": continue
        v_col = "#34D399" if verd == "STRONG PLAY" else ("#38BDF8" if verd == "LEAN" else "#94A3B8")
        gap_tag = f"🔥 {gap}% GAP → {lean_side}" if gap >= 15 else (f"⚡ {gap}% Lean → {lean_side}" if gap >= 8 else f"{gap}% Gap")
        st.markdown(f"<div class='card' style='display:flex;justify-content:space-between;align-items:center;gap:14px;flex-wrap:wrap;'><div style='flex:1.2;min-width:240px;'><b>{p.get('league','')} • {p.get('matchup','')}</b> | <span style='color:{v_col};font-weight:700;'>{verd} • {lean_side} {c_line} ({hit_p}%)</span><br><span style='font-size:1.05rem;font-weight:700;'>{p.get('player','')} — {p.get('stat','')}</span><br><span style='font-size:0.82rem;color:#38BDF8;'>Line: Open {o_line} → {c_line} | Over {ov_od:+d} / Under {un_od:+d} (No-Vig: {nv_ov}%/{nv_un}%)</span></div><div style='flex:1;min-width:240px;background:#0B111E;padding:8px 12px;border-radius:10px;border:1px solid #1E293B;font-size:0.8rem;'><b>Splits:</b> Over {ov_m}% Handle / {ov_b}% Bets • Under {100-ov_m}% Handle / {100-ov_b}% Bets<br><span style='color:#FBBF24;font-weight:700;'>{gap_tag}</span></div></div>", unsafe_allow_html=True)

    if os.path.exists(PROP_GAP_STATS_FILE):
        pgdf = pd.read_csv(PROP_GAP_STATS_FILE)
        if not pgdf.empty and "gap_number" in pgdf.columns:
            st.subheader("🎯 Player Prop Individual Gap Win/Loss Record (Separate From Games)")
            p_rows = [{"Prop Gap %": f"{int(gv)}%", "Plays": len(grp), "Wins": int((grp["result"] == "✅ WON").sum()), "Losses": int((grp["result"] == "❌ LOST").sum()), "Win Rate %": f"{round(int((grp['result'] == '✅ WON').sum()) / max(1, int((grp['result'] == '✅ WON').sum()) + int((grp['result'] == '❌ LOST').sum())) * 100.0, 1)}%"} for gv, grp in pgdf.groupby("gap_number")]
            st.dataframe(pd.DataFrame(p_rows).sort_values(by="Prop Gap %", key=lambda s: s.str.rstrip("%").astype(int), ascending=False), use_container_width=True, hide_index=True)

PART3B2_DONE = True

with t_parlay:
    st.subheader("🎰 2–3 Leg Parlay Builder")
    auto_parlay_on = st.toggle("🤖 Auto-Pick Parlay Legs From Top Model Plays (Turn OFF for Manual Entry)", value=True)
    if auto_parlay_on:
        candidates = []
        for idx_g, g in enumerate(all_g):
            if g.get("state") == "post":
                continue
            gid = str(g.get("id", idx_g))
            mkey = f"{g.get('away','').lower()}|{g.get('home','').lower()}"
            sv = sp_data.get(gid) or sp_data.get(mkey) or {}
            _, best_pick, dyn_verd, dyn_prob, _, _, _, _, _, _ = evaluate_game_pick(g, sv)
            if dyn_verd in ("STRONG PLAY", "LEAN"):
                c_mla = safe_int(sv.get("cur_mla"), safe_int(g.get("ml_away"), -110))
                c_mlh = safe_int(sv.get("cur_mlh"), safe_int(g.get("ml_home"), -110))
                est_od = c_mla if g["away"] in best_pick else (c_mlh if g["home"] in best_pick else -110)
                candidates.append((f"[{g['league']}] {dyn_verd}: {best_pick} ({dyn_prob}%)", est_od, dyn_prob))
        if len(candidates) >= 2:
            n_legs = st.radio("Auto-Parlay Legs", [2, 3], horizontal=True)
            labels = [c[0] for c in candidates]
            comb_prob, dec_mult = 1.0, 1.0
            for i in range(n_legs):
                sel_i = st.selectbox(f"Leg {i+1}", range(len(candidates)), index=min(i, len(candidates)-1), format_func=lambda k: labels[k], key=f"ap_{i}")
                _, od_val, hp_val = candidates[sel_i]
                comb_prob *= (hp_val / 100.0)
                dec_mult *= (1 + abs(od_val)/100.0) if od_val > 0 else (1 + 100.0/max(1, abs(od_val)))
            am_payout = round((dec_mult - 1) * 100) if dec_mult >= 2.0 else round(-100 / max(0.01, (dec_mult - 1)))
            st.success(f"🎯 Combined Vig-Free Hit Prob: **{round(comb_prob * 100, 1)}%** | Est. Payout: **{am_payout:+d}**")
        else:
            st.info("Need at least 2 active STRONG PLAY or LEAN games—paste splits or toggle OFF for manual entry.")
    else:
        legs = st.radio("Manual Legs", [2, 3], horizontal=True)
        prob = 1.0
        for i in range(1, legs + 1):
            ca, cb = st.columns([2, 1])
            with ca: st.text_input(f"Leg {i}", key=f"mp_t_{i}")
            with cb:
                o = st.number_input(f"Odds {i}", value=-110, step=5, key=f"mp_o_{i}")
                prob *= raw_implied_prob(o)
        st.success(f"🎯 Combined Hit Probability: **{round(prob * 100, 1)}%**")

with t_track:
    st.subheader("🎯 Individual Gap Number Win/Loss Record (1%, 2%, 3%+)")
    if os.path.exists(GAP_STATS_FILE):
        gdf = pd.read_csv(GAP_STATS_FILE)
        if not gdf.empty and "gap_number" in gdf.columns:
            s_rows = []
            for gv, grp in gdf.groupby("gap_number"):
                w, l, p = int((grp["result"] == "✅ WON").sum()), int((grp["result"] == "❌ LOST").sum()), int((grp["result"] == "➖ PUSH").sum())
                wp = round((w / (w + l)) * 100.0, 1) if (w + l) > 0 else 0.0
                s_rows.append({"Gap %": f"{int(gv)}%", "Plays": len(grp), "Wins": w, "Losses": l, "Pushes": p, "Win Rate %": f"{wp}%"})
            sdf = pd.DataFrame(s_rows).sort_values(by="Gap %", key=lambda s: s.str.rstrip("%").astype(int), ascending=False)
            st.dataframe(sdf, use_container_width=True, hide_index=True)
            st.download_button("📥 Export Individual Gap Record (CSV)", sdf.to_csv(index=False), "Individual_Gap_Win_Record.csv", "text/csv")
    else:
        st.info("Finished games with Handle vs. Bets gaps log their exact 1%, 2%, 3%+ Win/Loss records here.")

    st.divider()
    st.subheader("🔮 Predicted vs. Actual Final Score & Quarter/Period/Inning Comparison")
    if os.path.exists(PRED_COMPARE_FILE):
        cdf = pd.read_csv(PRED_COMPARE_FILE)
        if not cdf.empty:
            avg_err = round(float(cdf["total_diff_err"].mean()), 1) if "total_diff_err" in cdf.columns else 0.0
            cm1, cm2 = st.columns(2)
            cm1.metric("Games Compared", len(cdf)); cm2.metric("Avg Total Error", f"±{avg_err}")
            st.dataframe(cdf, use_container_width=True, hide_index=True)

    st.divider()
    st.subheader("🏆 Auto-Saved Final Scores & Overall Record")
    if os.path.exists(HISTORY_FILE):
        hdf = pd.read_csv(HISTORY_FILE)
        wins, losses = int((hdf["result"] == "✅ WON").sum()), int((hdf["result"] == "❌ LOST").sum())
        win_pct = round((wins / (wins + losses)) * 100.0, 1) if (wins + losses) > 0 else 0.0
        m1, m2, m3 = st.columns(3)
        m1.metric("Final Games Saved", len(hdf)); m2.metric("Record (W-L)", f"{wins}-{losses}"); m3.metric("Win Rate %", f"{win_pct}%")
        st.dataframe(hdf, use_container_width=True)
        st.download_button("📥 Export Final Results History (CSV)", hdf.to_csv(index=False), "Final_Results_History.csv", "text/csv")

with t_ai:
    st.subheader("🤖 Structured AI Edge Context & Analyst")
    ai_ctx = build_ai_edge_context(all_g, sp_data)
    st.text_area("Structured Statistical Edges (Ready for Gemini / OpenAI)", value=ai_ctx, height=220)
    gem_key = st.secrets.get("GEMINI_API_KEY", "").strip() if hasattr(st, "secrets") else ""
    if gem_key and st.button("✨ Analyze Top Statistical Edges With Gemini", type="primary"):
        try:
            url = f"https://googleapis.com{gem_key}"
            prompt = f"Analyze these vig-free probabilities, sharp money gaps (Handle% minus Bets%), and historical gap win rates. Rank the top 3 plays with concise statistical rationale:\n{ai_ctx}"
            resp = requests.post(url, json={"contents": [{"parts": [{"text": prompt}]}]}, timeout=15)
            if resp.status_code == 200:
                st.markdown(resp.json()["candidates"][0]["content"]["parts"][0]["text"])
            else:
                st.warning(f"Gemini API returned status {resp.status_code}.")
        except Exception as ex:
            st.warning(f"AI request error: {ex}")

PART3C1_DONE = True

CITY_ALIASES = {
    "was": "washington", "cha": "charlotte", "lal": "los angeles lakers", "lac": "los angeles clippers",
    "nyk": "new york knicks", "bkn": "brooklyn", "gsw": "golden state", "sas": "san antonio",
    "nop": "new orleans", "okc": "oklahoma city", "phx": "phoenix", "por": "portland",
    "uta": "utah", "min": "minnesota", "den": "denver", "dal": "dallas", "hou": "houston",
    "mem": "memphis", "sac": "sacramento", "ind": "indiana", "mil": "milwaukee", "cle": "cleveland",
    "det": "detroit", "chi": "chicago", "atl": "atlanta", "mia": "miami", "orl": "orlando",
    "phi": "philadelphia", "bos": "boston", "tor": "toronto", "tb": "tampa bay", "gb": "green bay",
    "kc": "kansas city", "sf": "san francisco", "lv": "las vegas", "ne": "new england",
    "no": "new orleans", "nyg": "new york giants", "nyj": "new york jets", "lar": "los angeles rams",
    "sd": "san diego", "stl": "st. louis", "njd": "new jersey", "nyi": "new york islanders",
    "nyr": "new york rangers", "cbj": "columbus", "vgk": "vegas", "wpg": "winnipeg", "cgy": "calgary",
    "edm": "edmonton", "van": "vancouver", "mtl": "montreal", "ott": "ottawa", "fla": "florida",
    "car": "carolina", "pit": "pittsburgh", "nsh": "nashville", "ari": "arizona", "col": "colorado",
    "sea": "seattle", "ana": "anaheim", "sjs": "san jose", "buf": "buffalo",
}

def smart_match_team(raw_name, games_list):
    tk = re.sub(r"^(Moneyline|Spread|Puck Line|Point Spread|Run Line|Total|Selection|Odds|Handle|Bets|Gap)\s+", "", raw_name.strip(), flags=re.I).strip().lower().replace("’", "'")
    if len(tk) < 3:
        return None
    parts = tk.split()
    if parts[0] in CITY_ALIASES:
        tk = f"{CITY_ALIASES[parts[0]]} {' '.join(parts[1:])}".strip()
    tk_last = tk.split()[-1]
    ordered = sorted(enumerate(games_list), key=lambda x: 0 if (lg_filter != "ALL" and x[1].get("league") == lg_filter) else 1)

    for idx, gm in ordered:
        aw = gm.get("away", "").lower().replace("’", "'")
        hm = gm.get("home", "").lower().replace("’", "'")
        if tk in aw or aw in tk:
            return str(gm.get("id", idx)), True
        if tk in hm or hm in tk:
            return str(gm.get("id", idx)), False
    for idx, gm in ordered:
        aw = gm.get("away", "").lower().replace("’", "'")
        hm = gm.get("home", "").lower().replace("’", "'")
        if aw and len(tk_last) >= 4 and tk_last == aw.split()[-1]:
            return str(gm.get("id", idx)), True
        if hm and len(tk_last) >= 4 and tk_last == hm.split()[-1]:
            return str(gm.get("id", idx)), False
    return None

def parse_cleatz_and_tables(raw_text, games_list, store):
    updated_ids = set()
    norm_txt = raw_text.replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-")
    lines = [ln.strip() for ln in norm_txt.splitlines() if ln.strip()]
    rows, cur_row = [], []
    headers = {"moneyline", "spread", "total", "puck line", "point spread", "run line", "selection", "odds", "handle", "bets", "gap"}
    for ln in lines:
        low = ln.lower()
        if low in headers:
            if cur_row: rows.append(" ".join(cur_row)); cur_row = []
            continue
        is_new = low.startswith(("over ", "under ")) or (bool(re.match(r"^[A-Z][a-zA-Z0-9\.'’&\-\s]{2,}", ln)) and not low.startswith(("source odds", "bet %", "handle %")))
        if is_new and cur_row:
            rows.append(" ".join(cur_row)); cur_row = [ln]
        else:
            cur_row.append(ln)
    if cur_row: rows.append(" ".join(cur_row))

    last_gid = None
    for r_str in rows:
        tm = re.match(r"^Over\s+(\d{1,3}(?:\.5)?)\s+(?:[+-]\d{3,4}\s+)?(\d{1,3})%\s+(\d{1,3})%", r_str, flags=re.I)
        if tm and last_gid:
            cur = store.get(last_gid, {"sp_b": 50, "sp_m": 50, "tot_b": 50, "tot_m": 50, "ml_b": 50, "ml_m": 50})
            cur["cur_tot"], cur["tot_b"], cur["tot_m"] = safe_float(tm.group(1)), safe_int(tm.group(3), 50), safe_int(tm.group(2), 50)
            store[last_gid] = cur; updated_ids.add(last_gid); continue

        um = re.match(r"^Under\s+(\d{1,3}(?:\.5)?)\s+(?:[+-]\d{3,4}\s+)?(\d{1,3})%\s+(\d{1,3})%", r_str, flags=re.I)
        if um and last_gid:
            cur = store.get(last_gid, {"sp_b": 50, "sp_m": 50, "tot_b": 50, "tot_m": 50, "ml_b": 50, "ml_m": 50})
            cur["cur_tot"], cur["tot_b"], cur["tot_m"] = safe_float(um.group(1)), 100 - safe_int(um.group(3), 50), 100 - safe_int(um.group(2), 50)
            store[last_gid] = cur; updated_ids.add(last_gid); continue

        rm = re.match(r"^([A-Z][a-zA-Z0-9\.'’&\-\s]{2,34}?)\s+(?:([+-]\d{1,2}(?:\.5)?)\s+)?(?:([+-]\d{3,4})\s+)?(\d{1,3})%\s+(\d{1,3})%", r_str)
        if not rm: continue
        res = smart_match_team(rm.group(1), games_list)
        if not res: continue
        gid, is_aw = res; last_gid = gid
        sp_str, odds_str, han_pct, bet_pct = rm.group(2), rm.group(3), safe_int(rm.group(4), 50), safe_int(rm.group(5), 50)
        cur = store.get(gid, {"sp_b": 50, "sp_m": 50, "tot_b": 50, "tot_m": 50, "ml_b": 50, "ml_m": 50})
        if sp_str:
            sp_num = safe_float(sp_str)
            cur["cur_sp"] = -sp_num if is_aw else sp_num
            cur["sp_b"] = bet_pct if is_aw else (100 - bet_pct)
            cur["sp_m"] = han_pct if is_aw else (100 - han_pct)
        elif odds_str:
            ov = safe_int(odds_str, -110)
            if is_aw: cur["cur_mla"], cur["ml_b"], cur["ml_m"] = ov, bet_pct, han_pct
            else: cur["cur_mlh"], cur["ml_b"], cur["ml_m"] = ov, 100 - bet_pct, 100 - han_pct
        else:
            cur["ml_b"] = bet_pct if is_aw else (100 - bet_pct)
            cur["ml_m"] = han_pct if is_aw else (100 - han_pct)
        store[gid] = cur; updated_ids.add(gid)
    return len(updated_ids)

PART3C2A_DONE = True

st.divider()
st.subheader("📊 Money Splits & Odds Updater (Handle Left • Bets Right)")
with st.expander("📋 Quick-Paste Cleatz / VSiN / DraftKings Splits", expanded=True):
    raw_txt = st.text_area("Paste splits text here:", height=110)
    if st.button("⚡ Apply Pasted Splits & Odds", use_container_width=True, type="primary") and raw_txt.strip():
        cnt = parse_cleatz_and_tables(raw_txt, all_g, sp_data)
        sync_all_records(all_g, sp_data)
        json.dump(sp_data, open(SP_FILE, "w"))
        st.success(f"Updated splits & odds for {cnt} game(s)!") if cnt > 0 else st.warning("No matching game found—click ⚡ Scan Now first.")
        st.rerun()

with st.expander("🚀 One-Click Back-Fill Past Games Into Final Results History"):
    bf_days = st.slider("Days Back to Load", min_value=1, max_value=30, value=14)
    if st.button("🚀 Load Past Games Into Final Results History Now", use_container_width=True):
        now_ct, dot, host = datetime.now(CT), chr(46), f"https://site{chr(46)}api{chr(46)}espn{chr(46)}com"
        existing = pd.read_csv(HISTORY_FILE) if os.path.exists(HISTORY_FILE) else pd.DataFrame()
        done_ids = set(existing["game_id"].astype(str)) if (not existing.empty and "game_id" in existing.columns) else set()
        new_rows = []
        for lg in ["NBA", "NFL", "NHL", "MLB", "NCAAB", "NCAAF"]:
            _, esp, elg = SPORT_MAP[lg]
            extra = "&groups=50" if lg in ("NCAAB", "NCAAF") else ""
            for d in range(-bf_days, 1):
                dt_obj = now_ct + timedelta(days=d)
                try:
                    r = requests.get(f"{host}/apis/site/v2/sports/{esp}/{elg}/scoreboard?dates={dt_obj.strftime('%Y%m%d')}&limit=500{extra}", timeout=8)
                    if r.status_code != 200: continue
                    for e in r.json().get("events", []):
                        gid = str(e.get("id", ""))
                        if not gid or gid in done_ids or ((e.get("status") or {}).get("type") or {}).get("state") != "post": continue
                        comp = (e.get("competitions") or [{}])[0]; cs = comp.get("competitors") or []
                        if len(cs) < 2: continue
                        hc = next((c for c in cs if c.get("homeAway") == "home"), cs[0])
                        ac = next((c for c in cs if c.get("homeAway") == "away"), cs[1])
                        ht, at = (hc.get("team") or {}).get("displayName", "Home"), (ac.get("team") or {}).get("displayName", "Away")
                        a_sc, h_sc = safe_float(ac.get("score"), 0.0), safe_float(hc.get("score"), 0.0)
                        ls_txt = format_linescores(lg, ac.get("linescores") or [], hc.get("linescores") or [])
                        odds_obj = (comp.get("odds") or [{}])[0]
                        sv = sp_data.get(gid) or sp_data.get(f"{at.lower()}|{ht.lower()}") or {}
                        c_sp = safe_float(sv["cur_sp"]) if "cur_sp" in sv else safe_float(odds_obj.get("spread"), 0.0)
                        c_tot = safe_float(sv["cur_tot"]) if "cur_tot" in sv else safe_float(odds_obj.get("overUnder"), 0.0)
                        c_mlh = safe_int(sv["cur_mlh"]) if "cur_mlh" in sv else safe_int((odds_obj.get("homeTeamOdds") or {}).get("moneyLine"), -110)
                        c_mla = safe_int(sv["cur_mla"]) if "cur_mla" in sv else safe_int((odds_obj.get("awayTeamOdds") or {}).get("moneyLine"), -110)
                        g_obj = {"id": gid, "league": lg, "away": at, "home": ht, "state": "post", "a_score": a_sc, "h_score": h_sc, "current_spread": c_sp, "current_total": c_tot, "ml_away": c_mla, "ml_home": c_mlh, "linescore": ls_txt}
                        _, best_pick, dyn_verd, dyn_prob, grade, sp_diff, tot_diff, ml_diff, _, _ = evaluate_game_pick(g_obj, sv)
                        done_ids.add(gid)
                        new_rows.append({"game_id": gid, "date": dt_obj.strftime("%Y-%m-%d"), "league": lg, "matchup": f"{at} @ {ht}", "final_score": f"{int(a_sc)}-{int(h_sc)}", "line_score": ls_txt, "pick": best_pick, "verdict": dyn_verd, "result": grade, "spread_gap": f"{abs(sp_diff)}%", "total_gap": f"{abs(tot_diff)}%", "ml_gap": f"{abs(ml_diff)}%", "hit_prob": dyn_prob})
                except Exception:
                    pass
        if new_rows:
            pd.concat([existing, pd.DataFrame(new_rows)], ignore_index=True).to_csv(HISTORY_FILE, index=False)
            st.success(f"Loaded {len(new_rows)} completed games!"); st.rerun()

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
        "data/live_slate.json",
        "data/live_props.json",
        "data/model_tracker.csv",
        "data/final_results_history.csv",
        "data/individual_gap_results.csv",
        "data/predicted_vs_actual_scores.csv",
        "data/vsin_dk_cleatz_manual.json",
        "data/prop_splits.json",
        "data/prop_results_history.csv",
        "data/prop_individual_gap_results.csv",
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

    saved_cnt = 0
    last_err = ""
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
        payload = {
            "message": f"Sync {remote_path} ({datetime.now(CT).strftime('%b %d %I:%M %p CT')})",
            "content": b64_str,
        }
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

CLEAN_REBUILD_DONE = True
