import os, json, time, re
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

def american_to_prob(odds):
    o = float(odds or -110)
    return round((-o) / (-o + 100.0) * 100.0, 1) if o < 0 else round(100.0 / (o + 100.0) * 100.0, 1)

def fetch_espn(sp, lg):
    evs, seen, now = [], set(), datetime.now(CT)
    dot = chr(46)
    host = f"https://site{dot}api{dot}espn{dot}com"
    extra = "&groups=50" if lg in ("mens-college-basketball", "college-football") else ""
    for d in range(-7, 3):
        ds = (now + timedelta(days=d)).strftime("%Y%m%d")
        try:
            r = requests.get(f"{host}/apis/site/v2/sports/{sp}/{lg}/scoreboard?dates={ds}&limit=500{extra}", timeout=7)
            if r.status_code == 200:
                for e in r.json().get("events", []):
                    if e.get("id") and e["id"] not in seen:
                        seen.add(e["id"]); evs.append(e)
        except Exception:
            pass
    return evs

def format_linescores(lg, a_ls, h_ls):
    if not a_ls and not h_ls:
        return ""
    n = max(len(a_ls), len(h_ls))
    if lg == "MLB":
        a_str = "-".join(str(int(float(x.get("value", 0)))) for x in a_ls)
        h_str = "-".join(str(int(float(x.get("value", 0)))) for x in h_ls)
        return f"Innings: Away [{a_str}] vs Home [{h_str}]"
    prefix = "P" if lg == "NHL" else ("H" if lg == "NCAAB" else "Q")
    parts = []
    for i in range(n):
        av = int(float(a_ls[i].get("value", 0))) if i < len(a_ls) else 0
        hv = int(float(h_ls[i].get("value", 0))) if i < len(h_ls) else 0
        lbl = f"OT{i - 3}" if (lg in ("NFL", "NBA", "NCAAF") and i >= 4) else (f"OT{i - 2}" if (lg == "NHL" and i >= 3) else f"{prefix}{i + 1}")
        parts.append(f"{lbl}: {av}-{hv}")
    return " | ".join(parts)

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

PART1_DONE = True

def grade_single_market(mkt_type, side_key, a_sc, h_sc, c_sp, c_tot):
    if side_key == "EVEN":
        return "SKIP"
    if mkt_type == "SPREAD":
        margin = (h_sc + c_sp) - a_sc
        if margin == 0: return "➖ PUSH"
        return "✅ WON" if ((side_key == "HOME" and margin > 0) or (side_key == "AWAY" and margin < 0)) else "❌ LOST"
    if mkt_type == "TOTAL":
        tot_sc = a_sc + h_sc
        if tot_sc == c_tot: return "➖ PUSH"
        return "✅ WON" if ((side_key == "OVER" and tot_sc > c_tot) or (side_key == "UNDER" and tot_sc < c_tot)) else "❌ LOST"
    if a_sc == h_sc: return "➖ PUSH"
    return "✅ WON" if ((side_key == "HOME" and h_sc > a_sc) or (side_key == "AWAY" and a_sc > h_sc)) else "❌ LOST"

def evaluate_game_pick(g, sv):
    sb, sm = sv.get("sp_b", 50), sv.get("sp_m", 50)
    tb, tm = sv.get("tot_b", 50), sv.get("tot_m", 50)
    mb, mm = sv.get("ml_b", 50), sv.get("ml_m", 50)
    c_sp = float(sv["cur_sp"]) if "cur_sp" in sv else float(g.get("current_spread", 0))
    c_tot = float(sv["cur_tot"]) if "cur_tot" in sv else float(g.get("current_total", 0))
    c_mlh = int(sv["cur_mlh"]) if "cur_mlh" in sv else int(g.get("ml_home", -110))
    c_mla = int(sv["cur_mla"]) if "cur_mla" in sv else int(g.get("ml_away", -110))
    o_sp = float(g.get("open_spread", 0)) or c_sp
    o_tot = float(g.get("open_total", 0)) or c_tot

    sp_diff, tot_diff, ml_diff = sm - sb, tm - tb, mm - mb
    gaps = [
        (abs(sp_diff), "SPREAD", "AWAY" if sp_diff > 0 else "HOME", f"{g['away']} {-c_sp:+.1f}" if sp_diff > 0 else f"{g['home']} {c_sp:+.1f}"),
        (abs(tot_diff), "TOTAL", "OVER" if tot_diff > 0 else "UNDER", f"Over {c_tot}" if tot_diff > 0 else f"Under {c_tot}"),
        (abs(ml_diff), "ML", "AWAY" if ml_diff > 0 else "HOME", f"{g['away']} ML ({c_mla:+d})" if ml_diff > 0 else f"{g['home']} ML ({c_mlh:+d})"),
    ]
    max_gap, mkt_type, side_key, best_pick = max(gaps, key=lambda x: x[0])

    sp_move, tot_move = c_sp - o_sp, c_tot - o_tot
    if max_gap == 0:
        if abs(sp_move) >= abs(tot_move) and sp_move != 0:
            mkt_type, side_key = "SPREAD", ("HOME" if sp_move < 0 else "AWAY")
            best_pick = f"{g['home']} {c_sp:+.1f}" if sp_move < 0 else f"{g['away']} {-c_sp:+.1f}"
        elif tot_move != 0:
            mkt_type, side_key = "TOTAL", ("OVER" if tot_move > 0 else "UNDER")
            best_pick = f"Over {c_tot}" if tot_move > 0 else f"Under {c_tot}"
        else:
            mkt_type, side_key = "ML", ("HOME" if c_mlh < c_mla else "AWAY")
            best_pick = f"{g['home']} ML ({c_mlh:+d})" if c_mlh < c_mla else f"{g['away']} ML ({c_mla:+d})"

    fp = max(american_to_prob(c_mlh), american_to_prob(c_mla))
    move_boost = min(14.0, (abs(sp_move) * 3.0) + (abs(tot_move) * 2.0))
    dyn_prob = round(min(91.0, fp + move_boost + (max_gap * 0.65)), 1)
    dyn_verd = "STRONG PLAY" if (max_gap >= 15 or abs(sp_move) >= 2 or abs(tot_move) >= 3) else ("LEAN" if (max_gap >= 8 or abs(sp_move) >= 1 or fp >= 65) else "PASS")

    grade = "PENDING"
    if g.get("state") == "post":
        try:
            grade = grade_single_market(mkt_type, side_key, float(g.get("a_score", 0)), float(g.get("h_score", 0)), c_sp, c_tot)
        except Exception:
            grade = "FINAL"
    return max_gap, best_pick, dyn_verd, dyn_prob, grade, sp_diff, tot_diff, ml_diff

def project_game_scores(g, sv):
    lg = g.get("league", "")
    c_sp = float(sv["cur_sp"]) if "cur_sp" in sv else float(g.get("current_spread", 0))
    c_tot = float(sv["cur_tot"]) if "cur_tot" in sv else float(g.get("current_total", 0))
    if c_tot <= 0:
        defaults = {"NFL": 44.5, "NBA": 224.5, "NHL": 6.0, "MLB": 8.5, "NCAAF": 52.5, "NCAAB": 144.5}
        c_tot = defaults.get(lg, 0.0)
    if c_tot <= 0:
        return None
    sp_gap = (sv.get("sp_m", 50) - sv.get("sp_b", 50)) / 100.0
    tot_gap = (sv.get("tot_m", 50) - sv.get("tot_b", 50)) / 100.0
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

PART2_DONE = True

def save_final_games_history(games_list, store):
    existing = pd.read_csv(HISTORY_FILE) if os.path.exists(HISTORY_FILE) else pd.DataFrame()
    done_ids = set(existing["game_id"].astype(str)) if (not existing.empty and "game_id" in existing.columns) else set()
    gap_existing = pd.read_csv(GAP_STATS_FILE) if os.path.exists(GAP_STATS_FILE) else pd.DataFrame()
    done_gap_keys = set(gap_existing["uid"].astype(str)) if (not gap_existing.empty and "uid" in gap_existing.columns) else set()
    cmp_existing = pd.read_csv(PRED_COMPARE_FILE) if os.path.exists(PRED_COMPARE_FILE) else pd.DataFrame()
    done_cmp_ids = set(cmp_existing["game_id"].astype(str)) if (not cmp_existing.empty and "game_id" in cmp_existing.columns) else set()

    new_rows, new_gap_rows, new_cmp_rows = [], [], []
    now_ct = datetime.now(CT)
    for idx, g in enumerate(games_list):
        if g.get("state") != "post":
            continue
        gid = str(g.get("id", idx))
        sv = store.get(gid, {})
        c_sp = float(sv["cur_sp"]) if "cur_sp" in sv else float(g.get("current_spread", 0))
        c_tot = float(sv["cur_tot"]) if "cur_tot" in sv else float(g.get("current_total", 0))
        a_sc, h_sc = float(g.get("a_score", 0)), float(g.get("h_score", 0))
        max_gap, best_pick, dyn_verd, dyn_prob, grade, sp_diff, tot_diff, ml_diff = evaluate_game_pick(g, sv)

        sp_side = g["away"] if sp_diff > 0 else (g["home"] if sp_diff < 0 else "Even")
        tot_side = "Over" if tot_diff > 0 else ("Under" if tot_diff < 0 else "Even")
        ml_side = g["away"] if ml_diff > 0 else (g["home"] if ml_diff < 0 else "Even")

        if gid not in done_ids:
            new_rows.append({
                "game_id": gid, "date": now_ct.strftime("%Y-%m-%d"), "league": g["league"],
                "matchup": f"{g['away']} @ {g['home']}", "final_score": f"{int(a_sc)}-{int(h_sc)}",
                "line_score": g.get("linescore", ""), "pick": best_pick, "verdict": dyn_verd, "result": grade,
                "spread_gap": f"{abs(sp_diff)}% ({sp_side})", "total_gap": f"{abs(tot_diff)}% ({tot_side})",
                "ml_gap": f"{abs(ml_diff)}% ({ml_side})", "hit_prob": dyn_prob,
            })

        mkts = [
            ("SPREAD", abs(sp_diff), "AWAY" if sp_diff > 0 else ("HOME" if sp_diff < 0 else "EVEN"), f"{sp_side} {-c_sp:+.1f}" if sp_diff > 0 else f"{sp_side} {c_sp:+.1f}"),
            ("TOTAL", abs(tot_diff), "OVER" if tot_diff > 0 else ("UNDER" if tot_diff < 0 else "EVEN"), f"{tot_side} {c_tot}"),
            ("ML", abs(ml_diff), "AWAY" if ml_diff > 0 else ("HOME" if ml_diff < 0 else "EVEN"), f"{ml_side} ML"),
        ]
        for m_name, g_num, s_key, p_lbl in mkts:
            uid = f"{gid}_{m_name}"
            if uid in done_gap_keys or s_key == "EVEN":
                continue
            m_res = grade_single_market(m_name, s_key, a_sc, h_sc, c_sp, c_tot)
            if m_res != "SKIP":
                new_gap_rows.append({
                    "uid": uid, "date": now_ct.strftime("%Y-%m-%d"), "league": g["league"],
                    "matchup": f"{g['away']} @ {g['home']}", "market": m_name,
                    "gap_number": int(g_num), "pick": p_lbl, "result": m_res,
                })

        if gid not in done_cmp_ids:
            proj = project_game_scores(g, sv)
            if proj:
                act_tot = a_sc + h_sc
                new_cmp_rows.append({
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

    if new_rows:
        pd.concat([existing, pd.DataFrame(new_rows)], ignore_index=True).to_csv(HISTORY_FILE, index=False)
    if new_gap_rows:
        pd.concat([gap_existing, pd.DataFrame(new_gap_rows)], ignore_index=True).to_csv(GAP_STATS_FILE, index=False)
    if new_cmp_rows:
        pd.concat([cmp_existing, pd.DataFrame(new_cmp_rows)], ignore_index=True).to_csv(PRED_COMPARE_FILE, index=False)

def run_scan():
    key = st.secrets.get("ODDS_API_KEY", "").strip() if hasattr(st, "secrets") else ""
    now = datetime.now(CT)
    prev = {g.get("id", ""): g for g in (json.load(open(SLATE_FILE)).get("games", []) if os.path.exists(SLATE_FILE) else [])}
    dot = chr(46)
    games, host = [], f"https://api{dot}the-odds-api{dot}com"
    for lg, (okey, esp, elg) in SPORT_MAP.items():
        eevs = fetch_espn(esp, elg)
        lmap = parse_espn_live_map(lg, eevs)
        revs = []
        if key:
            try:
                r = requests.get(f"{host}/v4/sports/{okey}/odds", params={"apiKey": key, "regions": "us", "markets": "h2h" if lg=="GOLF" else "h2h,spreads,totals", "oddsFormat": "american"}, timeout=8)
                if r.status_code == 200: revs = r.json()
            except Exception:
                pass
        if not revs:
            for e in eevs:
                comp = (e.get("competitions") or [{}])[0]
                cs = comp.get("competitors") or []
                odds_obj = (comp.get("odds") or [{}])[0]
                sp_val = float(odds_obj.get("spread") or 0.0)
                tot_val = float(odds_obj.get("overUnder") or 0.0)
                ml_h = int((odds_obj.get("homeTeamOdds") or {}).get("moneyLine") or -110)
                ml_a = int((odds_obj.get("awayTeamOdds") or {}).get("moneyLine") or -110)
                if lg == "GOLF":
                    revs.append({"id": e.get("id"), "home_team": e.get("name", "PGA Tour"), "away_team": "PGA Tour", "commence_time": e.get("date", ""), "bookmakers": [{"markets": [{"key": "h2h", "outcomes": [{"name": "PGA Tour", "price": ml_h if ml_h != -110 else 650}]}]}]})
                elif len(cs) >= 2:
                    hc = next((c for c in cs if c.get("homeAway")=="home"), cs[0])
                    ac = next((c for c in cs if c.get("homeAway")=="away"), cs[1])
                    ht = (hc.get("team") or hc.get("athlete") or {}).get("displayName", "Home")
                    at = (ac.get("team") or ac.get("athlete") or {}).get("displayName", "Away")
                    mkts = [
                        {"key": "h2h", "outcomes": [{"name": ht, "price": ml_h}, {"name": at, "price": ml_a}]},
                        {"key": "spreads", "outcomes": [{"name": ht, "point": sp_val}]},
                        {"key": "totals", "outcomes": [{"name": "Over", "point": tot_val}]},
                    ]
                    revs.append({"id": e.get("id"), "home_team": ht, "away_team": at, "commence_time": e.get("date", ""), "bookmakers": [{"markets": mkts}]})
        for ev in revs:
            gid = str(ev.get("id", f"{lg}_{ev.get('home_team','')}"))
            home, away = ev.get("home_team") or "Home", ev.get("away_team") or "Away"
            sp, tot, mlh, mla = 0.0, 0.0, -110, -110
            for m in ((ev.get("bookmakers") or [{}])[0].get("markets") or []):
                if m.get("key") == "h2h":
                    for o in m.get("outcomes") or []:
                        if o.get("name") == home or lg == "GOLF": mlh = int(o.get("price", -110))
                        elif o.get("name") == away: mla = int(o.get("price", -110))
                elif m.get("key") == "spreads":
                    for o in m.get("outcomes") or []:
                        if o.get("name") == home: sp = float(o.get("point", 0.0))
                elif m.get("key") == "totals":
                    for o in m.get("outcomes") or []:
                        if o.get("name") == "Over": tot = float(o.get("point", 0.0))
            old = prev.get(gid, {})
            osp, otot = old.get("open_spread", sp), old.get("open_total", tot)
            fp = max(american_to_prob(mlh), american_to_prob(mla))
            move_boost = min(14.0, (abs(sp - osp) * 3.0) + (abs(tot - otot) * 2.0))
            verd = "STRONG PLAY" if (abs(sp-osp)>=2 or abs(tot-otot)>=3) else ("LEAN" if (abs(sp-osp)>=1 or fp>=65) else "PASS")
            st_str = "Upcoming"
            try:
                st_str = datetime.fromisoformat(ev["commence_time"].replace("Z","+00:00")).astimezone(CT).strftime("%a %I:%M %p CT")
            except Exception:
                pass
            linfo = lmap.get(gid) or lmap.get(f"{away.lower()}|{home.lower()}") or {}
            games.append({
                "id": gid, "league": lg, "home": home, "away": away, "start_ct": st_str,
                "open_spread": osp, "current_spread": sp, "open_total": otot, "current_total": tot,
                "ml_home": mlh, "ml_away": mla, "verdict": verd, "hit_prob": round(min(88.0, fp + move_boost), 1),
                "state": linfo.get("state", "pre"), "clock": linfo.get("detail", ""),
                "h_score": linfo.get("h_score", "0"), "a_score": linfo.get("a_score", "0"),
                "h_rec": linfo.get("h_rec", ""), "a_rec": linfo.get("a_rec", ""),
                "linescore": linfo.get("linescore", ""),
            })
    payload = {"updated_ct": now.strftime("%b %d • %I:%M %p CT"), "scanned_ts": time.time(), "games": games}
    json.dump(payload, open(SLATE_FILE, "w"))
    store = json.load(open(SP_FILE)) if os.path.exists(SP_FILE) else {}
    save_final_games_history(games, store)
    return payload

PART3_DONE = True

st.markdown("<style>.stApp{background:#0B0F19;color:#F1F5F9;}.card{background:#131A2A;border:1px solid #1E293B;border-radius:12px;padding:12px;margin-bottom:8px;}</style>", unsafe_allow_html=True)

saved = st.session_state.get("slate") or (json.load(open(SLATE_FILE)) if os.path.exists(SLATE_FILE) else {})
if not saved.get("games") or (time.time() - saved.get("scanned_ts", 0)) >= 900:
    with st.spinner("Auto-scanning live slate (15-min refresh)..."):
        st.session_state["slate"] = run_scan()
else:
    st.session_state["slate"] = saved

slate = st.session_state["slate"]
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
t_games, t_props, t_parlay, t_track = st.tabs(["⚡ Games", "🎯 Props", "🎰 Parlays", "📊 Tracker"])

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

    manual_sp = json.load(open(SP_FILE)) if os.path.exists(SP_FILE) else {}
    g_list = [g for g in slate.get("games", []) if (lg_filter == "ALL" or g["league"] == lg_filter)]
    for idx_g, g in enumerate(g_list):
        gid = str(g.get("id", idx_g))
        state = g.get("state", "pre")
        if only_live and state != "in": continue
        sv = manual_sp.get(gid, {})
        sb, sm = sv.get("sp_b", 50), sv.get("sp_m", 50)
        tb, tm = sv.get("tot_b", 50), sv.get("tot_m", 50)
        mb, mm = sv.get("ml_b", 50), sv.get("ml_m", 50)
        c_sp = float(sv["cur_sp"]) if "cur_sp" in sv else float(g["current_spread"])
        c_tot = float(sv["cur_tot"]) if "cur_tot" in sv else float(g["current_total"])
        c_mlh = int(sv["cur_mlh"]) if "cur_mlh" in sv else int(g["ml_home"])
        c_mla = int(sv["cur_mla"]) if "cur_mla" in sv else int(g["ml_away"])
        o_sp = float(g["open_spread"]) if float(g["open_spread"]) != 0 else c_sp
        o_tot = float(g["open_total"]) if float(g["open_total"]) != 0 else c_tot

        max_gap, best_pick, dyn_verd, dyn_prob, grade, _, _, _ = evaluate_game_pick(g, sv)
        if only_top and dyn_verd not in ("STRONG PLAY", "LEAN"): continue

        v_color = "#34D399" if dyn_verd == "STRONG PLAY" else ("#38BDF8" if dyn_verd == "LEAN" else "#94A3B8")
        res_tag = f" [{grade}]" if grade not in ("PENDING", "FINAL") else ""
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
            right_html = "<div style='color:#94A3B8;font-size:0.8rem;'>⛳ Outright & H2H Active</div>"
        elif g["league"] in ("UFC", "TENNIS"):
            line_txt = f"ML: {g['away']} ({c_mla:+d}) vs {g['home']} ({c_mlh:+d}) • O/U: {c_tot}"
            right_html = fmt_mkt("ML", mb, mm, g["away"], g["home"])
        else:
            line_txt = f"Spread: Open {o_sp} → {c_sp} | O/U: {o_tot} → {c_tot} | ML: {g['away'][:3].upper()} {c_mla:+d} / {g['home'][:3].upper()} {c_mlh:+d}"
            right_html = f"<div style='font-size:0.78rem;line-height:1.55;'>{fmt_mkt('Spread', sb, sm, g['away'], g['home'])}{fmt_mkt('Total', tb, tm, 'Over', 'Under')}{fmt_mkt('ML', mb, mm, g['away'], g['home'])}</div>"

        st.markdown(f"<div class='card' style='display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap;'><div style='flex:1.2;min-width:250px;'>{status_badge} | <span style='color:{v_color};font-weight:700;'>{verd_badge}</span><br><span style='font-size:1.08rem;font-weight:700;'>{matchup_line}</span><br><span style='font-size:0.83rem;color:#38BDF8;'>{line_txt}</span></div><div style='flex:1.2;min-width:270px;background:#0B111E;padding:8px 12px;border-radius:10px;border:1px solid #1E293B;'>{right_html}</div></div>", unsafe_allow_html=True)

PART4_DONE = True

with t_games:
    with st.expander("🔮 Model Score Projections (Final Score + Quarter / Period / Inning Breakdown)", expanded=False):
        proj_games = [g for g in g_list if g["league"] in ("NFL", "NBA", "NHL", "MLB", "NCAAF", "NCAAB")]
        for idx_p, g in enumerate(proj_games[:35]):
            gid = str(g.get("id", idx_p))
            sv = manual_sp.get(gid, {})
            proj = project_game_scores(g, sv)
            if not proj: continue
            _, best_pick, dyn_verd, dyn_prob, _, _, _, _ = evaluate_game_pick(g, sv)
            act_ls = f"<br><span style='color:#34D399;'>✅ Actual: {g.get('a_score','0')}-{g.get('h_score','0')} | {g.get('linescore','')}</span>" if g.get("state") in ("in", "post") else ""
            st.markdown(f"<div class='card' style='padding:10px 12px;margin-bottom:6px;'><b>{g['league']} • {g['away']} vs {g['home']}</b> | <span style='color:#38BDF8;font-weight:700;'>{dyn_verd}: {best_pick} ({dyn_prob}%)</span><br><span style='color:#FBBF24;font-size:0.86rem;font-weight:600;'>{proj['summary']}</span>{act_ls}</div>", unsafe_allow_html=True)

def sync_gaps_to_tracker(games_list, store):
    if not games_list: return
    now_ct = datetime.now(CT)
    rows = []
    for idx, g in enumerate(games_list):
        gid = str(g.get("id", idx))
        sv = store.get(gid, {})
        max_gap, best_pick, dyn_verd, dyn_prob, grade, sp_diff, tot_diff, ml_diff = evaluate_game_pick(g, sv)
        sp_side = g["away"] if sp_diff > 0 else (g["home"] if sp_diff < 0 else "Even")
        tot_side = "Over" if tot_diff > 0 else ("Under" if tot_diff < 0 else "Even")
        ml_side = g["away"] if ml_diff > 0 else (g["home"] if ml_diff < 0 else "Even")
        sc_str = f"{g.get('a_score','0')}-{g.get('h_score','0')}" if g.get("state") in ("in", "post") else "Pre"
        rows.append({
            "date": now_ct.strftime("%Y-%m-%d"), "league": g["league"], "matchup": f"{g['away']} @ {g['home']}",
            "score": sc_str, "line_score": g.get("linescore", ""), "pick": best_pick, "result": grade,
            "spread_gap": f"{abs(sp_diff)}% ({sp_side})", "total_gap": f"{abs(tot_diff)}% ({tot_side})",
            "ml_gap": f"{abs(ml_diff)}% ({ml_side})", "verdict": dyn_verd, "hit_prob": dyn_prob,
        })
    pd.DataFrame(rows).to_csv(LOG_FILE, index=False)
    save_final_games_history(games_list, store)

with t_parlay:
    st.subheader("🎰 2–3 Leg Parlay Calculator")
    legs = st.radio("Legs", [2, 3], horizontal=True)
    prob = 1.0
    for i in range(1, legs + 1):
        ca, cb = st.columns([2, 1])
        with ca: st.text_input(f"Leg {i}", key=f"p_txt_{i}")
        with cb:
            o = st.number_input(f"Odds {i}", value=-110, step=5, key=f"p_od_{i}")
            prob *= american_to_prob(o) / 100.0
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
        st.info("Each exact gap number (1%, 2%, 3%+) logs Wins, Losses & Win Rate % here automatically as games finish.")

    st.divider()
    st.subheader("🔮 Predicted vs. Actual Final Score & Quarter/Period/Inning Comparison")
    if os.path.exists(PRED_COMPARE_FILE):
        cdf = pd.read_csv(PRED_COMPARE_FILE)
        if not cdf.empty:
            avg_err = round(float(cdf["total_diff_err"].mean()), 1) if "total_diff_err" in cdf.columns else 0.0
            cm1, cm2 = st.columns(2)
            cm1.metric("Games Compared", len(cdf))
            cm2.metric("Avg Total Error", f"±{avg_err}")
            st.dataframe(cdf, use_container_width=True, hide_index=True)
            st.download_button("📥 Export Predicted vs Actual (CSV)", cdf.to_csv(index=False), "Predicted_vs_Actual_Scores.csv", "text/csv")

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

    st.divider()
    st.subheader("📊 Active Slate Gap & Box-Score Tracker (Threshold = OFF)")
    if os.path.exists(LOG_FILE):
        df = pd.read_csv(LOG_FILE)
        st.dataframe(df, use_container_width=True)
        st.download_button("📥 Export Active Slate (CSV)", df.to_csv(index=False), "OddsOnFavorite_Gaps.csv", "text/csv")

PART5_DONE = True

sp_data = json.load(open(SP_FILE)) if os.path.exists(SP_FILE) else {}
all_g = slate.get("games", [])

def smart_match_team(raw_name, games_list):
    tk = re.sub(r"^(Moneyline|Spread|Puck Line|Point Spread|Run Line|Total|Selection|Odds|Handle|Bets|Gap)\s+", "", raw_name.strip(), flags=re.I).strip().lower().replace("’", "'")
    if len(tk) < 3: return None
    tk_last = tk.split()[-1]
    for idx, gm in enumerate(games_list):
        aw = gm.get("away", "").lower().replace("’", "'")
        hm = gm.get("home", "").lower().replace("’", "'")
        if tk in aw or aw in tk or (aw and tk_last == aw.split()[-1]): return str(gm.get("id", idx)), True
        if tk in hm or hm in tk or (hm and tk_last == hm.split()[-1]): return str(gm.get("id", idx)), False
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
            cur["cur_tot"], cur["tot_b"], cur["tot_m"] = float(tm.group(1)), int(tm.group(3)), int(tm.group(2))
            store[last_gid] = cur; updated_ids.add(last_gid); continue

        um = re.match(r"^Under\s+(\d{1,3}(?:\.5)?)\s+(?:[+-]\d{3,4}\s+)?(\d{1,3})%\s+(\d{1,3})%", r_str, flags=re.I)
        if um and last_gid:
            cur = store.get(last_gid, {"sp_b": 50, "sp_m": 50, "tot_b": 50, "tot_m": 50, "ml_b": 50, "ml_m": 50})
            cur["cur_tot"], cur["tot_b"], cur["tot_m"] = float(um.group(1)), 100 - int(um.group(3)), 100 - int(um.group(2))
            store[last_gid] = cur; updated_ids.add(last_gid); continue

        rm = re.match(r"^([A-Z][a-zA-Z0-9\.'’&\-\s]{2,34}?)\s+(?:([+-]\d{1,2}(?:\.5)?)\s+)?(?:([+-]\d{3,4})\s+)?(\d{1,3})%\s+(\d{1,3})%", r_str)
        if not rm: continue
        res = smart_match_team(rm.group(1), games_list)
        if not res: continue
        gid, is_aw = res; last_gid = gid
        sp_str, odds_str, han_pct, bet_pct = rm.group(2), rm.group(3), int(rm.group(4)), int(rm.group(5))
        cur = store.get(gid, {"sp_b": 50, "sp_m": 50, "tot_b": 50, "tot_m": 50, "ml_b": 50, "ml_m": 50})
        if sp_str:
            sp_num = float(sp_str)
            cur["cur_sp"] = -sp_num if is_aw else sp_num
            cur["sp_b"] = bet_pct if is_aw else (100 - bet_pct)
            cur["sp_m"] = han_pct if is_aw else (100 - han_pct)
        elif odds_str:
            ov = int(odds_str)
            if is_aw: cur["cur_mla"], cur["ml_b"], cur["ml_m"] = ov, bet_pct, han_pct
            else: cur["cur_mlh"], cur["ml_b"], cur["ml_m"] = ov, 100 - bet_pct, 100 - han_pct
        else:
            cur["ml_b"] = bet_pct if is_aw else (100 - bet_pct)
            cur["ml_m"] = han_pct if is_aw else (100 - han_pct)
        store[gid] = cur; updated_ids.add(gid)
    return len(updated_ids)

st.divider()
st.subheader("📊 All Money Splits & Live Odds Updater (Handle Left • Bets Right)")
with st.expander("📋 Quick-Paste Cleatz / VSiN / DraftKings Splits (Updates Splits + Odds)", expanded=True):
    raw_txt = st.text_area("Copy & paste splits text from Cleatz, VSiN, or DK Network here:", height=110)
    if st.button("⚡ Apply Pasted Splits & Odds", use_container_width=True, type="primary") and raw_txt.strip():
        cnt = parse_cleatz_and_tables(raw_txt, all_g, sp_data)
        json.dump(sp_data, open(SP_FILE, "w"))
        sync_gaps_to_tracker(all_g, sp_data)
        st.success(f"Updated splits & odds for {cnt} game(s)!") if cnt > 0 else st.warning("No matching game found—click ⚡ Scan Now first.")
        st.rerun()

with st.expander("✏️ Manual Entry (Edit Odds + Handle % & Bets %)"):
    team_list = [g for g in all_g if g.get("league") in ("NFL", "NBA", "NHL", "MLB", "NCAAF", "NCAAB")]
    if team_list:
        labels = [f"{g['league']} • {g['away']} vs {g['home']}" for g in team_list]
        pick = st.selectbox("Choose Game", range(len(team_list)), format_func=lambda i: labels[i])
        g_sel = team_list[pick]; gid = str(g_sel.get("id", pick)); cur = sp_data.get(gid, {})
        o1, o2, o3, o4 = st.columns(4)
        with o1: in_sp = st.number_input("Home Spread", value=float(cur.get("cur_sp", g_sel["current_spread"])), step=0.5)
        with o2: in_tot = st.number_input("Total (O/U)", value=float(cur.get("cur_tot", g_sel["current_total"])), step=0.5)
        with o3: in_mla = st.number_input("Away ML", value=int(cur.get("cur_mla", g_sel["ml_away"])), step=5)
        with o4: in_mlh = st.number_input("Home ML", value=int(cur.get("cur_mlh", g_sel["ml_home"])), step=5)
        c1, c2 = st.columns(2)
        with c1:
            sm = st.number_input("Spread Handle ($) %", 0, 100, int(cur.get("sp_m", 50)))
            tm = st.number_input("Over Handle ($) %", 0, 100, int(cur.get("tot_m", 50)))
            mm = st.number_input("ML Handle ($) %", 0, 100, int(cur.get("ml_m", 50)))
        with c2:
            sb = st.number_input("Spread Bets (Tix) %", 0, 100, int(cur.get("sp_b", 50)))
            tb = st.number_input("Over Bets (Tix) %", 0, 100, int(cur.get("tot_b", 50)))
            mb = st.number_input("ML Bets (Tix) %", 0, 100, int(cur.get("ml_b", 50)))
        if st.button("💾 Save Odds & Splits to Game Card", use_container_width=True, type="primary"):
            sp_data[gid] = {"sp_b": sb, "sp_m": sm, "tot_b": tb, "tot_m": tm, "ml_b": mb, "ml_m": mm, "cur_sp": in_sp, "cur_tot": in_tot, "cur_mla": in_mla, "cur_mlh": in_mlh}
            json.dump(sp_data, open(SP_FILE, "w")); sync_gaps_to_tracker(all_g, sp_data); st.rerun()

with st.expander("💾 Backup & Restore Splits & History"):
    bk1, bk2 = st.columns(2)
    with bk1:
        st.download_button("📥 Download Splits Backup", json.dumps(sp_data, indent=2), "splits_backup.json", "application/json", use_container_width=True)
    with bk2:
        up_bk = st.file_uploader("📤 Upload Splits Backup", type=["json"], label_visibility="collapsed")
        if up_bk is not None:
            restored = json.load(up_bk); json.dump(restored, open(SP_FILE, "w")); sync_gaps_to_tracker(all_g, restored); st.rerun()

PART6_DONE = True

def merge_and_sync_espn():
    cur_slate = st.session_state.get("slate") or {}
    g_list = cur_slate.get("games", [])
    existing_pairs = {f"{g.get('away','').lower()}|{g.get('home','').lower()}" for g in g_list}
    added = 0
    for lg, (_, esp, elg) in SPORT_MAP.items():
        if lg == "GOLF": continue
        eevs = fetch_espn(esp, elg)
        lmap = parse_espn_live_map(lg, eevs)
        for e in eevs:
            comp = (e.get("competitions") or [{}])[0]
            cs = comp.get("competitors") or []
            if len(cs) < 2: continue
            hc = next((c for c in cs if c.get("homeAway") == "home"), cs[0])
            ac = next((c for c in cs if c.get("homeAway") == "away"), cs[1])
            ht = (hc.get("team") or hc.get("athlete") or {}).get("displayName", "Home")
            at = (ac.get("team") or ac.get("athlete") or {}).get("displayName", "Away")
            pair = f"{at.lower()}|{ht.lower()}"
            if pair in existing_pairs: continue
            existing_pairs.add(pair)
            odds_obj = (comp.get("odds") or [{}])[0]
            sp = float(odds_obj.get("spread") or 0.0)
            tot = float(odds_obj.get("overUnder") or 0.0)
            mlh = int((odds_obj.get("homeTeamOdds") or {}).get("moneyLine") or -110)
            mla = int((odds_obj.get("awayTeamOdds") or {}).get("moneyLine") or -110)
            linfo = lmap.get(str(e.get("id", ""))) or lmap.get(pair) or {}
            st_str = "Upcoming"
            try:
                st_str = datetime.fromisoformat(e.get("date", "").replace("Z", "+00:00")).astimezone(CT).strftime("%a %I:%M %p CT")
            except Exception:
                pass
            g_list.append({
                "id": str(e.get("id", f"{lg}_{ht}")), "league": lg, "home": ht, "away": at, "start_ct": st_str,
                "open_spread": sp, "current_spread": sp, "open_total": tot, "current_total": tot,
                "ml_home": mlh, "ml_away": mla, "verdict": "PASS", "hit_prob": round(max(american_to_prob(mlh), american_to_prob(mla)), 1),
                "state": linfo.get("state", "pre"), "clock": linfo.get("detail", ""),
                "h_score": linfo.get("h_score", "0"), "a_score": linfo.get("a_score", "0"),
                "h_rec": linfo.get("h_rec", ""), "a_rec": linfo.get("a_rec", ""),
                "linescore": linfo.get("linescore", ""),
            })
            added += 1
    if added > 0:
        cur_slate["games"] = g_list
        st.session_state["slate"] = cur_slate
        json.dump(cur_slate, open(SLATE_FILE, "w"))
        st.rerun()

merge_and_sync_espn()

PART7_DONE = True

with st.expander("📦 Unlimited Bulk Historical Importer (Auto-Grade 500–5,000+ Past Games)"):
    st.caption("Upload any size CSV of past games (no row cap—scores auto-fetch from ESPN by date if blank) to populate your Individual Gap Win/Loss Record & Final Results History.")
    tpl_cols = ["date", "league", "away", "home", "away_score", "home_score", "spread", "total", "ml_away", "ml_home", "sp_handle", "sp_bets", "tot_handle", "tot_bets", "ml_handle", "ml_bets"]
    tpl_sample = pd.DataFrame([["2026-12-10", "NBA", "Washington Wizards", "Charlotte Hornets", 112, 118, -1.5, 215.5, -101, -117, 42, 72, 73, 59, 76, 70]], columns=tpl_cols)
    st.download_button("📥 Download Bulk Historical CSV Template", tpl_sample.to_csv(index=False), "bulk_historical_template.csv", "text/csv", use_container_width=True)

    bulk_file = st.file_uploader("📤 Upload Completed Historical Games CSV", type=["csv"], key="bulk_unlimited_up")
    if bulk_file is not None and st.button("⚡ Auto-Grade & Import All Past Games", use_container_width=True, type="primary"):
        bdf = pd.read_csv(bulk_file).fillna("")
        total_rows = len(bdf)
        pbar = st.progress(0, text=f"Processing 0 / {total_rows} past games...")
        espn_cache = {}
        dot = chr(46)
        host = f"https://site{dot}api{dot}espn{dot}com"
        imported = 0

        hist_df = pd.read_csv(HISTORY_FILE) if os.path.exists(HISTORY_FILE) else pd.DataFrame()
        gap_df = pd.read_csv(GAP_STATS_FILE) if os.path.exists(GAP_STATS_FILE) else pd.DataFrame()
        cmp_df = pd.read_csv(PRED_COMPARE_FILE) if os.path.exists(PRED_COMPARE_FILE) else pd.DataFrame()
        new_h, new_g, new_c = [], [], []

        for r_idx, row in bdf.iterrows():
            if r_idx % 10 == 0 or r_idx == total_rows - 1:
                pbar.progress(min(1.0, (r_idx + 1) / max(1, total_rows)), text=f"Processing {r_idx + 1} / {total_rows} past games...")
            lg = str(row.get("league", "NBA")).strip().upper()
            aw = str(row.get("away", "")).strip()
            hm = str(row.get("home", "")).strip()
            dt_str = str(row.get("date", "")).strip()
            if not aw or not hm:
                continue

            a_sc_raw, h_sc_raw = str(row.get("away_score", "")).strip(), str(row.get("home_score", "")).strip()
            ls_txt = ""
            if (not a_sc_raw or not h_sc_raw) and dt_str and lg in SPORT_MAP:
                ds = dt_str.replace("-", "")[:8]
                ckey = f"{lg}_{ds}"
                if ckey not in espn_cache:
                    _, esp, elg = SPORT_MAP[lg]
                    extra = "&groups=50" if lg in ("NCAAB", "NCAAF") else ""
                    try:
                        resp = requests.get(f"{host}/apis/site/v2/sports/{esp}/{elg}/scoreboard?dates={ds}&limit=500{extra}", timeout=7)
                        espn_cache[ckey] = parse_espn_live_map(lg, resp.json().get("events", [])) if resp.status_code == 200 else {}
                    except Exception:
                        espn_cache[ckey] = {}
                lmap = espn_cache.get(ckey, {})
                found = lmap.get(f"{aw.lower()}|{hm.lower()}")
                if not found:
                    for k, v in lmap.items():
                        if "|" in k and (aw.split()[-1].lower() in k.split("|")[0]) and (hm.split()[-1].lower() in k.split("|")[1]):
                            found = v; break
                if found and found.get("state") == "post":
                    a_sc_raw, h_sc_raw, ls_txt = found.get("a_score", ""), found.get("h_score", ""), found.get("linescore", "")

            if not a_sc_raw or not h_sc_raw:
                continue
            a_sc, h_sc = float(a_sc_raw), float(h_sc_raw)
            c_sp = float(row.get("spread") or 0.0)
            c_tot = float(row.get("total") or 0.0)
            c_mla = int(float(row.get("ml_away") or -110))
            c_mlh = int(float(row.get("ml_home") or -110))
            sv = {
                "cur_sp": c_sp, "cur_tot": c_tot, "cur_mla": c_mla, "cur_mlh": c_mlh,
                "sp_m": int(float(row.get("sp_handle") or 50)), "sp_b": int(float(row.get("sp_bets") or 50)),
                "tot_m": int(float(row.get("tot_handle") or 50)), "tot_b": int(float(row.get("tot_bets") or 50)),
                "ml_m": int(float(row.get("ml_handle") or 50)), "ml_b": int(float(row.get("ml_bets") or 50)),
            }
            gid = f"HIST_{dt_str}_{aw}_{hm}_{r_idx}"
            g_obj = {"id": gid, "league": lg, "away": aw, "home": hm, "state": "post", "a_score": a_sc, "h_score": h_sc, "current_spread": c_sp, "current_total": c_tot, "ml_away": c_mla, "ml_home": c_mlh, "linescore": ls_txt}
            _, best_pick, dyn_verd, dyn_prob, grade, sp_diff, tot_diff, ml_diff = evaluate_game_pick(g_obj, sv)
            sp_side = aw if sp_diff > 0 else (hm if sp_diff < 0 else "Even")
            tot_side = "Over" if tot_diff > 0 else ("Under" if tot_diff < 0 else "Even")
            ml_side = aw if ml_diff > 0 else (hm if ml_diff < 0 else "Even")

            new_h.append({
                "game_id": gid, "date": dt_str, "league": lg, "matchup": f"{aw} @ {hm}",
                "final_score": f"{int(a_sc)}-{int(h_sc)}", "line_score": ls_txt, "pick": best_pick,
                "verdict": dyn_verd, "result": grade, "spread_gap": f"{abs(sp_diff)}% ({sp_side})",
                "total_gap": f"{abs(tot_diff)}% ({tot_side})", "ml_gap": f"{abs(ml_diff)}% ({ml_side})", "hit_prob": dyn_prob,
            })
            for m_name, g_num, s_key, p_lbl in [
                ("SPREAD", abs(sp_diff), "AWAY" if sp_diff > 0 else ("HOME" if sp_diff < 0 else "EVEN"), f"{sp_side} {-c_sp:+.1f}" if sp_diff > 0 else f"{sp_side} {c_sp:+.1f}"),
                ("TOTAL", abs(tot_diff), "OVER" if tot_diff > 0 else ("UNDER" if tot_diff < 0 else "EVEN"), f"{tot_side} {c_tot}"),
                ("ML", abs(ml_diff), "AWAY" if ml_diff > 0 else ("HOME" if ml_diff < 0 else "EVEN"), f"{ml_side} ML"),
            ]:
                if s_key != "EVEN":
                    m_res = grade_single_market(m_name, s_key, a_sc, h_sc, c_sp, c_tot)
                    if m_res != "SKIP":
                        new_g.append({"uid": f"{gid}_{m_name}", "date": dt_str, "league": lg, "matchup": f"{aw} @ {hm}", "market": m_name, "gap_number": int(g_num), "pick": p_lbl, "result": m_res})
            proj = project_game_scores(g_obj, sv)
            if proj:
                new_c.append({
                    "game_id": gid, "date": dt_str, "league": lg, "matchup": f"{aw} @ {hm}",
                    "pred_final": f"{proj['proj_a']}-{proj['proj_h']} (Tot {proj['proj_tot']})",
                    "actual_final": f"{int(a_sc)}-{int(h_sc)} (Tot {int(a_sc + h_sc)})",
                    "total_diff_err": round(abs((a_sc + h_sc) - proj["proj_tot"]), 1),
                    "pred_splits": proj["seg_str"], "actual_splits": ls_txt, "model_pick": best_pick,
                    "verdict": dyn_verd, "sharp_gaps": f"Sp:{abs(sp_diff)}% | Tot:{abs(tot_diff)}% | ML:{abs(ml_diff)}%", "pick_result": grade,
                })
            imported += 1

        if new_h:
            pd.concat([hist_df, pd.DataFrame(new_h)], ignore_index=True).drop_duplicates(subset=["game_id"]).to_csv(HISTORY_FILE, index=False)
        if new_g:
            pd.concat([gap_df, pd.DataFrame(new_g)], ignore_index=True).drop_duplicates(subset=["uid"]).to_csv(GAP_STATS_FILE, index=False)
        if new_c:
            pd.concat([cmp_df, pd.DataFrame(new_c)], ignore_index=True).drop_duplicates(subset=["game_id"]).to_csv(PRED_COMPARE_FILE, index=False)
        st.success(f"Auto-graded & imported {imported} past games across all tracker tables!")
        st.rerun()

PART8_DONE = True

def force_refresh_gap_results():
    cur_games = (st.session_state.get("slate") or {}).get("games", [])
    store = json.load(open(SP_FILE)) if os.path.exists(SP_FILE) else {}
    if not cur_games or not store:
        return
    # Ensure every game's splits are accessible by both gid and away|home
    for idx, g in enumerate(cur_games):
        gid = str(g.get("id", idx))
        mkey = f"{g.get('away','').lower()}|{g.get('home','').lower()}"
        if gid in store and mkey not in store:
            store[mkey] = store[gid]
        elif mkey in store and gid not in store:
            store[gid] = store[mkey]
    json.dump(store, open(SP_FILE, "w"))
    save_final_games_history(cur_games, store)

force_refresh_gap_results()

PART9_DONE = True

def force_refresh_gap_results():
    cur_games = (st.session_state.get("slate") or {}).get("games", [])
    store = json.load(open(SP_FILE)) if os.path.exists(SP_FILE) else {}
    if not cur_games or not store:
        return
    # Ensure every game's splits are accessible by both gid and away|home
    for idx, g in enumerate(cur_games):
        gid = str(g.get("id", idx))
        mkey = f"{g.get('away','').lower()}|{g.get('home','').lower()}"
        if gid in store and mkey not in store:
            store[mkey] = store[gid]
        elif mkey in store and gid not in store:
            store[gid] = store[mkey]
    json.dump(store, open(SP_FILE, "w"))
    save_final_games_history(cur_games, store)

force_refresh_gap_results()

PART9_DONE = True

PROP_MARKETS = {
    "NFL": "player_pass_yds,player_rush_yds,player_reception_yds,player_anytime_td",
    "NBA": "player_points,player_rebounds,player_assists,player_threes",
    "NHL": "player_points,player_shots_on_goal,player_goals",
    "MLB": "pitcher_strikeouts,batter_hits,batter_total_bases",
    "NCAAF": "player_pass_yds,player_rush_yds,player_reception_yds",
    "NCAAB": "player_points,player_rebounds,player_assists",
}

def scan_player_props(games_list):
    key = st.secrets.get("ODDS_API_KEY", "").strip() if hasattr(st, "secrets") else ""
    prev_props = {p["pid"]: p for p in (json.load(open(PROPS_FILE)).get("props", []) if os.path.exists(PROPS_FILE) else [])}
    props_out = []
    dot = chr(46)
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
                            by_player.setdefault(pl, {})[o.get("name", "Over")] = (float(o.get("point", 0)), int(o.get("price", -110)))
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

PART10_DONE = True

def grade_and_log_props(props_list, p_store):
    hist_df = pd.read_csv(PROP_HIST_FILE) if os.path.exists(PROP_HIST_FILE) else pd.DataFrame()
    done_pids = set(hist_df["pid"].astype(str)) if (not hist_df.empty and "pid" in hist_df.columns) else set()
    gap_df = pd.read_csv(GAP_STATS_FILE) if os.path.exists(GAP_STATS_FILE) else pd.DataFrame()
    done_uids = set(gap_df["uid"].astype(str)) if (not gap_df.empty and "uid" in gap_df.columns) else set()

    new_hist, new_gaps = [], []
    now_ct = datetime.now(CT)
    for p in props_list:
        pid = str(p.get("pid", ""))
        sv = p_store.get(pid, {})
        ov_b, ov_m = int(sv.get("ov_b", 50)), int(sv.get("ov_m", 50))
        diff = ov_m - ov_b
        gap = abs(diff)
        side = "OVER" if diff > 0 else ("UNDER" if diff < 0 else "EVEN")
        line_val = float(sv.get("line", p.get("line", 0.5)))
        actual_val = sv.get("actual") if sv.get("actual") is not None else p.get("actual")
        if actual_val is None or side == "EVEN":
            continue
        act = float(actual_val)
        if act == line_val:
            res = "➖ PUSH"
        elif (side == "OVER" and act > line_val) or (side == "UNDER" and act < line_val):
            res = "✅ WON"
        else:
            res = "❌ LOST"
        pick_lbl = f"{p.get('player')} {'Over' if side == 'OVER' else 'Under'} {line_val} {p.get('stat')}"
        if pid not in done_pids:
            new_hist.append({
                "pid": pid, "date": now_ct.strftime("%Y-%m-%d"), "league": p.get("league", ""),
                "matchup": p.get("matchup", ""), "pick": pick_lbl, "actual": act,
                "gap": f"{gap}% ({side.title()})", "result": res,
            })
        uid = f"PROP_{pid}"
        if uid not in done_uids and res != "➖ PUSH":
            new_gaps.append({
                "uid": uid, "date": now_ct.strftime("%Y-%m-%d"), "league": p.get("league", ""),
                "matchup": p.get("matchup", ""), "market": f"PROP:{p.get('stat')}",
                "gap_number": int(gap), "pick": pick_lbl, "result": res,
            })
    if new_hist:
        pd.concat([hist_df, pd.DataFrame(new_hist)], ignore_index=True).to_csv(PROP_HIST_FILE, index=False)
    if new_gaps:
        pd.concat([gap_df, pd.DataFrame(new_gaps)], ignore_index=True).to_csv(GAP_STATS_FILE, index=False)

with t_props:
    pc1, pc2 = st.columns([3, 1])
    with pc1:
        st.subheader("🎯 Live Player Props & Sharp Splits (Handle Left • Bets Right)")
    with pc2:
        if st.button("🎯 Scan Live Props", use_container_width=True, type="primary"):
            with st.spinner("Scanning live player props..."):
                st.session_state["props_data"] = scan_player_props(all_g)
            st.rerun()

    p_payload = st.session_state.get("props_data") or (json.load(open(PROPS_FILE)) if os.path.exists(PROPS_FILE) else {"props": []})
    p_store = json.load(open(PROP_SP_FILE)) if os.path.exists(PROP_SP_FILE) else {}
    all_props = p_payload.get("props", [])
    grade_and_log_props(all_props, p_store)

    only_top_props = st.toggle("🔥 Top Prop Plays Only (8%+ Gap or Line Move)", value=False)
    filtered_props = [p for p in all_props if (lg_filter == "ALL" or p.get("league") == lg_filter)]

    if not filtered_props:
        st.info("Tap **🎯 Scan Live Props** above (uses ODDS_API_KEY) or add/edit player props & splits below.")

    for idx_p, p in enumerate(filtered_props):
        pid = str(p.get("pid", idx_p))
        sv = p_store.get(pid, {})
        ov_b, ov_m = int(sv.get("ov_b", 50)), int(sv.get("ov_m", 50))
        c_line = float(sv.get("line", p.get("line", 0.5)))
        o_line = float(p.get("open_line", c_line))
        ov_od = int(sv.get("over_odds", p.get("over_odds", -110)))
        un_od = int(sv.get("under_odds", p.get("under_odds", -110)))

        diff = ov_m - ov_b
        gap = abs(diff)
        lean_side = "Over" if diff >= 0 else "Under"
        l_move = c_line - o_line
        if gap == 0 and l_move != 0:
            lean_side = "Over" if l_move > 0 else "Under"

        base_p = american_to_prob(ov_od if lean_side == "Over" else un_od)
        hit_p = round(min(91.0, base_p + (gap * 0.65) + (abs(l_move) * 2.5)), 1)
        verd = "STRONG PLAY" if (gap >= 15 or abs(l_move) >= 1.5) else ("LEAN" if (gap >= 8 or abs(l_move) >= 0.5) else "PASS")
        if only_top_props and verd == "PASS":
            continue

        v_col = "#34D399" if verd == "STRONG PLAY" else ("#38BDF8" if verd == "LEAN" else "#94A3B8")
        gap_tag = f"🔥 {gap}% GAP → {lean_side}" if gap >= 15 else (f"⚡ {gap}% Lean → {lean_side}" if gap >= 8 else f"{gap}% Gap")
        act_str = f" &nbsp;|&nbsp; <b>Actual: {sv['actual']}</b>" if sv.get("actual") is not None else ""

        st.markdown(f"<div class='card' style='display:flex;justify-content:space-between;align-items:center;gap:14px;flex-wrap:wrap;'><div style='flex:1.2;min-width:240px;'><b>{p.get('league','')} • {p.get('matchup','')}</b> | <span style='color:{v_col};font-weight:700;'>{verd} • {lean_side} {c_line} ({hit_p}%)</span><br><span style='font-size:1.05rem;font-weight:700;'>{p.get('player','')} — {p.get('stat','')}</span><br><span style='font-size:0.82rem;color:#38BDF8;'>Line: Open {o_line} → {c_line} | Over {ov_od:+d} / Under {un_od:+d}{act_str}</span></div><div style='flex:1;min-width:240px;background:#0B111E;padding:8px 12px;border-radius:10px;border:1px solid #1E293B;font-size:0.8rem;'><b>Splits:</b> Over {ov_m}% Handle / {ov_b}% Bets • Under {100-ov_m}% Handle / {100-ov_b}% Bets<br><span style='color:#FBBF24;font-weight:700;'>{gap_tag}</span></div></div>", unsafe_allow_html=True)

    with st.expander("➕ Add / Edit Player Prop & Splits (Handle Left • Bets Right + Final Stat Grading)"):
        pc_a, pc_b, pc_c = st.columns(3)
        with pc_a: p_lg = st.selectbox("Prop League", ["NBA", "NFL", "NHL", "MLB", "NCAAB", "NCAAF"], key="add_p_lg")
        with pc_b: p_pl = st.text_input("Player Name", placeholder="e.g. Jayson Tatum", key="add_p_pl")
        with pc_c: p_st = st.text_input("Stat Market", placeholder="e.g. Points, Rebounds, Pass Yds", key="add_p_st")
        pm1, pm2, pm3, pm4 = st.columns(4)
        with pm1: p_ln = st.number_input("Prop Line", value=24.5, step=0.5, key="add_p_ln")
        with pm2: p_oo = st.number_input("Over Odds", value=-110, step=5, key="add_p_oo")
        with pm3: p_uo = st.number_input("Under Odds", value=-110, step=5, key="add_p_uo")
        with pm4: p_act = st.text_input("Final Stat (for Grading)", placeholder="Leave blank if pre-game", key="add_p_act")
        ps1, ps2 = st.columns(2)
        with ps1: p_om = st.number_input("Over Handle ($) %", 0, 100, 50, key="add_p_om")
        with ps2: p_ob = st.number_input("Over Bets (Tix) %", 0, 100, 50, key="add_p_ob")
        if st.button("💾 Save Player Prop & Grade", use_container_width=True, type="primary") and p_pl.strip():
            new_pid = f"CUSTOM_{p_lg}_{p_pl.strip()}_{p_st.strip()}"
            act_num = float(p_act) if p_act.strip() else None
            p_store[new_pid] = {"ov_b": p_ob, "ov_m": p_om, "line": p_ln, "over_odds": p_oo, "under_odds": p_uo, "actual": act_num}
            json.dump(p_store, open(PROP_SP_FILE, "w"))
            if not any(x.get("pid") == new_pid for x in all_props):
                all_props.append({"pid": new_pid, "league": p_lg, "matchup": "Custom Prop", "player": p_pl.strip(), "stat": p_st.strip() or "Prop", "open_line": p_ln, "line": p_ln, "over_odds": p_oo, "under_odds": p_uo, "actual": act_num})
                json.dump({"updated_ct": datetime.now(CT).strftime("%b %d • %I:%M %p CT"), "props": all_props}, open(PROPS_FILE, "w"))
            grade_and_log_props(all_props, p_store)
            st.success(f"Saved {p_pl.strip()} prop!")
            st.rerun()

    if os.path.exists(PROP_HIST_FILE):
        st.divider()
        st.subheader("🏆 Graded Player Props History")
        phdf = pd.read_csv(PROP_HIST_FILE)
        st.dataframe(phdf, use_container_width=True, hide_index=True)
        st.download_button("📥 Export Graded Player Props (CSV)", phdf.to_csv(index=False), "Graded_Player_Props.csv", "text/csv")

    with st.expander("💾 Backup & Restore Player Props Data"):
        pb1, pb2 = st.columns(2)
        with pb1:
            st.download_button("📥 Download Props Backup", json.dumps({"props": all_props, "splits": p_store}, indent=2), "player_props_backup.json", "application/json", use_container_width=True)
        with pb2:
            up_p = st.file_uploader("📤 Upload Props Backup", type=["json"], label_visibility="collapsed")
            if up_p is not None:
                pdata = json.load(up_p)
                json.dump({"updated_ct": "Restored", "props": pdata.get("props", [])}, open(PROPS_FILE, "w"))
                json.dump(pdata.get("splits", {}), open(PROP_SP_FILE, "w"))
                st.success("Player props restored!")
                st.rerun()

# === OPEN ADD-ON HOOK: Paste future modules directly below PART11_DONE = True ===
PART11_DONE = True

PROP_GAP_STATS_FILE = "data/prop_individual_gap_results.csv"

def separate_prop_gaps():
    p_payload = st.session_state.get("props_data") or (json.load(open(PROPS_FILE)) if os.path.exists(PROPS_FILE) else {"props": []})
    p_store = json.load(open(PROP_SP_FILE)) if os.path.exists(PROP_SP_FILE) else {}
    all_props = p_payload.get("props", [])

    # Clean any PROP: entries out of the main game gap file so Game Gaps stay 100% pure
    if os.path.exists(GAP_STATS_FILE):
        gdf = pd.read_csv(GAP_STATS_FILE)
        if not gdf.empty and "market" in gdf.columns:
            cleaned = gdf[~gdf["market"].astype(str).str.startswith("PROP:")]
            if len(cleaned) != len(gdf):
                cleaned.to_csv(GAP_STATS_FILE, index=False)

    pg_df = pd.read_csv(PROP_GAP_STATS_FILE) if os.path.exists(PROP_GAP_STATS_FILE) else pd.DataFrame()
    done_uids = set(pg_df["uid"].astype(str)) if (not pg_df.empty and "uid" in pg_df.columns) else set()
    new_pg = []
    now_ct = datetime.now(CT)

    for p in all_props:
        pid = str(p.get("pid", ""))
        sv = p_store.get(pid, {})
        ov_b, ov_m = int(sv.get("ov_b", 50)), int(sv.get("ov_m", 50))
        diff = ov_m - ov_b
        gap = abs(diff)
        side = "OVER" if diff > 0 else ("UNDER" if diff < 0 else "EVEN")
        line_val = float(sv.get("line", p.get("line", 0.5)))
        actual_val = sv.get("actual") if sv.get("actual") is not None else p.get("actual")
        uid = f"PROP_{pid}"
        if actual_val is None or side == "EVEN" or uid in done_uids:
            continue
        act = float(actual_val)
        if act == line_val:
            res = "➖ PUSH"
        elif (side == "OVER" and act > line_val) or (side == "UNDER" and act < line_val):
            res = "✅ WON"
        else:
            res = "❌ LOST"
        pick_lbl = f"{p.get('player')} {'Over' if side == 'OVER' else 'Under'} {line_val} {p.get('stat')}"
        new_pg.append({
            "uid": uid, "date": now_ct.strftime("%Y-%m-%d"), "league": p.get("league", ""),
            "matchup": p.get("matchup", ""), "stat": p.get("stat", ""),
            "gap_number": int(gap), "pick": pick_lbl, "result": res,
        })

    if new_pg:
        pd.concat([pg_df, pd.DataFrame(new_pg)], ignore_index=True).to_csv(PROP_GAP_STATS_FILE, index=False)

separate_prop_gaps()

with t_props:
    st.divider()
    st.subheader("🎯 Player Prop Individual Gap Win/Loss Record (Separate From Games)")
    if os.path.exists(PROP_GAP_STATS_FILE):
        pgdf = pd.read_csv(PROP_GAP_STATS_FILE)
        if not pgdf.empty and "gap_number" in pgdf.columns:
            p_rows = []
            for gv, grp in pgdf.groupby("gap_number"):
                w, l, p = int((grp["result"] == "✅ WON").sum()), int((grp["result"] == "❌ LOST").sum()), int((grp["result"] == "➖ PUSH").sum())
                wp = round((w / (w + l)) * 100.0, 1) if (w + l) > 0 else 0.0
                p_rows.append({"Prop Gap %": f"{int(gv)}%", "Prop Plays": len(grp), "Wins": w, "Losses": l, "Pushes": p, "Win Rate %": f"{wp}%"})
            psdf = pd.DataFrame(p_rows).sort_values(by="Prop Gap %", key=lambda s: s.str.rstrip("%").astype(int), ascending=False)
            st.dataframe(psdf, use_container_width=True, hide_index=True)
            st.download_button("📥 Export Player Prop Gap Record (CSV)", psdf.to_csv(index=False), "Player_Prop_Gap_Win_Record.csv", "text/csv")
    else:
        st.info("Each exact Player Prop gap number (1%, 2%, 3%+) logs its own separate Wins, Losses & Win Rate % here when graded.")

    with st.expander("💾 Backup & Restore Player Prop Gap Record"):
        pg_bk1, pg_bk2 = st.columns(2)
        with pg_bk1:
            if os.path.exists(PROP_GAP_STATS_FILE):
                st.download_button("📥 Download Prop Gap Backup", open(PROP_GAP_STATS_FILE).read(), "prop_gap_history_backup.csv", "text/csv", use_container_width=True)
            else:
                st.caption("No graded prop gaps saved yet.")
        with pg_bk2:
            up_pg = st.file_uploader("📤 Upload Prop Gap Backup", type=["csv"], label_visibility="collapsed", key="up_prop_gap_csv")
            if up_pg is not None:
                new_pgdf = pd.read_csv(up_pg)
                old_pgdf = pd.read_csv(PROP_GAP_STATS_FILE) if os.path.exists(PROP_GAP_STATS_FILE) else pd.DataFrame()
                pd.concat([old_pgdf, new_pgdf], ignore_index=True).drop_duplicates(subset=["uid"]).to_csv(PROP_GAP_STATS_FILE, index=False)
                st.success("Player prop gap history restored!")
                st.rerun()

# === OPEN ADD-ON HOOK: Paste future modules directly below PART12_DONE = True ===
PART12_DONE = True

def rebuild_game_gap_records():
    cur_games = (st.session_state.get("slate") or {}).get("games", [])
    store = json.load(open(SP_FILE)) if os.path.exists(SP_FILE) else {}
    if not cur_games or not store:
        return 0
    existing = pd.read_csv(GAP_STATS_FILE) if os.path.exists(GAP_STATS_FILE) else pd.DataFrame()
    done_uids = set(existing["uid"].astype(str)) if (not existing.empty and "uid" in existing.columns) else set()
    new_rows = []
    now_ct = datetime.now(CT)

    for idx, g in enumerate(cur_games):
        if g.get("state") != "post":
            continue
        gid = str(g.get("id", idx))
        mkey = f"{g.get('away','').lower()}|{g.get('home','').lower()}"
        sv = store.get(gid) or store.get(mkey) or {}
        if not sv:
            continue
        sb, sm = int(sv.get("sp_b", 50)), int(sv.get("sp_m", 50))
        tb, tm = int(sv.get("tot_b", 50)), int(sv.get("tot_m", 50))
        mb, mm = int(sv.get("ml_b", 50)), int(sv.get("ml_m", 50))
        c_sp = float(sv["cur_sp"]) if "cur_sp" in sv else float(g.get("current_spread", 0))
        c_tot = float(sv["cur_tot"]) if "cur_tot" in sv else float(g.get("current_total", 0))
        a_sc, h_sc = float(g.get("a_score", 0)), float(g.get("h_score", 0))

        sp_diff, tot_diff, ml_diff = sm - sb, tm - tb, mm - mb
        sp_side = g["away"] if sp_diff > 0 else (g["home"] if sp_diff < 0 else "Even")
        tot_side = "Over" if tot_diff > 0 else ("Under" if tot_diff < 0 else "Even")
        ml_side = g["away"] if ml_diff > 0 else (g["home"] if ml_diff < 0 else "Even")

        for m_name, g_num, s_key, p_lbl in [
            ("SPREAD", abs(sp_diff), "AWAY" if sp_diff > 0 else ("HOME" if sp_diff < 0 else "EVEN"), f"{sp_side} {-c_sp:+.1f}" if sp_diff > 0 else f"{sp_side} {c_sp:+.1f}"),
            ("TOTAL", abs(tot_diff), "OVER" if tot_diff > 0 else ("UNDER" if tot_diff < 0 else "EVEN"), f"{tot_side} {c_tot}"),
            ("ML", abs(ml_diff), "AWAY" if ml_diff > 0 else ("HOME" if ml_diff < 0 else "EVEN"), f"{ml_side} ML"),
        ]:
            uid = f"{mkey}_{m_name}"
            if s_key == "EVEN" or uid in done_uids:
                continue
            m_res = grade_single_market(m_name, s_key, a_sc, h_sc, c_sp, c_tot)
            if m_res != "SKIP":
                done_uids.add(uid)
                new_rows.append({
                    "uid": uid, "date": now_ct.strftime("%Y-%m-%d"), "league": g["league"],
                    "matchup": f"{g['away']} @ {g['home']}", "market": m_name,
                    "gap_number": int(g_num), "pick": p_lbl, "result": m_res,
                })

    if new_rows:
        pd.concat([existing, pd.DataFrame(new_rows)], ignore_index=True).to_csv(GAP_STATS_FILE, index=False)
    return len(done_uids)

total_gap_entries = rebuild_game_gap_records()

with t_track:
    st.divider()
    st.subheader(f"🎯 Live Individual Gap Number Win/Loss Record ({total_gap_entries} Graded Markets)")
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
            st.download_button("📥 Export Live Gap Record (CSV)", sdf.to_csv(index=False), "Live_Individual_Gap_Record.csv", "text/csv")
    else:
        st.warning("No finished games with pasted/saved splits yet—as soon as a game with splits hits FINAL (or you upload past games via Bulk Importer), every 1%, 2%, 3%+ gap appears here!")

PART13_DONE = True

with t_parlay:
    st.divider()
    auto_parlay_on = st.toggle("🤖 Auto-Pick Parlay Legs From Top Model Plays (Turn OFF for Manual Entry)", value=True, key="auto_parlay_tog")
    if auto_parlay_on:
        candidates = []
        p_store_cur = json.load(open(SP_FILE)) if os.path.exists(SP_FILE) else {}
        for idx_g, g in enumerate(all_g):
            if g.get("state") == "post":
                continue
            gid = str(g.get("id", idx_g))
            mkey = f"{g.get('away','').lower()}|{g.get('home','').lower()}"
            sv = p_store_cur.get(gid) or p_store_cur.get(mkey) or {}
            _, best_pick, dyn_verd, dyn_prob, _, _, _, _ = evaluate_game_pick(g, sv)
            if dyn_verd in ("STRONG PLAY", "LEAN"):
                c_mla = int(sv.get("cur_mla", g.get("ml_away", -110)))
                c_mlh = int(sv.get("cur_mlh", g.get("ml_home", -110)))
                est_od = c_mla if g["away"] in best_pick else (c_mlh if g["home"] in best_pick else -110)
                candidates.append((f"[{g['league']}] {dyn_verd}: {best_pick} ({dyn_prob}%)", est_od, dyn_prob))

        p_pay = st.session_state.get("props_data") or (json.load(open(PROPS_FILE)) if os.path.exists(PROPS_FILE) else {"props": []})
        pr_st = json.load(open(PROP_SP_FILE)) if os.path.exists(PROP_SP_FILE) else {}
        for p in p_pay.get("props", []):
            pid = str(p.get("pid", ""))
            sv = pr_st.get(pid, {})
            diff = int(sv.get("ov_m", 50)) - int(sv.get("ov_b", 50))
            if abs(diff) >= 8:
                side = "Over" if diff > 0 else "Under"
                ln = sv.get("line", p.get("line", 0.5))
                od = int(sv.get("over_odds", p.get("over_odds", -110))) if side == "Over" else int(sv.get("under_odds", p.get("under_odds", -110)))
                hp = round(min(91.0, american_to_prob(od) + abs(diff) * 0.65), 1)
                candidates.append((f"[PROP] {p.get('player')} {side} {ln} {p.get('stat')} ({hp}%)", od, hp))

        if len(candidates) >= 2:
            n_legs = st.radio("Auto-Parlay Legs", [2, 3], horizontal=True, key="auto_p_legs")
            labels = [c[0] for c in candidates]
            comb_prob = 1.0
            dec_mult = 1.0
            for i in range(n_legs):
                sel_i = st.selectbox(f"Auto Leg {i+1}", range(len(candidates)), index=min(i, len(candidates)-1), format_func=lambda k: labels[k], key=f"auto_leg_{i}")
                _, od_val, hp_val = candidates[sel_i]
                comb_prob *= (hp_val / 100.0)
                dec_mult *= (1 + abs(od_val)/100.0) if od_val > 0 else (1 + 100.0/abs(od_val))
            am_payout = round((dec_mult - 1) * 100) if dec_mult >= 2.0 else round(-100 / max(0.01, (dec_mult - 1)))
            st.success(f"🎯 Combined Hit Probability: **{round(comb_prob * 100, 1)}%** &nbsp;|&nbsp; Est. Parlay Odds: **{am_payout:+d}**")
        else:
            st.info("Need at least 2 active STRONG PLAY or LEAN games/props—paste splits or click ⚡ Scan Now, or toggle OFF above for manual entry.")

PART14_DONE = True

STAT_KEY_MAP = {
    "points": ("PTS", "points"),
    "rebounds": ("REB", "rebounds"),
    "assists": ("AST", "assists"),
    "threes": ("3PT", "threePointFieldGoalsMade"),
    "pass yds": ("YDS", "passingYards"),
    "rush yds": ("YDS", "rushingYards"),
    "rec yds": ("YDS", "receivingYards"),
    "shots on goal": ("SOG", "shotsTotal"),
    "goals": ("G", "goals"),
    "strikeouts": ("SO", "strikeouts"),
    "hits": ("H", "hits"),
}

def auto_grade_props_from_espn():
    p_pay = st.session_state.get("props_data") or (json.load(open(PROPS_FILE)) if os.path.exists(PROPS_FILE) else {"props": []})
    p_st = json.load(open(PROP_SP_FILE)) if os.path.exists(PROP_SP_FILE) else {}
    props_list = p_pay.get("props", [])
    if not props_list:
        return 0

    cur_games = (st.session_state.get("slate") or {}).get("games", [])
    final_by_pair = {}
    for g in cur_games:
        if g.get("state") == "post":
            mkey = f"{g.get('away','').lower()}|{g.get('home','').lower()}"
            final_by_pair[mkey] = (str(g.get("id", "")), g.get("league", ""))

    dot = chr(46)
    host = f"https://site{dot}api{dot}espn{dot}com"
    box_cache = {}
    graded_cnt = 0

    for p in props_list:
        pid = str(p.get("pid", ""))
        sv = p_st.get(pid, {})
        if sv.get("actual") is not None or p.get("actual") is not None:
            continue
        lg = p.get("league", "")
        matchup = str(p.get("matchup", "")).lower()
        if " @ " not in matchup or lg not in SPORT_MAP:
            continue
        aw_s, hm_s = matchup.split(" @ ", 1)
        mkey = f"{aw_s.strip()}|{hm_s.strip()}"
        if mkey not in final_by_pair:
            continue
        eid, _ = final_by_pair[mkey]
        if not eid.isdigit():
            continue

        if eid not in box_cache:
            _, esp, elg = SPORT_MAP[lg]
            try:
                r = requests.get(f"{host}/apis/site/v2/sports/{esp}/{elg}/summary?event={eid}", timeout=7)
                box_cache[eid] = r.json() if r.status_code == 200 else {}
            except Exception:
                box_cache[eid] = {}

        bs = (box_cache.get(eid) or {}).get("boxscore") or {}
        pl_target = str(p.get("player", "")).strip().lower()
        st_target = str(p.get("stat", "")).strip().lower()
        lbl_match, name_match = STAT_KEY_MAP.get(st_target, ("", ""))

        found_val = None
        for grp in bs.get("players") or []:
            for cat in grp.get("statistics") or []:
                labels = [str(x).upper() for x in (cat.get("labels") or [])]
                names = [str(x).lower() for x in (cat.get("names") or [])]
                col_idx = -1
                if lbl_match and lbl_match.upper() in labels:
                    col_idx = labels.index(lbl_match.upper())
                elif name_match and name_match.lower() in names:
                    col_idx = names.index(name_match.lower())
                if col_idx < 0:
                    continue
                for ath in cat.get("athletes") or []:
                    aname = ((ath.get("athlete") or {}).get("displayName") or "").lower()
                    if pl_target and (pl_target in aname or aname in pl_target):
                        stats_arr = ath.get("stats") or []
                        if col_idx < len(stats_arr):
                            raw_v = str(stats_arr[col_idx]).split("-")[0]
                            try:
                                found_val = float(raw_v)
                            except Exception:
                                pass
                        break
                if found_val is not None:
                    break
            if found_val is not None:
                break

        if found_val is not None:
            sv["actual"] = found_val
            p_st[pid] = sv
            p["actual"] = found_val
            graded_cnt += 1

    if graded_cnt > 0:
        json.dump(p_st, open(PROP_SP_FILE, "w"))
        json.dump(p_pay, open(PROPS_FILE, "w"))
        separate_prop_gaps()
    return graded_cnt

with t_props:
    st.divider()
    auto_prop_grade = st.toggle("🤖 Auto-Grade Finished Props From ESPN Box Scores (Turn OFF for Manual Only)", value=True, key="auto_prop_grade_tog")
    if auto_prop_grade:
        newly_graded = auto_grade_props_from_espn()
        if newly_graded > 0:
            st.success(f"✅ Auto-graded {newly_graded} finished player prop(s) from ESPN box scores!")

# === OPEN ADD-ON HOOK: Paste future modules directly below PART15_DONE = True ===
PART15_DONE = True

with st.expander("⚡ Auto-Generate Pre-Filled Historical CSV From ESPN (No Manual Game Typing)"):
    st.caption("Automatically pulls finished games, final scores, spreads, totals & moneylines from ESPN for any sport and date range so you only fill in Handle % & Bets %.")
    ag1, ag2 = st.columns(2)
    with ag1:
        ag_lg = st.selectbox("Select Sport to Auto-Fill", ["NBA", "NFL", "NHL", "MLB", "NCAAB", "NCAAF"], key="ag_lg_sel")
    with ag2:
        ag_days = st.slider("Days Back to Pull", min_value=1, max_value=30, value=7, key="ag_days_sl")

    if st.button("⚡ Build Pre-Filled Historical CSV", use_container_width=True, key="btn_build_hist_csv"):
        _, esp, elg = SPORT_MAP[ag_lg]
        dot = chr(46)
        host = f"https://site{dot}api{dot}espn{dot}com"
        extra = "&groups=50" if ag_lg in ("NCAAB", "NCAAF") else ""
        now_ct = datetime.now(CT)
        store = json.load(open(SP_FILE)) if os.path.exists(SP_FILE) else {}
        built_rows = []
        seen_eids = set()

        for d in range(-ag_days, 1):
            dt_obj = now_ct + timedelta(days=d)
            ds = dt_obj.strftime("%Y%m%d")
            dt_iso = dt_obj.strftime("%Y-%m-%d")
            try:
                r = requests.get(f"{host}/apis/site/v2/sports/{esp}/{elg}/scoreboard?dates={ds}&limit=500{extra}", timeout=8)
                if r.status_code != 200:
                    continue
                for e in r.json().get("events", []):
                    eid = str(e.get("id", ""))
                    if not eid or eid in seen_eids:
                        continue
                    st_obj = (e.get("status") or {}).get("type") or {}
                    if st_obj.get("state") != "post":
                        continue
                    comp = (e.get("competitions") or [{}])[0]
                    cs = comp.get("competitors") or []
                    if len(cs) < 2:
                        continue
                    seen_eids.add(eid)
                    hc = next((c for c in cs if c.get("homeAway") == "home"), cs[0])
                    ac = next((c for c in cs if c.get("homeAway") == "away"), cs[1])
                    ht = (hc.get("team") or {}).get("displayName", "Home")
                    at = (ac.get("team") or {}).get("displayName", "Away")
                    a_sc = int(float(ac.get("score") or 0))
                    h_sc = int(float(hc.get("score") or 0))
                    odds_obj = (comp.get("odds") or [{}])[0]
                    sp_v = float(odds_obj.get("spread") or 0.0)
                    tot_v = float(odds_obj.get("overUnder") or 0.0)
                    mla_v = int((odds_obj.get("awayTeamOdds") or {}).get("moneyLine") or -110)
                    mlh_v = int((odds_obj.get("homeTeamOdds") or {}).get("moneyLine") or -110)

                    mkey = f"{at.lower()}|{ht.lower()}"
                    sv = store.get(eid) or store.get(mkey) or {}
                    built_rows.append({
                        "date": dt_iso, "league": ag_lg, "away": at, "home": ht,
                        "away_score": a_sc, "home_score": h_sc,
                        "spread": sv.get("cur_sp", sp_v), "total": sv.get("cur_tot", tot_v),
                        "ml_away": sv.get("cur_mla", mla_v), "ml_home": sv.get("cur_mlh", mlh_v),
                        "sp_handle": sv.get("sp_m", ""), "sp_bets": sv.get("sp_b", ""),
                        "tot_handle": sv.get("tot_m", ""), "tot_bets": sv.get("tot_b", ""),
                        "ml_handle": sv.get("ml_m", ""), "ml_bets": sv.get("ml_b", ""),
                    })
            except Exception:
                pass

        if built_rows:
            out_df = pd.DataFrame(built_rows)
            st.success(f"Built {len(out_df)} completed {ag_lg} games with scores & odds pre-filled!")
            st.dataframe(out_df.head(15), use_container_width=True, hide_index=True)
            st.download_button(
                f"📥 Download {len(out_df)} Pre-Filled {ag_lg} Games (CSV)",
                out_df.to_csv(index=False),
                f"{ag_lg}_prefilled_historical.csv",
                "text/csv",
                use_container_width=True,
            )
        else:
            st.warning("No completed games found in that date range.")

# === OPEN ADD-ON HOOK: Paste future modules directly below PART17_DONE = True ===
PART17_DONE = True

with st.expander("🚀 One-Click Back-Fill Past Games Straight Into Final Results History (No CSV Needed)"):
    st.caption("Automatically pulls completed games from ESPN across all sports and saves them directly into your Final Results History table.")
    bf_days = st.slider("How Many Days Back to Load Into Final Results History", min_value=1, max_value=30, value=14, key="bf_days_sl")
    if st.button("🚀 Load Past Games Into Final Results History Now", use_container_width=True, type="primary", key="btn_bf_hist"):
        now_ct = datetime.now(CT)
        dot = chr(46)
        host = f"https://site{dot}api{dot}espn{dot}com"
        store = json.load(open(SP_FILE)) if os.path.exists(SP_FILE) else {}
        existing = pd.read_csv(HISTORY_FILE) if os.path.exists(HISTORY_FILE) else pd.DataFrame()
        done_ids = set(existing["game_id"].astype(str)) if (not existing.empty and "game_id" in existing.columns) else set()
        new_rows = []
        pbar = st.progress(0, text="Scanning past ESPN scoreboards...")
        sports_to_scan = ["NBA", "NFL", "NHL", "MLB", "NCAAB", "NCAAF"]

        for s_idx, lg in enumerate(sports_to_scan):
            pbar.progress((s_idx + 1) / len(sports_to_scan), text=f"Loading completed {lg} games...")
            _, esp, elg = SPORT_MAP[lg]
            extra = "&groups=50" if lg in ("NCAAB", "NCAAF") else ""
            for d in range(-bf_days, 1):
                dt_obj = now_ct + timedelta(days=d)
                ds = dt_obj.strftime("%Y%m%d")
                dt_iso = dt_obj.strftime("%Y-%m-%d")
                try:
                    r = requests.get(f"{host}/apis/site/v2/sports/{esp}/{elg}/scoreboard?dates={ds}&limit=500{extra}", timeout=8)
                    if r.status_code != 200:
                        continue
                    for e in r.json().get("events", []):
                        gid = str(e.get("id", ""))
                        if not gid or gid in done_ids:
                            continue
                        st_obj = (e.get("status") or {}).get("type") or {}
                        if st_obj.get("state") != "post":
                            continue
                        comp = (e.get("competitions") or [{}])[0]
                        cs = comp.get("competitors") or []
                        if len(cs) < 2:
                            continue
                        hc = next((c for c in cs if c.get("homeAway") == "home"), cs[0])
                        ac = next((c for c in cs if c.get("homeAway") == "away"), cs[1])
                        ht = (hc.get("team") or {}).get("displayName", "Home")
                        at = (ac.get("team") or {}).get("displayName", "Away")
                        a_sc, h_sc = float(ac.get("score") or 0), float(hc.get("score") or 0)
                        ls_txt = format_linescores(lg, ac.get("linescores") or [], hc.get("linescores") or [])
                        odds_obj = (comp.get("odds") or [{}])[0]
                        mkey = f"{at.lower()}|{ht.lower()}"
                        sv = store.get(gid) or store.get(mkey) or {}
                        c_sp = float(sv["cur_sp"]) if "cur_sp" in sv else float(odds_obj.get("spread") or 0.0)
                        c_tot = float(sv["cur_tot"]) if "cur_tot" in sv else float(odds_obj.get("overUnder") or 0.0)
                        c_mlh = int(sv["cur_mlh"]) if "cur_mlh" in sv else int((odds_obj.get("homeTeamOdds") or {}).get("moneyLine") or -110)
                        c_mla = int(sv["cur_mla"]) if "cur_mla" in sv else int((odds_obj.get("awayTeamOdds") or {}).get("moneyLine") or -110)

                        g_obj = {"id": gid, "league": lg, "away": at, "home": ht, "state": "post", "a_score": a_sc, "h_score": h_sc, "current_spread": c_sp, "current_total": c_tot, "ml_away": c_mla, "ml_home": c_mlh, "linescore": ls_txt}
                        _, best_pick, dyn_verd, dyn_prob, grade, sp_diff, tot_diff, ml_diff = evaluate_game_pick(g_obj, sv)
                        sp_side = at if sp_diff > 0 else (ht if sp_diff < 0 else "Even")
                        tot_side = "Over" if tot_diff > 0 else ("Under" if tot_diff < 0 else "Even")
                        ml_side = at if ml_diff > 0 else (ht if ml_diff < 0 else "Even")

                        done_ids.add(gid)
                        new_rows.append({
                            "game_id": gid, "date": dt_iso, "league": lg,
                            "matchup": f"{at} @ {ht}", "final_score": f"{int(a_sc)}-{int(h_sc)}",
                            "line_score": ls_txt, "pick": best_pick, "verdict": dyn_verd, "result": grade,
                            "spread_gap": f"{abs(sp_diff)}% ({sp_side})", "total_gap": f"{abs(tot_diff)}% ({tot_side})",
                            "ml_gap": f"{abs(ml_diff)}% ({ml_side})", "hit_prob": dyn_prob,
                        })
                except Exception:
                    pass

        if new_rows:
            merged = pd.concat([existing, pd.DataFrame(new_rows)], ignore_index=True)
            merged.to_csv(HISTORY_FILE, index=False)
            st.success(f"Loaded {len(new_rows)} completed games into Final Results History (Total saved: {len(merged)})!")
            st.rerun()
        else:
            st.info("All completed games in that window are already saved in Final Results History.")

# === OPEN ADD-ON HOOK: Paste future modules directly below PART18_DONE = True ===
PART18_DONE = True



















