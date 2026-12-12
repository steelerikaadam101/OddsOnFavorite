import os, json
import pandas as pd
import requests

DATA_DIR = "data"
LOG_FILE = os.path.join(DATA_DIR, "results_log.csv")
LEARN_FILE = os.path.join(DATA_DIR, "model_learning.json")

LEAGUE_PATHS = {
    "NFL": "football/nfl",
    "NBA": "basketball/nba",
    "NHL": "hockey/nhl",
    "NCAAB": "basketball/mens-college-basketball",
    "NCAAF": "football/college-football",
    "MLB": "baseball/mlb",
}

def grade_completed_games():
    if not os.path.exists(LOG_FILE):
        return
    df = pd.read_csv(LOG_FILE, dtype={"game_id": str})
    pending = df[df["graded"] == False]
    if pending.empty:
        return

    for idx, row in pending.iterrows():
        lg = row["league"]
        if lg not in LEAGUE_PATHS:
            continue
        url = f"https://espn.com{LEAGUE_PATHS[lg]}/summary"
        try:
            r = requests.get(url, params={"event": row["game_id"]}, timeout=10)
            if r.status_code != 200:
                continue
            comp = r.json().get("header", {}).get("competitions", [{}])[0]
            state = comp.get("status", {}).get("type", {}).get("state", "")
            if state != "post":
                continue
            comps = comp.get("competitors", [])
            home = next(c for c in comps if c.get("homeAway") == "home")
            away = next(c for c in comps if c.get("homeAway") == "away")
            h_pts = int(home.get("score", 0))
            a_pts = int(away.get("score", 0))

            # Grade Spread (Home perspective)
            margin = (h_pts - a_pts) + float(row["spread"])
            sp_res = "WIN" if margin > 0 else ("LOSS" if margin < 0 else "PUSH")

            # Grade Total (Over/Under)
            tot_pts = h_pts + a_pts
            tot_res = "OVER" if tot_pts > float(row["total"]) else ("UNDER" if tot_pts < float(row["total"]) else "PUSH")

            # Grade Moneyline
            ml_res = "HOME_WIN" if h_pts > a_pts else "AWAY_WIN"

            df.at[idx, "away_score"] = a_pts
            df.at[idx, "home_score"] = h_pts
            df.at[idx, "spread_result"] = sp_res
            df.at[idx, "total_result"] = tot_res
            df.at[idx, "ml_result"] = ml_res
            df.at[idx, "graded"] = True
        except Exception:
            continue

    df.to_csv(LOG_FILE, index=False)
    run_self_learning(df)

def run_self_learning(df):
    graded = df[df["graded"] == True]
    insights = []
    for lg, grp in graded.groupby("league"):
        if len(grp) >= 5:
            wins = (grp["spread_result"] == "WIN").sum()
            losses = (grp["spread_result"] == "LOSS").sum()
            rate = round(wins / max(1, wins + losses) * 100, 1)
            status = "HOT" if rate >= 56 else ("COLD" if rate <= 44 else "NEUTRAL")
            insights.append(f"{lg}: {wins}-{losses} ({rate}%) • Status: {status}")
    with open(LEARN_FILE, "w") as f:
        json.dump({"insights": insights, "total_graded": len(graded)}, f, indent=2)

if __name__ == "__main__":
    grade_completed_games()
