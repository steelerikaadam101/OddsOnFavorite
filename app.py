import os, json, time, re
from datetime import datetime, timedelta
import pytz, requests, pandas as pd, streamlit as st

st.set_page_config(page_title="OddsOnFavorite", page_icon="⚡", layout="wide")
CT = pytz.timezone("America/Chicago")
os.makedirs("data", exist_ok=True)
SLATE_FILE, LOG_FILE, HISTORY_FILE = "data/live_slate.json", "data/model_tracker.csv", "data/final_results_history.csv"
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

def american_to_prob(odds):
    o = float(odds or -110)
    return round((-o) / (-o + 100.0) * 100.0, 1) if o < 0 else round(100.0 / (o + 100.0) * 100.0, 1)

def fetch_espn(sp, lg):
    evs, seen, now = [], set(), datetime.now(CT)
    dot = chr(46)
    host = f"https://site{dot}api{dot}espn{dot}com"
    for d in (-1, 0, 1, 2):
        ds = (now + timedelta(days=d)).strftime("%Y%m%d")
        try:
            r = requests.get(f"{host}/apis/site/v2/sports/{sp}/{lg}/scoreboard?dates={ds}&limit=300", timeout=7)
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
            mkt_type = "SPREAD"
            side_key = "HOME" if sp_move < 0 else "AWAY"
            best_pick = f"{g['home']} {c_sp:+.1f}" if sp_move < 0 else f"{g['away']} {-c_sp:+.1f}"
        elif tot_move != 0:
            mkt_type = "TOTAL"
            side_key = "OVER" if tot_move > 0 else "UNDER"
            best_pick = f"Over {c_tot}" if tot_move > 0 else f"Under {c_tot}"
        else:
            mkt_type = "ML"
            side_key = "HOME" if c_mlh < c_mla else "AWAY"
            best_pick = f"{g['home']} ML ({c_mlh:+d})" if c_mlh < c_mla else f"{g['away']} ML ({c_mla:+d})"

    fp = max(american_to_prob(c_mlh), american_to_prob(c_mla))
    move_boost = min(14.0, (abs(sp_move) * 3.0) + (abs(tot_move) * 2.0))
    dyn_prob = round(min(91.0, fp + move_boost + (max_gap * 0.65)), 1)
    dyn_verd = "STRONG PLAY" if (max_gap >= 15 or abs(sp_move) >= 2 or abs(tot_move) >= 3) else ("LEAN" if (max_gap >= 8 or abs(sp_move) >= 1 or fp >= 65) else "PASS")

    grade = "PENDING"
    if g.get("state") == "post":
        try:
            a_sc, h_sc = float(g.get("a_score", 0)), float(g.get("h_score", 0))
            if mkt_type == "SPREAD":
                margin = (h_sc + c_sp) - a_sc
                if margin == 0: grade = "➖ PUSH"
                elif (side_key == "HOME" and margin > 0) or (side_key == "AWAY" and margin < 0): grade = "✅ WON"
                else: grade = "❌ LOST"
            elif mkt_type == "TOTAL":
                tot_sc = a_sc + h_sc
                if tot_sc == c_tot: grade = "➖ PUSH"
                elif (side_key == "OVER" and tot_sc > c_tot) or (side_key == "UNDER" and tot_sc < c_tot): grade = "✅ WON"
                else: grade = "❌ LOST"
            else:
                if a_sc == h_sc: grade = "➖ PUSH"
                elif (side_key == "HOME" and h_sc > a_sc) or (side_key == "AWAY" and a_sc > h_sc): grade = "✅ WON"
                else: grade = "❌ LOST"
        except Exception:
            grade = "FINAL"
    return max_gap, best_pick, dyn_verd, dyn_prob, grade, sp_diff, tot_diff, ml_diff

def save_final_games_history(games_list, store):
    existing = pd.read_csv(HISTORY_FILE) if os.path.exists(HISTORY_FILE) else pd.DataFrame()
    done_ids = set(existing["game_id"].astype(str)) if (not existing.empty and "game_id" in existing.columns) else set()
    new_rows = []
    now_ct = datetime.now(CT)
    for idx, g in enumerate(games_list):
        if g.get("state") != "post":
            continue
        gid = str(g.get("id", idx))
        if gid in done_ids:
            continue
        sv = store.get(gid, {})
        max_gap, best_pick, dyn_verd, dyn_prob, grade, sp_diff, tot_diff, ml_diff = evaluate_game_pick(g, sv)
        sp_side = g["away"] if sp_diff > 0 else (g["home"] if sp_diff < 0 else "Even")
        tot_side = "Over" if tot_diff > 0 else ("Under" if tot_diff < 0 else "Even")
        ml_side = g["away"] if ml_diff > 0 else (g["home"] if ml_diff < 0 else "Even")
        new_rows.append({
            "game_id": gid,
            "date": now_ct.strftime("%Y-%m-%d"),
            "league": g["league"],
            "matchup": f"{g['away']} @ {g['home']}",
            "final_score": f"{g.get('a_score','0')}-{g.get('h_score','0')}",
            "line_score": g.get("linescore", ""),
            "pick": best_pick,
            "verdict": dyn_verd,
            "result": grade,
            "spread_gap": f"{abs(sp_diff)}% ({sp_side})",
            "total_gap": f"{abs(tot_diff)}% ({tot_side})",
            "ml_gap": f"{abs(ml_diff)}% ({ml_side})",
            "hit_prob": dyn_prob,
        })
    if new_rows:
        combined = pd.concat([existing, pd.DataFrame(new_rows)], ignore_index=True)
        combined.to_csv(HISTORY_FILE, index=False)

PART2_DONE = True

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
    if gap >= 15:
        tag = f"<span style='color:#FBBF24;font-weight:700;'>🔥 {gap}% GAP → {lean}</span>"
    elif gap >= 8:
        tag = f"<span style='color:#38BDF8;font-weight:600;'>⚡ {gap}% Lean → {lean}</span>"
    else:
        tag = f"<span style='color:#94A3B8;'>{gap}% Gap</span>"
    return f"<div><b>{name}:</b> Tix {tix_a}%/{100-tix_a}% • Money {mon_a}%/{100-mon_a}% &nbsp;|&nbsp; {tag}</div>"

with t_games:
    f1, f2 = st.columns(2)
    with f1:
        only_top = st.toggle("🔥 Top Plays Only", value=False)
    with f2:
        only_live = st.toggle("🔴 Live Games Only", value=False)

    manual_sp = json.load(open(SP_FILE)) if os.path.exists(SP_FILE) else {}
    g_list = [g for g in slate.get("games", []) if (lg_filter == "ALL" or g["league"] == lg_filter)]
    enriched = []
    for idx_g, g in enumerate(g_list):
        gid = str(g.get("id", idx_g))
        state = g.get("state", "pre")
        if only_live and state != "in":
            continue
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
        if only_top and dyn_verd not in ("STRONG PLAY", "LEAN"):
            continue
        enriched.append((idx_g, g, sb, sm, tb, tm, mb, mm, dyn_verd, dyn_prob, best_pick, grade, o_sp, c_sp, o_tot, c_tot, c_mlh, c_mla))

    if not enriched:
        st.info("No games scheduled in this window.")

    for idx_g, g, sb, sm, tb, tm, mb, mm, dyn_verd, dyn_prob, best_pick, grade, o_sp, c_sp, o_tot, c_tot, c_mlh, c_mla in enriched:
        v_color = "#34D399" if dyn_verd == "STRONG PLAY" else ("#38BDF8" if dyn_verd == "LEAN" else "#94A3B8")
        res_tag = f" &nbsp;[{grade}]" if grade not in ("PENDING", "FINAL") else ""
        verd_badge = f"{dyn_verd} • {best_pick} ({dyn_prob}%){res_tag}" if dyn_verd != "PASS" else f"PASS ({dyn_prob}%){res_tag}"

        state = g.get("state", "pre")
        clock_txt = g.get("clock", "")
        ls_str = g.get("linescore", "")
        ls_html = f"<br><span style='font-size:0.78rem;color:#FBBF24;'>📊 {ls_str}</span>" if ls_str else ""
        a_rec = f" <span style='color:#94A3B8;font-size:0.85rem;'>({g['a_rec']})</span>" if g.get("a_rec") else ""
        h_rec = f" <span style='color:#94A3B8;font-size:0.85rem;'>({g['h_rec']})</span>" if g.get("h_rec") else ""

        if state == "in":
            status_badge = f"<span style='color:#F87171;font-weight:700;'>🔴 LIVE • {clock_txt}</span>"
            matchup_line = f"{g['away']}{a_rec} <span style='color:#FBBF24;font-size:1.18rem;'>{g.get('a_score','0')}</span> &nbsp;vs&nbsp; {g['home']}{h_rec} <span style='color:#FBBF24;font-size:1.18rem;'>{g.get('h_score','0')}</span>{ls_html}"
        elif state == "post":
            status_badge = f"<span style='color:#94A3B8;font-weight:700;'>✅ {clock_txt or 'FINAL'}</span>"
            matchup_line = f"{g['away']}{a_rec} <span style='color:#E2E8F0;font-size:1.12rem;'>{g.get('a_score','0')}</span> &nbsp;vs&nbsp; {g['home']}{h_rec} <span style='color:#E2E8F0;font-size:1.12rem;'>{g.get('h_score','0')}</span>{ls_html}"
        else:
            status_badge = f"<b>{g['league']} • {g['start_ct']}</b>"
            matchup_line = f"{g['away']}{a_rec} vs {g['home']}{h_rec}"

        if g["league"] == "GOLF":
            line_txt = f"⛳ Outright Fav: {c_mlh:+d} • Markets: Top-5 / Top-10 / Top-20 / H2H"
            right_html = "<div style='color:#94A3B8;font-size:0.8rem;'>⛳ Outright & H2H Market Active</div>"
        elif g["league"] in ("UFC", "TENNIS"):
            line_txt = f"ML: {g['away']} ({c_mla:+d}) vs {g['home']} ({c_mlh:+d}) • O/U: {c_tot}"
            right_html = fmt_mkt("ML", mb, mm, g["away"], g["home"])
        else:
            line_txt = f"Spread: Open {o_sp} → {c_sp} | O/U: {o_tot} → {c_tot} | ML: {g['away'][:3].upper()} {c_mla:+d} / {g['home'][:3].upper()} {c_mlh:+d}"
            right_html = (
                f"<div style='font-size:0.78rem;line-height:1.55;'>"
                f"{fmt_mkt('Spread', sb, sm, g['away'], g['home'])}"
                f"{fmt_mkt('Total', tb, tm, 'Over', 'Under')}"
                f"{fmt_mkt('ML', mb, mm, g['away'], g['home'])}"
                f"</div>"
            )

        st.markdown(f"""
        <div class='card' style='display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap;'>
            <div style='flex:1.2;min-width:250px;'>
                {status_badge} &nbsp;|&nbsp; <span style='color:{v_color};font-weight:700;'>{verd_badge}</span><br>
                <span style='font-size:1.08rem;font-weight:700;'>{matchup_line}</span><br>
                <span style='font-size:0.83rem;color:#38BDF8;'>{line_txt}</span>
            </div>
            <div style='flex:1.2;min-width:270px;background:#0B111E;padding:8px 12px;border-radius:10px;border:1px solid #1E293B;'>
                {right_html}
            </div>
        </div>
        """, unsafe_allow_html=True)

PART4_DONE = True

def sync_gaps_to_tracker(games_list, store):
    if not games_list:
        return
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

with t_props:
    st.subheader("🎯 Player Props")
    st.info("Select an active game under Games to view matchup lines, or tap Scan Now to refresh prop feeds.")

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
    st.subheader("🏆 Auto-Saved Final Scores & Win/Loss Record")
    if os.path.exists(HISTORY_FILE):
        hdf = pd.read_csv(HISTORY_FILE)
        wins = int((hdf["result"] == "✅ WON").sum()) if "result" in hdf.columns else 0
        losses = int((hdf["result"] == "❌ LOST").sum()) if "result" in hdf.columns else 0
        win_pct = round((wins / (wins + losses)) * 100.0, 1) if (wins + losses) > 0 else 0.0
        m1, m2, m3 = st.columns(3)
        m1.metric("Final Games Saved", len(hdf))
        m2.metric("Record (W-L)", f"{wins}-{losses}")
        m3.metric("Win Rate %", f"{win_pct}%")
        st.dataframe(hdf, use_container_width=True)
        st.download_button("📥 Export Final Results History (CSV)", hdf.to_csv(index=False), "Final_Results_History.csv", "text/csv")
    else:
        st.info("Completed games auto-save here automatically as soon as ESPN marks them FINAL.")

    st.divider()
    st.subheader("📊 Active Slate Gap & Box-Score Tracker (Threshold = OFF)")
    if os.path.exists(LOG_FILE):
        df = pd.read_csv(LOG_FILE)
        st.dataframe(df, use_container_width=True)
        st.download_button("📥 Export Active Slate (CSV)", df.to_csv(index=False), "OddsOnFavorite_Gaps.csv", "text/csv")

st.divider()
st.subheader("📊 All Money Splits & Live Odds Updater (Cleatz • VSiN • DK)")
sp_data = json.load(open(SP_FILE)) if os.path.exists(SP_FILE) else {}
all_g = slate.get("games", [])

def smart_match_team(raw_name, games_list):
    tk = re.sub(r"^(Moneyline|Spread|Puck Line|Point Spread|Run Line|Total|Selection|Odds|Handle|Bets|Gap)\s+", "", raw_name.strip(), flags=re.I).strip().lower()
    tk = tk.replace("’", "'")
    if len(tk) < 3:
        return None
    for idx, gm in enumerate(games_list):
        aw = gm.get("away", "").lower().replace("’", "'")
        hm = gm.get("home", "").lower().replace("’", "'")
        if tk in aw or aw in tk or (aw and aw.split()[-1] in tk):
            return str(gm.get("id", idx)), True
        if tk in hm or hm in tk or (hm and hm.split()[-1] in tk):
            return str(gm.get("id", idx)), False
    return None

PART5_DONE = True
def fmt_mkt(name, tix_a, mon_a, side_a, side_h):
    diff = mon_a - tix_a
    gap = abs(diff)
    lean = side_a if diff > 0 else side_h
    a_lbl = side_a.split()[-1]
    h_lbl = side_h.split()[-1]
    if gap >= 15:
        tag = f"<span style='color:#FBBF24;font-weight:700;'>🔥 {gap}% GAP → {lean}</span>"
    elif gap >= 8:
        tag = f"<span style='color:#38BDF8;font-weight:600;'>⚡ {gap}% Lean → {lean}</span>"
    else:
        tag = f"<span style='color:#94A3B8;'>{gap}% Gap</span>"
    return (
        f"<div><b>{name}:</b> {a_lbl} {tix_a}% Tix / {mon_a}% $ &nbsp;•&nbsp; "
        f"{h_lbl} {100-tix_a}% Tix / {100-mon_a}% $ &nbsp;|&nbsp; {tag}</div>"
    )

def smart_match_team(raw_name, games_list):
    tk = re.sub(r"^(Moneyline|Spread|Puck Line|Point Spread|Run Line|Total|Selection|Odds|Handle|Bets|Gap)\s+", "", raw_name.strip(), flags=re.I).strip().lower()
    tk = tk.replace("’", "'")
    if len(tk) < 3:
        return None
    tk_last = tk.split()[-1]
    for idx, gm in enumerate(games_list):
        aw = gm.get("away", "").lower().replace("’", "'")
        hm = gm.get("home", "").lower().replace("’", "'")
        aw_last = aw.split()[-1] if aw else ""
        hm_last = hm.split()[-1] if hm else ""
        if tk in aw or aw in tk or (aw_last and tk_last == aw_last):
            return str(gm.get("id", idx)), True
        if tk in hm or hm in tk or (hm_last and tk_last == hm_last):
            return str(gm.get("id", idx)), False
    return None

def parse_cleatz_and_tables(raw_text, games_list, store):
    updated_ids = set()
    norm_txt = raw_text.replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-")
    clean = re.sub(r"\s+", " ", norm_txt)

    row_pat = re.compile(
        r"([A-Z][a-zA-Z0-9\.'’&\-\s]{2,34}?)\s+(?:([+-]\d{1,2}(?:\.5)?)\s+)?(?:([+-]\d{3,4})\s+)?(\d{1,3})%\s+(\d{1,3})%"
    )
    for m in row_pat.finditer(clean):
        seg = m.group(0)
        if "Source odds" in seg or "Bet %" in seg or "Handle %" in seg:
            continue
        res = smart_match_team(m.group(1), games_list)
        if not res:
            continue
        gid, is_aw = res
        sp_str, odds_str, han_pct, bet_pct = m.group(2), m.group(3), int(m.group(4)), int(m.group(5))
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
        store[gid] = cur
        updated_ids.add(gid)

    tot_pat = re.compile(r"Over\s+(\d{1,3}(?:\.5)?)\s+(?:[+-]\d{3,4}\s+)?(\d{1,3})%\s+(\d{1,3})%")
    for tm in tot_pat.finditer(clean):
        if "Source odds" in clean[tm.end():tm.end()+25]:
            continue
        tot_num, th_pct, tb_pct = float(tm.group(1)), int(tm.group(2)), int(tm.group(3))
        before = clean[max(0, tm.start() - 500):tm.start()].lower().replace("’", "'")
        for idx, gm in enumerate(games_list):
            aw_last = gm.get("away", "").lower().split()[-1] if gm.get("away") else ""
            hm_last = gm.get("home", "").lower().split()[-1] if gm.get("home") else ""
            if (aw_last and aw_last in before) or (hm_last and hm_last in before):
                gid = str(gm.get("id", idx))
                cur = store.get(gid, {"sp_b": 50, "sp_m": 50, "tot_b": 50, "tot_m": 50, "ml_b": 50, "ml_m": 50})
                cur["cur_tot"], cur["tot_b"], cur["tot_m"] = tot_num, tb_pct, th_pct
                store[gid] = cur
                updated_ids.add(gid)

    return len(updated_ids)

with st.expander("📋 Quick-Paste Cleatz / VSiN / DraftKings Splits (Updates Splits + Odds)"):
    raw_txt = st.text_area("Copy & paste splits text from Cleatz, VSiN, or DK Network here:", height=100)
    if st.button("⚡ Apply Pasted Splits & Odds", use_container_width=True) and raw_txt.strip():
        cnt = parse_cleatz_and_tables(raw_txt, all_g, sp_data)
        json.dump(sp_data, open(SP_FILE, "w"))
        sync_gaps_to_tracker(all_g, sp_data)
        if cnt > 0:
            st.success(f"Updated splits, odds & individual gaps for {cnt} game(s)!")
        else:
            st.warning("No matching game found—click ⚡ Scan Now first so today's full slate is loaded.")
        st.rerun()

with st.expander("✏️ Manual Entry (Edit Odds + Ticket % & Money %)"):
    team_list = [g for g in all_g if g.get("league") in ("NFL", "NBA", "NHL", "MLB", "NCAAF", "NCAAB")]
    if team_list:
        labels = [f"{g['league']} • {g['away']} vs {g['home']}" for g in team_list]
        pick = st.selectbox("Choose Game", range(len(team_list)), format_func=lambda i: labels[i])
        g_sel = team_list[pick]
        gid = str(g_sel.get("id", pick))
        cur = sp_data.get(gid, {})
        o1, o2, o3, o4 = st.columns(4)
        with o1: in_sp = st.number_input("Home Spread", value=float(cur.get("cur_sp", g_sel["current_spread"])), step=0.5)
        with o2: in_tot = st.number_input("Total (O/U)", value=float(cur.get("cur_tot", g_sel["current_total"])), step=0.5)
        with o3: in_mla = st.number_input("Away ML", value=int(cur.get("cur_mla", g_sel["ml_away"])), step=5)
        with o4: in_mlh = st.number_input("Home ML", value=int(cur.get("cur_mlh", g_sel["ml_home"])), step=5)
        c1, c2 = st.columns(2)
        with c1:
            sb = st.number_input("Spread Tickets %", 0, 100, int(cur.get("sp_b", 50)))
            tb = st.number_input("Over Tickets %", 0, 100, int(cur.get("tot_b", 50)))
            mb = st.number_input("ML Tickets %", 0, 100, int(cur.get("ml_b", 50)))
        with c2:
            sm = st.number_input("Spread Money ($) %", 0, 100, int(cur.get("sp_m", 50)))
            tm = st.number_input("Over Money ($) %", 0, 100, int(cur.get("tot_m", 50)))
            mm = st.number_input("ML Money ($) %", 0, 100, int(cur.get("ml_m", 50)))
        if st.button("💾 Save Odds & Splits to Game Card", use_container_width=True, type="primary"):
            sp_data[gid] = {"sp_b": sb, "sp_m": sm, "tot_b": tb, "tot_m": tm, "ml_b": mb, "ml_m": mm, "cur_sp": in_sp, "cur_tot": in_tot, "cur_mla": in_mla, "cur_mlh": in_mlh}
            json.dump(sp_data, open(SP_FILE, "w"))
            sync_gaps_to_tracker(all_g, sp_data)
            st.rerun()

with st.expander("💾 Backup & Restore Splits File (Survives App Updates)"):
    bk1, bk2 = st.columns(2)
    with bk1:
        st.download_button("📥 Download Splits Backup", json.dumps(sp_data, indent=2), "splits_backup.json", "application/json", use_container_width=True)
    with bk2:
        up_bk = st.file_uploader("📤 Upload Splits Backup", type=["json"], label_visibility="collapsed")
        if up_bk is not None:
            restored = json.load(up_bk)
            json.dump(restored, open(SP_FILE, "w"))
            sync_gaps_to_tracker(all_g, restored)
            st.success("Splits restored!")
            st.rerun()

PART6_DONE = True

def fmt_mkt(name, tix_a, mon_a, side_a, side_h):
    diff = mon_a - tix_a
    gap = abs(diff)
    lean = side_a if diff > 0 else side_h
    a_lbl = side_a.split()[-1]
    h_lbl = side_h.split()[-1]
    if gap >= 15:
        tag = f"<span style='color:#FBBF24;font-weight:700;'>🔥 {gap}% GAP → {lean}</span>"
    elif gap >= 8:
        tag = f"<span style='color:#38BDF8;font-weight:600;'>⚡ {gap}% Lean → {lean}</span>"
    else:
        tag = f"<span style='color:#94A3B8;'>{gap}% Gap</span>"
    return (
        f"<div><b>{name}:</b> {a_lbl} {tix_a}% Tix / {mon_a}% $ &nbsp;•&nbsp; "
        f"{h_lbl} {100-tix_a}% Tix / {100-mon_a}% $ &nbsp;|&nbsp; {tag}</div>"
    )

def smart_match_team(raw_name, games_list):
    tk = re.sub(r"^(Moneyline|Spread|Puck Line|Point Spread|Run Line|Total|Selection|Odds|Handle|Bets|Gap)\s+", "", raw_name.strip(), flags=re.I).strip().lower()
    tk = tk.replace("’", "'")
    if len(tk) < 3:
        return None
    tk_last = tk.split()[-1]
    for idx, gm in enumerate(games_list):
        aw = gm.get("away", "").lower().replace("’", "'")
        hm = gm.get("home", "").lower().replace("’", "'")
        aw_last = aw.split()[-1] if aw else ""
        hm_last = hm.split()[-1] if hm else ""
        if tk in aw or aw in tk or (aw_last and tk_last == aw_last):
            return str(gm.get("id", idx)), True
        if tk in hm or hm in tk or (hm_last and tk_last == hm_last):
            return str(gm.get("id", idx)), False
    return None

def parse_cleatz_and_tables(raw_text, games_list, store):
    updated_ids = set()
    norm_txt = raw_text.replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-")
    lines = [ln.strip() for ln in norm_txt.splitlines() if ln.strip()]

    # Group stacked cell lines into horizontal rows (stopping immediately at the next team/header)
    rows = []
    cur_row = []
    for ln in lines:
        is_header = ln.lower() in ("moneyline", "spread", "total", "puck line", "point spread", "run line", "selection", "odds", "handle", "bets", "gap")
        starts_with_team = bool(re.match(r"^[A-Z][a-zA-Z0-9\.'’&\-\s]{2,}", ln)) and not ln.lower().startswith(("source odds", "bet %", "handle %"))
        if is_header:
            if cur_row: rows.append(" ".join(cur_row)); cur_row = []
            continue
        if starts_with_team and cur_row:
            rows.append(" ".join(cur_row))
            cur_row = [ln]
        else:
            cur_row.append(ln)
    if cur_row:
        rows.append(" ".join(cur_row))

    last_gid = None
    for r_str in rows:
        # Check Total Row first: Over 215.5 [-111] 73% 59%
        tm = re.match(r"^Over\s+(\d{1,3}(?:\.5)?)\s+(?:[+-]\d{3,4}\s+)?(\d{1,3})%\s+(\d{1,3})%", r_str, flags=re.I)
        if tm and last_gid:
            tot_num, th_pct, tb_pct = float(tm.group(1)), int(tm.group(2)), int(tm.group(3))
            cur = store.get(last_gid, {"sp_b": 50, "sp_m": 50, "tot_b": 50, "tot_m": 50, "ml_b": 50, "ml_m": 50})
            cur["cur_tot"], cur["tot_b"], cur["tot_m"] = tot_num, tb_pct, th_pct
            store[last_gid] = cur
            updated_ids.add(last_gid)
            continue

        # Team Row (strictly left-to-right): Team [+/-Spread] [+/-Odds] Handle% Bets%
        rm = re.match(r"^([A-Z][a-zA-Z0-9\.'’&\-\s]{2,34}?)\s+(?:([+-]\d{1,2}(?:\.5)?)\s+)?(?:([+-]\d{3,4})\s+)?(\d{1,3})%\s+(\d{1,3})%", r_str)
        if not rm:
            continue
        res = smart_match_team(rm.group(1), games_list)
        if not res:
            continue
        gid, is_aw = res
        last_gid = gid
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
        store[gid] = cur
        updated_ids.add(gid)

    return len(updated_ids)

with st.expander("📋 Quick-Paste Cleatz / VSiN / DraftKings Splits (Updates Splits + Odds)"):
    raw_txt = st.text_area("Copy & paste splits text from Cleatz, VSiN, or DK Network here:", height=100)
    if st.button("⚡ Apply Pasted Splits & Odds", use_container_width=True) and raw_txt.strip():
        cnt = parse_cleatz_and_tables(raw_txt, all_g, sp_data)
        json.dump(sp_data, open(SP_FILE, "w"))
        sync_gaps_to_tracker(all_g, sp_data)
        if cnt > 0:
            st.success(f"Updated splits, odds & individual gaps for {cnt} game(s)!")
        else:
            st.warning("No matching game found—click ⚡ Scan Now first so today's full slate is loaded.")
        st.rerun()

with st.expander("✏️ Manual Entry (Edit Odds + Ticket % & Money %)"):
    team_list = [g for g in all_g if g.get("league") in ("NFL", "NBA", "NHL", "MLB", "NCAAF", "NCAAB")]
    if team_list:
        labels = [f"{g['league']} • {g['away']} vs {g['home']}" for g in team_list]
        pick = st.selectbox("Choose Game", range(len(team_list)), format_func=lambda i: labels[i])
        g_sel = team_list[pick]
        gid = str(g_sel.get("id", pick))
        cur = sp_data.get(gid, {})
        o1, o2, o3, o4 = st.columns(4)
        with o1: in_sp = st.number_input("Home Spread", value=float(cur.get("cur_sp", g_sel["current_spread"])), step=0.5)
        with o2: in_tot = st.number_input("Total (O/U)", value=float(cur.get("cur_tot", g_sel["current_total"])), step=0.5)
        with o3: in_mla = st.number_input("Away ML", value=int(cur.get("cur_mla", g_sel["ml_away"])), step=5)
        with o4: in_mlh = st.number_input("Home ML", value=int(cur.get("cur_mlh", g_sel["ml_home"])), step=5)
        c1, c2 = st.columns(2)
        with c1:
            sb = st.number_input("Spread Tickets %", 0, 100, int(cur.get("sp_b", 50)))
            tb = st.number_input("Over Tickets %", 0, 100, int(cur.get("tot_b", 50)))
            mb = st.number_input("ML Tickets %", 0, 100, int(cur.get("ml_b", 50)))
        with c2:
            sm = st.number_input("Spread Money ($) %", 0, 100, int(cur.get("sp_m", 50)))
            tm = st.number_input("Over Money ($) %", 0, 100, int(cur.get("tot_m", 50)))
            mm = st.number_input("ML Money ($) %", 0, 100, int(cur.get("ml_m", 50)))
        if st.button("💾 Save Odds & Splits to Game Card", use_container_width=True, type="primary"):
            sp_data[gid] = {"sp_b": sb, "sp_m": sm, "tot_b": tb, "tot_m": tm, "ml_b": mb, "ml_m": mm, "cur_sp": in_sp, "cur_tot": in_tot, "cur_mla": in_mla, "cur_mlh": in_mlh}
            json.dump(sp_data, open(SP_FILE, "w"))
            sync_gaps_to_tracker(all_g, sp_data)
            st.rerun()

with st.expander("💾 Backup & Restore Splits File (Survives App Updates)"):
    bk1, bk2 = st.columns(2)
    with bk1:
        st.download_button("📥 Download Splits Backup", json.dumps(sp_data, indent=2), "splits_backup.json", "application/json", use_container_width=True)
    with bk2:
        up_bk = st.file_uploader("📤 Upload Splits Backup", type=["json"], label_visibility="collapsed")
        if up_bk is not None:
            restored = json.load(up_bk)
            json.dump(restored, open(SP_FILE, "w"))
            sync_gaps_to_tracker(all_g, restored)
            st.success("Splits restored!")
            st.rerun()

PART6_DONE = True



PART7_DONE = True

with st.expander("💾 Backup & Restore Individual Gap Win/Loss History"):
    g_bk1, g_bk2 = st.columns(2)
    with g_bk1:
        if os.path.exists(GAP_STATS_FILE):
            st.download_button(
                "📥 Download Gap History Backup",
                open(GAP_STATS_FILE).read(),
                "individual_gap_history_backup.csv",
                "text/csv",
                use_container_width=True,
            )
        else:
            st.caption("No finished gap games saved yet.")
    with g_bk2:
        up_gap = st.file_uploader("📤 Upload Gap History Backup", type=["csv"], label_visibility="collapsed")
        if up_gap is not None:
            new_df = pd.read_csv(up_gap)
            old_df = pd.read_csv(GAP_STATS_FILE) if os.path.exists(GAP_STATS_FILE) else pd.DataFrame()
            merged = pd.concat([old_df, new_df], ignore_index=True).drop_duplicates(subset=["uid"])
            merged.to_csv(GAP_STATS_FILE, index=False)
            st.success("Individual gap history restored!")
            st.rerun()

PART8_DONE = True

PROPS_FILE = "data/live_props.json"
PROP_SP_FILE = "data/prop_splits.json"
PROP_HIST_FILE = "data/prop_results_history.csv"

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
            lg_games = [g for g in games_list if g.get("league") == lg and g.get("state") != "post"][:6]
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
                            o_line = old.get("open_line", ov_pt)
                            props_out.append({
                                "pid": pid, "game_id": g["id"], "league": lg, "matchup": f"{g['away']} @ {g['home']}",
                                "player": pl, "stat": m_lbl, "open_line": o_line, "line": ov_pt,
                                "over_odds": ov_od, "under_odds": un_od, "actual": None, "status": "PENDING",
                            })
                except Exception:
                    pass
    if not props_out and prev_props:
        props_out = list(prev_props.values())
    payload = {"updated_ct": datetime.now(CT).strftime("%b %d • %I:%M %p CT"), "props": props_out}
    json.dump(payload, open(PROPS_FILE, "w"))
    return payload

PART9_DONE = True

PROPS_FILE = "data/live_props.json"
PROP_SP_FILE = "data/prop_splits.json"
PROP_HIST_FILE = "data/prop_results_history.csv"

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
            lg_games = [g for g in games_list if g.get("league") == lg and g.get("state") != "post"][:6]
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
                            o_line = old.get("open_line", ov_pt)
                            props_out.append({
                                "pid": pid, "game_id": g["id"], "league": lg, "matchup": f"{g['away']} @ {g['home']}",
                                "player": pl, "stat": m_lbl, "open_line": o_line, "line": ov_pt,
                                "over_odds": ov_od, "under_odds": un_od, "actual": None, "status": "PENDING",
                            })
                except Exception:
                    pass
    if not props_out and prev_props:
        props_out = list(prev_props.values())
    payload = {"updated_ct": datetime.now(CT).strftime("%b %d • %I:%M %p CT"), "props": props_out}
    json.dump(payload, open(PROPS_FILE, "w"))
    return payload

PART9_DONE = True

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
        st.subheader("🎯 Live Player Props & Sharp Splits")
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
        st.info("Tap **🎯 Scan Live Props** above (requires ODDS_API_KEY) or add/paste props using the drawers below.")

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

        st.markdown(f"""
        <div class='card' style='display:flex;justify-content:space-between;align-items:center;gap:14px;flex-wrap:wrap;'>
            <div style='flex:1.2;min-width:240px;'>
                <b>{p.get('league','')} • {p.get('matchup','')}</b> &nbsp;|&nbsp; <span style='color:{v_col};font-weight:700;'>{verd} • {lean_side} {c_line} ({hit_p}%)</span><br>
                <span style='font-size:1.05rem;font-weight:700;'>{p.get('player','')} — {p.get('stat','')}</span><br>
                <span style='font-size:0.82rem;color:#38BDF8;'>Line: Open {o_line} → {c_line} | Over {ov_od:+d} / Under {un_od:+d}{act_str}</span>
            </div>
            <div style='flex:1;min-width:240px;background:#0B111E;padding:8px 12px;border-radius:10px;border:1px solid #1E293B;font-size:0.8rem;'>
                <b>Over/Under Splits:</b> Tix {ov_b}%/{100-ov_b}% • Money {ov_m}%/{100-ov_m}%<br>
                <span style='color:#FBBF24;font-weight:700;'>{gap_tag}</span>
            </div>
        </div>
        """, unsafe_allow_html=True)

    with st.expander("➕ Add / Edit Player Prop & Splits (Plus Final Stat Grading)"):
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
        with ps1: p_ob = st.number_input("Over Tickets %", 0, 100, 50, key="add_p_ob")
        with ps2: p_om = st.number_input("Over Money ($) %", 0, 100, 50, key="add_p_om")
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

PART10_DONE = True

PRED_COMPARE_FILE = "data/predicted_vs_actual_scores.csv"

def project_game_scores(g, sv):
    lg = g.get("league", "")
    c_sp = float(sv["cur_sp"]) if "cur_sp" in sv else float(g.get("current_spread", 0))
    c_tot = float(sv["cur_tot"]) if "cur_tot" in sv else float(g.get("current_total", 0))
    if c_tot <= 0:
        defaults = {"NFL": 44.5, "NBA": 224.5, "NHL": 6.0, "MLB": 8.5, "NCAAF": 52.5, "NCAAB": 144.5}
        c_tot = defaults.get(lg, 0.0)
    if c_tot <= 0:
        return None

    # Adjust projected total & margin slightly using sharp handle-vs-ticket gaps
    sp_gap = (sv.get("sp_m", 50) - sv.get("sp_b", 50)) / 100.0
    tot_gap = (sv.get("tot_m", 50) - sv.get("tot_b", 50)) / 100.0
    adj_tot = round(c_tot + (tot_gap * 4.5), 1)
    adj_home_margin = round((-c_sp) - (sp_gap * 3.0), 1)

    proj_h = round(max(0.0, (adj_tot + adj_home_margin) / 2.0), 1)
    proj_a = round(max(0.0, (adj_tot - adj_home_margin) / 2.0), 1)

    if lg == "MLB":
        # 9 innings weighted slightly toward early/middle innings
        w = [0.12, 0.11, 0.12, 0.12, 0.11, 0.11, 0.11, 0.10, 0.10]
        a_segs = [round(proj_a * x, 1) for x in w]
        h_segs = [round(proj_h * x, 1) for x in w]
        seg_str = f"Proj Innings: Away [{'-'.join(str(x) for x in a_segs)}] vs Home [{'-'.join(str(x) for x in h_segs)}]"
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

def log_predicted_vs_actual(games_list, store):
    existing = pd.read_csv(PRED_COMPARE_FILE) if os.path.exists(PRED_COMPARE_FILE) else pd.DataFrame()
    done_ids = set(existing["game_id"].astype(str)) if (not existing.empty and "game_id" in existing.columns) else set()
    new_rows = []
    now_ct = datetime.now(CT)
    for idx, g in enumerate(games_list):
        if g.get("state") != "post":
            continue
        gid = str(g.get("id", idx))
        if gid in done_ids:
            continue
        sv = store.get(gid, {})
        proj = project_game_scores(g, sv)
        if not proj:
            continue
        a_sc, h_sc = float(g.get("a_score", 0)), float(g.get("h_score", 0))
        act_tot = a_sc + h_sc
        _, best_pick, dyn_verd, dyn_prob, grade, sp_diff, tot_diff, ml_diff = evaluate_game_pick(g, sv)
        new_rows.append({
            "game_id": gid,
            "date": now_ct.strftime("%Y-%m-%d"),
            "league": g["league"],
            "matchup": f"{g['away']} @ {g['home']}",
            "pred_final": f"{proj['proj_a']}-{proj['proj_h']} (Tot {proj['proj_tot']})",
            "actual_final": f"{int(a_sc)}-{int(h_sc)} (Tot {int(act_tot)})",
            "total_diff_err": round(abs(act_tot - proj["proj_tot"]), 1),
            "pred_splits": proj["seg_str"],
            "actual_splits": g.get("linescore", ""),
            "model_pick": best_pick,
            "verdict": dyn_verd,
            "sharp_gaps": f"Sp:{abs(sp_diff)}% | Tot:{abs(tot_diff)}% | ML:{abs(ml_diff)}%",
            "pick_result": grade,
        })
    if new_rows:
        pd.concat([existing, pd.DataFrame(new_rows)], ignore_index=True).to_csv(PRED_COMPARE_FILE, index=False)

log_predicted_vs_actual(all_g, sp_data)

PART11_DONE = True

with t_games:
    with st.expander("🔮 Model Score Projections (Final Score + Quarter / Period / Inning Breakdown)", expanded=False):
        proj_games = [g for g in all_g if (lg_filter == "ALL" or g["league"] == lg_filter) and g["league"] in ("NFL", "NBA", "NHL", "MLB", "NCAAF", "NCAAB")]
        if not proj_games:
            st.info("No team games in this filter.")
        for idx_p, g in enumerate(proj_games[:30]):
            gid = str(g.get("id", idx_p))
            sv = sp_data.get(gid, {})
            proj = project_game_scores(g, sv)
            if not proj:
                continue
            _, best_pick, dyn_verd, dyn_prob, _, _, _, _ = evaluate_game_pick(g, sv)
            act_ls = f"<br><span style='color:#34D399;'>✅ Actual: {g.get('a_score','0')}-{g.get('h_score','0')} | {g.get('linescore','')}</span>" if g.get("state") in ("in", "post") else ""
            st.markdown(f"""
            <div class='card' style='padding:10px 12px;margin-bottom:6px;'>
                <b>{g['league']} • {g['away']} vs {g['home']}</b> &nbsp;|&nbsp; <span style='color:#38BDF8;font-weight:700;'>{dyn_verd}: {best_pick} ({dyn_prob}%)</span><br>
                <span style='color:#FBBF24;font-size:0.86rem;font-weight:600;'>{proj['summary']}</span>{act_ls}
            </div>
            """, unsafe_allow_html=True)

with t_track:
    st.divider()
    st.subheader("🔮 Predicted vs. Actual Final Score & Quarter/Period/Inning Comparison")
    if os.path.exists(PRED_COMPARE_FILE):
        cdf = pd.read_csv(PRED_COMPARE_FILE)
        if not cdf.empty:
            avg_err = round(float(cdf["total_diff_err"].mean()), 1) if "total_diff_err" in cdf.columns else 0.0
            c_m1, c_m2 = st.columns(2)
            c_m1.metric("Games Compared (Pred vs Actual)", len(cdf))
            c_m2.metric("Avg Total Points/Goals/Runs Error", f"±{avg_err}")
            st.dataframe(cdf, use_container_width=True, hide_index=True)
            st.download_button("📥 Export Predicted vs. Actual Comparison (CSV)", cdf.to_csv(index=False), "Predicted_vs_Actual_Scores.csv", "text/csv")
    else:
        st.info("Completed games automatically compare Predicted vs. Actual final scores & quarter/period/inning splits here.")

with st.expander("💾 Backup & Restore Predicted vs. Actual Comparison History"):
    p_bk1, p_bk2 = st.columns(2)
    with p_bk1:
        if os.path.exists(PRED_COMPARE_FILE):
            st.download_button(
                "📥 Download Comparison History",
                open(PRED_COMPARE_FILE).read(),
                "predicted_vs_actual_backup.csv",
                "text/csv",
                use_container_width=True,
            )
        else:
            st.caption("No comparison games saved yet.")
    with p_bk2:
        up_cmp = st.file_uploader("📤 Upload Comparison History", type=["csv"], label_visibility="collapsed")
        if up_cmp is not None:
            new_cdf = pd.read_csv(up_cmp)
            old_cdf = pd.read_csv(PRED_COMPARE_FILE) if os.path.exists(PRED_COMPARE_FILE) else pd.DataFrame()
            merged_cdf = pd.concat([old_cdf, new_cdf], ignore_index=True).drop_duplicates(subset=["game_id"])
            merged_cdf.to_csv(PRED_COMPARE_FILE, index=False)
            st.success("Comparison history restored!")
            st.rerun()

# === OPEN ADD-ON HOOK: Paste future modules directly below PART12_DONE = True ===
PART12_DONE = True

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

with st.expander("💾 Backup & Restore Final Results History (Full Week+ Archive)"):
    h_bk1, h_bk2 = st.columns(2)
    with h_bk1:
        if os.path.exists(HISTORY_FILE):
            st.download_button(
                "📥 Download Final Results CSV",
                open(HISTORY_FILE).read(),
                "Final_Results_History.csv",
                "text/csv",
                use_container_width=True,
            )
        else:
            st.caption("Click ⚡ Scan Now to populate final results.")
    with h_bk2:
        up_hist = st.file_uploader("📤 Restore Final Results CSV", type=["csv"], label_visibility="collapsed")
        if up_hist is not None:
            new_hdf = pd.read_csv(up_hist)
            old_hdf = pd.read_csv(HISTORY_FILE) if os.path.exists(HISTORY_FILE) else pd.DataFrame()
            merged_hdf = pd.concat([old_hdf, new_hdf], ignore_index=True).drop_duplicates(subset=["game_id"])
            merged_hdf.to_csv(HISTORY_FILE, index=False)
            st.success(f"Restored {len(merged_hdf)} final games!")
            st.rerun()

PART13_DONE = True

def fmt_mkt(name, tix_a, mon_a, side_a, side_h):
    diff = mon_a - tix_a
    gap = abs(diff)
    lean = side_a if diff > 0 else side_h
    a_lbl = side_a.split()[-1]
    h_lbl = side_h.split()[-1]
    if gap >= 15:
        tag = f"<span style='color:#FBBF24;font-weight:700;'>🔥 {gap}% GAP → {lean}</span>"
    elif gap >= 8:
        tag = f"<span style='color:#38BDF8;font-weight:600;'>⚡ {gap}% Lean → {lean}</span>"
    else:
        tag = f"<span style='color:#94A3B8;'>{gap}% Gap</span>"
    return (
        f"<div><b>{name}:</b> {a_lbl} {tix_a}% Tix / {mon_a}% $ &nbsp;•&nbsp; "
        f"{h_lbl} {100-tix_a}% Tix / {100-mon_a}% $ &nbsp;|&nbsp; {tag}</div>"
    )

def smart_match_team(raw_name, games_list):
    tk = re.sub(r"^(Moneyline|Spread|Puck Line|Point Spread|Run Line|Total|Selection|Odds|Handle|Bets|Gap)\s+", "", raw_name.strip(), flags=re.I).strip().lower()
    tk = tk.replace("’", "'")
    if len(tk) < 3:
        return None
    tk_last = tk.split()[-1]
    for idx, gm in enumerate(games_list):
        aw = gm.get("away", "").lower().replace("’", "'")
        hm = gm.get("home", "").lower().replace("’", "'")
        aw_last = aw.split()[-1] if aw else ""
        hm_last = hm.split()[-1] if hm else ""
        if tk in aw or aw in tk or (aw_last and tk_last == aw_last):
            return str(gm.get("id", idx)), True
        if tk in hm or hm in tk or (hm_last and tk_last == hm_last):
            return str(gm.get("id", idx)), False
    return None

def parse_cleatz_and_tables(raw_text, games_list, store):
    updated_ids = set()
    norm_txt = raw_text.replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-")
    clean = re.sub(r"\s+", " ", norm_txt)

    row_pat = re.compile(
        r"([A-Z][a-zA-Z0-9\.'’&\-\s]{2,34}?)\s+(?:([+-]\d{1,2}(?:\.5)?)\s+)?(?:([+-]\d{3,4})\s+)?(\d{1,3})%\s+(\d{1,3})%"
    )
    for m in row_pat.finditer(clean):
        seg = m.group(0)
        if "Source odds" in seg or "Bet %" in seg or "Handle %" in seg:
            continue
        res = smart_match_team(m.group(1), games_list)
        if not res:
            continue
        gid, is_aw = res
        sp_str, odds_str, han_pct, bet_pct = m.group(2), m.group(3), int(m.group(4)), int(m.group(5))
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
        store[gid] = cur
        updated_ids.add(gid)

    tot_pat = re.compile(r"Over\s+(\d{1,3}(?:\.5)?)\s+(?:[+-]\d{3,4}\s+)?(\d{1,3})%\s+(\d{1,3})%")
    for tm in tot_pat.finditer(clean):
        if "Source odds" in clean[tm.end():tm.end()+25]:
            continue
        tot_num, th_pct, tb_pct = float(tm.group(1)), int(tm.group(2)), int(tm.group(3))
        before = clean[max(0, tm.start() - 500):tm.start()].lower().replace("’", "'")
        for idx, gm in enumerate(games_list):
            aw_last = gm.get("away", "").lower().split()[-1] if gm.get("away") else ""
            hm_last = gm.get("home", "").lower().split()[-1] if gm.get("home") else ""
            if (aw_last and aw_last in before) or (hm_last and hm_last in before):
                gid = str(gm.get("id", idx))
                cur = store.get(gid, {"sp_b": 50, "sp_m": 50, "tot_b": 50, "tot_m": 50, "ml_b": 50, "ml_m": 50})
                cur["cur_tot"], cur["tot_b"], cur["tot_m"] = tot_num, tb_pct, th_pct
                store[gid] = cur
                updated_ids.add(gid)

    return len(updated_ids)

PART14_DONE = True
















