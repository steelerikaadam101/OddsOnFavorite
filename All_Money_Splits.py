import json
import math
import os
import re
import sys
import streamlit as st

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)
if os.getcwd() not in sys.path:
    sys.path.insert(0, os.getcwd())

st.set_page_config(page_title="All Money Splits", page_icon="📊", layout="wide")
st.markdown("""
<style>
.stApp { background:#0B0F19; color:#F1F5F9; }
.split-box { background:#131A2A; border:1px solid #1E293B; border-radius:10px; padding:10px 12px; margin-bottom:8px; }
</style>
""", unsafe_allow_html=True)

from scanner import run_scan
from splits_feed import (
    LEAGUE_SLUGS,
    CITY_ALIASES,
    load_manual,
    save_manual,
    pull_vsin_dk_cleatz,
    match_game_to_feed,
)

SLATE_FILE = "data/live_slate.json"

def safe_int(val, default=50):
    try:
        if val is None:
            return default
        cleaned = str(val).replace("%", "").strip()
        if cleaned == "" or cleaned.lower() == "nan":
            return default
        num = float(cleaned)
        if math.isnan(num) or math.isinf(num):
            return default
        return max(0, min(100, int(round(num))))
    except Exception:
        return default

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

def normalize_team_name(name):
    tk = str(name or "").strip().lower().replace("’", "'")
    parts = tk.split()
    if parts and parts[0] in CITY_ALIASES:
        tk = f"{CITY_ALIASES[parts[0]]} {' '.join(parts[1:])}".strip()
    return tk

def smart_match_game(raw_name, games_list, active_lg="ALL"):
    tk = re.sub(r"^(Moneyline|Spread|Puck Line|Point Spread|Run Line|Total|Selection|Odds|Handle|Bets|Gap)\s+", "", str(raw_name or "").strip(), flags=re.I).strip().lower().replace("’", "'")
    if len(tk) < 3:
        return None
    parts = tk.split()
    if parts[0] in CITY_ALIASES:
        tk = f"{CITY_ALIASES[parts[0]]} {' '.join(parts[1:])}".strip()
    tk_last = tk.split()[-1]

    ordered = sorted(enumerate(games_list), key=lambda x: 0 if (active_lg != "ALL" and isinstance(x[1], dict) and str(x[1].get("league") or "").upper() == active_lg) else 1)
    for idx, gm in ordered:
        if not isinstance(gm, dict):
            continue
        aw = str(gm.get("away") or "").lower().replace("’", "'")
        hm = str(gm.get("home") or "").lower().replace("’", "'")
        if aw and (tk in aw or aw in tk):
            return str(gm.get("id", idx)), True
        if hm and (tk in hm or hm in tk):
            return str(gm.get("id", idx)), False
    for idx, gm in ordered:
        if not isinstance(gm, dict):
            continue
        aw = str(gm.get("away") or "").lower().replace("’", "'")
        hm = str(gm.get("home") or "").lower().replace("’", "'")
        if aw and len(tk_last) >= 4 and tk_last == aw.split()[-1]:
            return str(gm.get("id", idx)), True
        if hm and len(tk_last) >= 4 and tk_last == hm.split()[-1]:
            return str(gm.get("id", idx)), False
    return None

def apply_pasted_table(raw_text, games_list, store, active_lg="ALL"):
    updated_ids = set()
    norm_txt = raw_text.replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-")
    lines = [ln.strip() for ln in norm_txt.splitlines() if ln.strip()]
    rows, cur_row = [], []
    headers = {"moneyline", "spread", "total", "puck line", "point spread", "run line", "selection", "odds", "handle", "bets", "gap"}

    for ln in lines:
        low = ln.lower()
        if low in headers:
            if cur_row:
                rows.append(" ".join(cur_row))
                cur_row = []
            continue
        is_new = low.startswith(("over ", "under ")) or (bool(re.match(r"^[A-Z][a-zA-Z0-9\.'’&\-\s]{2,}", ln)) and not low.startswith(("source odds", "bet %", "handle %")))
        if is_new and cur_row:
            rows.append(" ".join(cur_row))
            cur_row = [ln]
        else:
            cur_row.append(ln)
    if cur_row:
        rows.append(" ".join(cur_row))

    last_gid = None
    for r_str in rows:
        tm = re.match(r"^Over\s+(\d{1,3}(?:\.5)?)\s+(?:[+-]\d{3,4}\s+)?(\d{1,3})%\s+(\d{1,3})%", r_str, flags=re.I)
        if tm and last_gid:
            cur = store.get(last_gid, {"sp_b": 50, "sp_m": 50, "tot_b": 50, "tot_m": 50, "ml_b": 50, "ml_m": 50})
            cur["cur_tot"], cur["tot_m"], cur["tot_b"] = safe_float(tm.group(1)), safe_int(tm.group(2), 50), safe_int(tm.group(3), 50)
            cur["source"], cur["locked_manual"] = "PASTED (Handle Left • Bets Right)", True
            store[last_gid] = cur
            updated_ids.add(last_gid)
            continue

        um = re.match(r"^Under\s+(\d{1,3}(?:\.5)?)\s+(?:[+-]\d{3,4}\s+)?(\d{1,3})%\s+(\d{1,3})%", r_str, flags=re.I)
        if um and last_gid:
            cur = store.get(last_gid, {"sp_b": 50, "sp_m": 50, "tot_b": 50, "tot_m": 50, "ml_b": 50, "ml_m": 50})
            cur["cur_tot"], cur["tot_m"], cur["tot_b"] = safe_float(um.group(1)), 100 - safe_int(um.group(2), 50), 100 - safe_int(um.group(3), 50)
            cur["source"], cur["locked_manual"] = "PASTED (Handle Left • Bets Right)", True
            store[last_gid] = cur
            updated_ids.add(last_gid)
            continue

        rm = re.match(r"^([A-Z][a-zA-Z0-9\.'’&\-\s]{2,34}?)\s+(?:([+-]\d{1,2}(?:\.5)?)\s+)?(?:([+-]\d{3,4})\s+)?(\d{1,3})%\s+(\d{1,3})%", r_str)
        if not rm:
            continue
        res = smart_match_game(rm.group(1), games_list, active_lg)
        if not res:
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
        if not isinstance(gm, dict):
            continue
        gid = str(gm.get("id", idx))
        aw_str = str(gm.get("away") or "")
        hm_str = str(gm.get("home") or "")
        mkey = f"{aw_str.lower()}|{hm_str.lower()}"
        norm_mkey = f"{normalize_team_name(aw_str)}|{normalize_team_name(hm_str)}"
        if gid in store:
            store[mkey] = store[gid]
            store[norm_mkey] = store[gid]
    return len(updated_ids)

ALL_SPLITS_PART1_DONE = True

st.title("📊 All Money Splits (VSiN • DK • Cleatz)")
st.caption("Handle ($) % Left • Bets (Tickets) % Right • Synced across your live tracker & grader.")

force_pull = st.session_state.pop("force_splits_refresh", False)

c_top1, c_top2 = st.columns([3, 1])
with c_top1:
    lg_pick = st.radio("Select League", ["ALL", "NFL", "NBA", "NHL", "MLB", "NCAAF", "NCAAB"], horizontal=True)
with c_top2:
    if st.button("🔄 Sync Live Splits Now", use_container_width=True, type="primary"):
        st.session_state["force_splits_refresh"] = True
        with st.spinner("Refreshing live slate & splits..."):
            run_scan()
        st.rerun()

if not os.path.exists(SLATE_FILE):
    with st.spinner("Loading live slate from scanner.py..."):
        run_scan()

all_games = []
if os.path.exists(SLATE_FILE):
    try:
        with open(SLATE_FILE, "r") as f:
            payload = json.load(f)
            if isinstance(payload, dict):
                all_games = payload.get("games") or []
    except Exception:
        all_games = []

manual = load_manual()
active_lgs = {str(g.get("league") or "").upper() for g in all_games if isinstance(g, dict)} & set(LEAGUE_SLUGS.keys())
league_feeds = {lg: pull_vsin_dk_cleatz(lg, force_refresh=force_pull) for lg in active_lgs}
synced_count = 0

for idx, g in enumerate(all_games):
    if not isinstance(g, dict):
        continue
    lg = str(g.get("league") or "").upper()
    if lg not in LEAGUE_SLUGS:
        continue
    gid = str(g.get("id", idx))
    away_name = str(g.get("away") or "Away").strip() or "Away"
    home_name = str(g.get("home") or "Home").strip() or "Home"
    mkey = f"{away_name.lower()}|{home_name.lower()}"
    norm_mkey = f"{normalize_team_name(away_name)}|{normalize_team_name(home_name)}"

    existing = manual.get(gid) or manual.get(mkey) or manual.get(norm_mkey)
    if isinstance(existing, dict) and existing.get("locked_manual"):
        manual[gid] = existing
        manual[mkey] = existing
        manual[norm_mkey] = existing
        synced_count += 1
        continue

    matched, is_away = match_game_to_feed(away_name, home_name, league_feeds.get(lg, {}))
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
        manual[norm_mkey] = entry
        synced_count += 1

save_manual(manual)
st.info(f"📡 **Sync Status:** {synced_count} of {len(all_games)} games synced with live/pasted splits.")

with st.expander("📋 Quick-Paste VSiN / DraftKings / Cleatz Splits (Handle Left • Bets Right)", expanded=True):
    raw_paste = st.text_area("Copy & paste splits text from VSiN, DraftKings Network, or Cleatz here:", height=100)
    if st.button("⚡ Apply Pasted Splits", use_container_width=True, type="primary") and raw_paste.strip():
        applied = apply_pasted_table(raw_paste, all_games, manual, lg_pick)
        save_manual(manual)
        if applied > 0:
            st.success(f"Applied splits to {applied} game(s)!")
        else:
            st.warning("No matching game found—click 🔄 Sync Live Splits Now first.")
        st.rerun()

games = all_games if lg_pick == "ALL" else [g for g in all_games if isinstance(g, dict) and str(g.get("league") or "").upper() == lg_pick]

if not games:
    st.info("No games scheduled for this league right now—click **🔄 Sync Live Splits Now** above to refresh.")

for idx, g in enumerate(games):
    if not isinstance(g, dict):
        continue
    lg = str(g.get("league") or "").upper()
    if lg not in LEAGUE_SLUGS:
        continue
    gid = str(g.get("id", idx))
    away_name = str(g.get("away") or "Away").strip() or "Away"
    home_name = str(g.get("home") or "Home").strip() or "Home"
    aw_short = away_name.split()[-1]
    hm_short = home_name.split()[-1]
    mkey = f"{away_name.lower()}|{home_name.lower()}"
    norm_mkey = f"{normalize_team_name(away_name)}|{normalize_team_name(home_name)}"

    sv = manual.get(gid) or manual.get(mkey) or manual.get(norm_mkey) or {}
    if not isinstance(sv, dict):
        sv = {}
    src_label = sv.get("source", "50/50 Default")
    sm_val, sb_a = safe_int(sv.get("sp_m"), 50), safe_int(sv.get("sp_b"), 50)
    tm_val, tb_a = safe_int(sv.get("tot_m"), 50), safe_int(sv.get("tot_b"), 50)
    mm_val, mb_a = safe_int(sv.get("ml_m"), 50), safe_int(sv.get("ml_b"), 50)

    nv_a = safe_float(g.get("no_vig_away"), 50.0)
    nv_h = safe_float(g.get("no_vig_home"), 50.0)
    max_gap = max(abs(sm_val - sb_a), abs(tm_val - tb_a), abs(mm_val - mb_a))
    badge = f"🔥 {max_gap}% SHARP GAP" if max_gap >= 15 else (f"⚡ {max_gap}% Lean" if max_gap >= 8 else f"{max_gap}% Gap")

    with st.expander(f"{lg} • {away_name} vs {home_name} — {badge} [{src_label}]"):
        st.caption(f"No-Vig Fair Prob: {away_name} {nv_a}% / {home_name} {nv_h}% | Spread: {g.get('current_spread', 0)} | O/U: {g.get('current_total', 0)}")
        for label, side_a_lbl, side_h_lbl, m_a, b_a in [
            ("Spread", aw_short, hm_short, sm_val, sb_a),
            ("Total (O/U)", "Over", "Under", tm_val, tb_a),
            ("Moneyline", aw_short, hm_short, mm_val, mb_a),
        ]:
            m_h, b_h = 100 - m_a, 100 - b_a
            diff = m_a - b_a
            gap = abs(diff)
            lean_side = side_a_lbl if diff > 0 else (side_h_lbl if diff < 0 else "Even")
            tag = f"🔥 {gap}% GAP → {lean_side}" if gap >= 15 else (f"⚡ {gap}% Lean → {lean_side}" if gap >= 8 else f"{gap}% Gap")

            st.markdown(f"""
            <div style="margin:6px 0 10px 0; font-size:0.84rem;">
                <div style="display:flex; justify-content:space-between; flex-wrap:wrap; gap:6px;">
                    <span><b>{label}:</b> {side_a_lbl} {m_a}% Handle / {b_a}% Bets</span>
                    <span>{side_h_lbl} {m_h}% Handle / {b_h}% Bets &nbsp;|&nbsp; <b>{tag}</b></span>
                </div>
                <div style="width:100%; height:10px; background:#1E293B; border-radius:99px; overflow:hidden; display:flex; margin-top:4px;">
                    <div style="background:#38BDF8; height:100%; width:{m_a}%"></div>
                    <div style="background:#818CF8; height:100%; width:{m_h}%"></div>
                </div>
            </div>
            """, unsafe_allow_html=True)

        st.markdown(f"**✏️ Manual Entry ({away_name} / Over % — Handle Left • Bets Right):**")
        c1, c2 = st.columns(2)
        with c1:
            in_sp_m = st.number_input("Spread Handle ($) %", 0, 100, int(sm_val), key=f"ams_spm_{gid}")
            in_tot_m = st.number_input("Over Handle ($) %", 0, 100, int(tm_val), key=f"ams_totm_{gid}")
            in_ml_m = st.number_input("ML Handle ($) %", 0, 100, int(mm_val), key=f"ams_mlm_{gid}")
        with c2:
            in_sp_b = st.number_input("Spread Bets (Tix) %", 0, 100, int(sb_a), key=f"ams_spb_{gid}")
            in_tot_b = st.number_input("Over Bets (Tix) %", 0, 100, int(tb_a), key=f"ams_totb_{gid}")
            in_ml_b = st.number_input("ML Bets (Tix) %", 0, 100, int(mb_a), key=f"ams_mlb_{gid}")

        b1, b2 = st.columns(2)
        with b1:
            if st.button("💾 Save Splits", key=f"ams_save_{gid}", use_container_width=True):
                entry = {
                    "sp_m": in_sp_m, "sp_b": in_sp_b,
                    "tot_m": in_tot_m, "tot_b": in_tot_b,
                    "ml_m": in_ml_m, "ml_b": in_ml_b,
                    "source": "MANUAL LOCKED", "locked_manual": True,
                }
                manual[gid] = entry
                manual[mkey] = entry
                manual[norm_mkey] = entry
                save_manual(manual)
                st.rerun()
        with b2:
            if st.button("🔄 Unlock / Reset", key=f"ams_rst_{gid}", use_container_width=True):
                manual.pop(gid, None)
                manual.pop(mkey, None)
                manual.pop(norm_mkey, None)
                save_manual(manual)
                st.rerun()

