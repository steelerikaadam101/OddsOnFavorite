import os, json
from datetime import datetime, timedelta
import pytz, requests, pandas as pd

CT = pytz.timezone("America/Chicago")
os.makedirs("data", exist_ok=True)

HISTORY_FILE = "data/final_results_history.csv"
GAP_STATS_FILE = "data/individual_gap_results.csv"
PRED_COMPARE_FILE = "data/predicted_vs_actual_scores.csv"
SP_FILE = "data/vsin_dk_cleatz_manual.json"

SPORT_MAP = {
    "NFL": ("football", "nfl"),
    "NBA": ("basketball", "nba"),
    "NHL": ("icehockey", "nhl"),
    "MLB": ("baseball", "mlb"),
    "NCAAF": ("football", "college-football"),
    "NCAAB": ("basketball", "mens-college-basketball"),
}

def american_to_prob(odds):
    o = float(odds or -110)
    return round((-o) / (-o + 100.0) * 100.0, 1) if o < 0 else round(100.0 / (o + 100.0) * 100.0, 1)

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

def run_nightly():
    now = datetime.now(CT)
    dot = chr(46)
    host = f"https://site{dot}api{dot}espn{dot}com"
    store = json.load(open(SP_FILE)) if os.path.exists(SP_FILE) else {}

    existing = pd.read_csv(HISTORY_FILE) if os.path.exists(HISTORY_FILE) else pd.DataFrame()
    done_ids = set(existing["game_id"].astype(str)) if (not existing.empty and "game_id" in existing.columns) else set()
    gap_existing = pd.read_csv(GAP_STATS_FILE) if os.path.exists(GAP_STATS_FILE) else pd.DataFrame()
    done_gap_keys = set(gap_existing["uid"].astype(str)) if (not gap_existing.empty and "uid" in gap_existing.columns) else set()

    new_rows, new_gap_rows = [], []

    for lg, (esp, elg) in SPORT_MAP.items():
        extra = "&groups=50" if lg in ("NCAAB", "NCAAF") else ""
        for d in (-2, -1, 0):
            ds = (now + timedelta(days=d)).strftime("%Y%m%d")
            try:
                r = requests.get(f"{host}/apis/site/v2/sports/{esp}/{elg}/scoreboard?dates={ds}&limit=500{extra}", timeout=10)
                if r.status_code != 200: continue
                for e in r.json().get("events", []):
                    st_obj = (e.get("status") or {}).get("type") or {}
                    if st_obj.get("state") != "post": continue
                    comp = (e.get("competitions") or [{}])[0]
                    cs = comp.get("competitors") or []
                    if len(cs) < 2: continue
                    hc = next((c for c in cs if c.get("homeAway") == "home"), cs[0])
                    ac = next((c for c in cs if c.get("homeAway") == "away"), cs[1])
                    ht = (hc.get("team") or {}).get("displayName", "Home")
                    at = (ac.get("team") or {}).get("displayName", "Away")
                    a_sc, h_sc = float(ac.get("score") or 0), float(hc.get("score") or 0)
                    ls_txt = format_linescores(lg, ac.get("linescores") or [], hc.get("linescores") or [])

                    gid = str(e.get("id", f"{lg}_{ht}"))
                    mkey = f"{at.lower()}|{ht.lower()}"
                    sv = store.get(gid) or store.get(mkey) or {}
                    odds_obj = (comp.get("odds") or [{}])[0]
                    c_sp = float(sv["cur_sp"]) if "cur_sp" in sv else float(odds_obj.get("spread") or 0.0)
                    c_tot = float(sv["cur_tot"]) if "cur_tot" in sv else float(odds_obj.get("overUnder") or 0.0)
                    c_mlh = int(sv["cur_mlh"]) if "cur_mlh" in sv else int((odds_obj.get("homeTeamOdds") or {}).get("moneyLine") or -110)
                    c_mla = int(sv["cur_mla"]) if "cur_mla" in sv else int((odds_obj.get("awayTeamOdds") or {}).get("moneyLine") or -110)

                    sp_diff = int(sv.get("sp_m", 50)) - int(sv.get("sp_b", 50))
                    tot_diff = int(sv.get("tot_m", 50)) - int(sv.get("tot_b", 50))
                    ml_diff = int(sv.get("ml_m", 50)) - int(sv.get("ml_b", 50))
                    sp_side = at if sp_diff > 0 else (ht if sp_diff < 0 else "Even")
                    tot_side = "Over" if tot_diff > 0 else ("Under" if tot_diff < 0 else "Even")
                    ml_side = at if ml_diff > 0 else (ht if ml_diff < 0 else "Even")

                    gaps = [
                        (abs(sp_diff), "SPREAD", "AWAY" if sp_diff > 0 else "HOME", f"{at} {-c_sp:+.1f}" if sp_diff > 0 else f"{ht} {c_sp:+.1f}"),
                        (abs(tot_diff), "TOTAL", "OVER" if tot_diff > 0 else "UNDER", f"Over {c_tot}" if tot_diff > 0 else f"Under {c_tot}"),
                        (abs(ml_diff), "ML", "AWAY" if ml_diff > 0 else "HOME", f"{at} ML ({c_mla:+d})" if ml_diff > 0 else f"{ht} ML ({c_mlh:+d})"),
                    ]
                    max_gap, mkt_t, s_k, best_pick = max(gaps, key=lambda x: x[0])
                    if max_gap == 0:
                        mkt_t, s_k = "ML", ("HOME" if c_mlh < c_mla else "AWAY")
                        best_pick = f"{ht} ML ({c_mlh:+d})" if c_mlh < c_mla else f"{at} ML ({c_mla:+d})"
                    grade = grade_single_market(mkt_t, s_k, a_sc, h_sc, c_sp, c_tot)
                    verd = "STRONG PLAY" if max_gap >= 15 else ("LEAN" if max_gap >= 8 else "PASS")
                    hp = round(min(91.0, max(american_to_prob(c_mlh), american_to_prob(c_mla)) + max_gap * 0.65), 1)

                    if gid not in done_ids:
                        done_ids.add(gid)
                        new_rows.append({
                            "game_id": gid, "date": now.strftime("%Y-%m-%d"), "league": lg,
                            "matchup": f"{at} @ {ht}", "final_score": f"{int(a_sc)}-{int(h_sc)}",
                            "line_score": ls_txt, "pick": best_pick, "verdict": verd, "result": grade,
                            "spread_gap": f"{abs(sp_diff)}% ({sp_side})", "total_gap": f"{abs(tot_diff)}% ({tot_side})",
                            "ml_gap": f"{abs(ml_diff)}% ({ml_side})", "hit_prob": hp,
                        })

                    for m_name, g_num, sk, pl in [
                        ("SPREAD", abs(sp_diff), "AWAY" if sp_diff > 0 else ("HOME" if sp_diff < 0 else "EVEN"), f"{sp_side} {-c_sp:+.1f}" if sp_diff > 0 else f"{sp_side} {c_sp:+.1f}"),
                        ("TOTAL", abs(tot_diff), "OVER" if tot_diff > 0 else ("UNDER" if tot_diff < 0 else "EVEN"), f"{tot_side} {c_tot}"),
                        ("ML", abs(ml_diff), "AWAY" if ml_diff > 0 else ("HOME" if ml_diff < 0 else "EVEN"), f"{ml_side} ML"),
                    ]:
                        uid = f"{mkey}_{m_name}"
                        if sk == "EVEN" or uid in done_gap_keys: continue
                        m_res = grade_single_market(m_name, sk, a_sc, h_sc, c_sp, c_tot)
                        if m_res != "SKIP":
                            done_gap_keys.add(uid)
                            new_gap_rows.append({"uid": uid, "date": now.strftime("%Y-%m-%d"), "league": lg, "matchup": f"{at} @ {ht}", "market": m_name, "gap_number": int(g_num), "pick": pl, "result": m_res})
            except Exception:
                pass

    if new_rows:
        pd.concat([existing, pd.DataFrame(new_rows)], ignore_index=True).to_csv(HISTORY_FILE, index=False)
    if new_gap_rows:
        pd.concat([gap_existing, pd.DataFrame(new_gap_rows)], ignore_index=True).to_csv(GAP_STATS_FILE, index=False)

if __name__ == "__main__":
    run_nightly()

name: Nightly 2AM CT Auto-Save
on:
  schedule:
    - cron: '0 8 * * *'
  workflow_dispatch:

permissions:
  contents: write

jobs:
  save-results:
    runs-on: ubuntu-latest
    steps:
      - name: Checkout repository
        uses: actions/checkout@v4

      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: '3.11'

      - name: Install dependencies
        run: pip install requests pandas pytz

      - name: Run 2AM CT Final Score & Gap Sync
        run: python nightly_sync.py

      - name: Commit saved results to repository
        run: |
          git config --local user.email "action@github.com"
          git config --local user.name "OddsOnFavorite Nightly Bot"
          git add data/
          git diff --quiet && git diff --staged --quiet || git commit -m "Auto-save 2AM CT final scores & gaps"
          git push

