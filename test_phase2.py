from sports.nfl import evaluate_nfl_matchup, evaluate_nfl_player_prop
from sports.cfb import evaluate_cfb_matchup
from sports.nba import evaluate_nba_matchup, evaluate_nba_player_prop
from sports.cbb import evaluate_cbb_matchup
from sports.nhl import evaluate_nhl_matchup, evaluate_nhl_player_prop
from sports.mlb import evaluate_mlb_matchup, evaluate_mlb_player_prop
from sports.mma import evaluate_mma_matchup
from sports.tennis import evaluate_tennis_matchup
from sports.golf import evaluate_golf_matchup

def run_all_phase2_checks():
    print("=== STARTING PHASE 2 VERIFICATION (ALL 9 SPORTS) ===")

    # 1. NFL
    nfl_res = evaluate_nfl_matchup(
        {"home_team": "Bears", "away_team": "Packers", "pregame_spread_home": 3.0, "pregame_total": 44.5, "pregame_ml_home": 135, "pregame_ml_away": -155, "is_outdoor": True, "weather": {"wind_mph": 14}},
        {"rolling_stats": {"season_net_epa": -0.02, "fpi_rating": -1.5, "pts_for_pg": 20.5, "pts_against_pg": 22.0}},
        {"rolling_stats": {"season_net_epa": 0.11, "fpi_rating": 4.2, "pts_for_pg": 25.5, "pts_against_pg": 19.5}},
    )
    nfl_prop = evaluate_nfl_player_prop({"pregame_line": 245.5, "pregame_over_odds": -110, "pregame_under_odds": -110}, {"season_avg": 258.0, "last5_avg": 266.0, "last3_avg": 271.0})
    assert nfl_res["top_decision"] and nfl_prop["recommended_side"] in {"OVER", "UNDER"}
    print(f"[1/9] NFL OK  -> Top: {nfl_res['top_decision']['label']} (EV {nfl_res['top_decision']['ev_pct']}% | Conf {nfl_res['top_decision']['confidence_score']}) | Prop: {nfl_prop['recommended_side']} {nfl_prop['line']}")

    # 2. CFB
    cfb_res = evaluate_cfb_matchup(
        {"home_team": "Wisconsin", "away_team": "Iowa", "pregame_spread_home": -2.5, "pregame_total": 38.5, "pregame_ml_home": -135, "pregame_ml_away": 115},
        {"rolling_stats": {"sp_plus_rating": 8.5, "pts_for_pg": 24.0, "pts_against_pg": 18.5}},
        {"rolling_stats": {"sp_plus_rating": 6.0, "pts_for_pg": 19.5, "pts_against_pg": 16.0}},
    )
    assert cfb_res["top_decision"]
    print(f"[2/9] CFB OK  -> Top: {cfb_res['top_decision']['label']} (EV {cfb_res['top_decision']['ev_pct']}% | Conf {cfb_res['top_decision']['confidence_score']})")

    # 3. NBA
    nba_res = evaluate_nba_matchup(
        {"home_team": "Bucks", "away_team": "Celtics", "pregame_spread_home": 1.5, "pregame_total": 228.5, "pregame_ml_home": 105, "pregame_ml_away": -125},
        {"rolling_stats": {"season_net_rtg": 4.5, "ortg": 117.5, "drtg": 113.0, "season_pace": 100.2}},
        {"rolling_stats": {"season_net_rtg": 6.8, "ortg": 119.0, "drtg": 112.2, "season_pace": 99.4}},
    )
    nba_prop = evaluate_nba_player_prop({"pregame_line": 44.5}, {"season_avg": 46.2, "last5_avg": 48.0, "last3_avg": 49.5})
    assert nba_res["top_decision"] and nba_prop["recommended_side"] in {"OVER", "UNDER"}
    print(f"[3/9] NBA OK  -> Top: {nba_res['top_decision']['label']} (EV {nba_res['top_decision']['ev_pct']}% | Conf {nba_res['top_decision']['confidence_score']}) | Prop: {nba_prop['recommended_side']} {nba_prop['line']}")

    # 4. CBB
    cbb_res = evaluate_cbb_matchup(
        {"home_team": "Marquette", "away_team": "UConn", "pregame_spread_home": 2.0, "pregame_total": 146.5, "pregame_ml_home": 115, "pregame_ml_away": -135},
        {"rolling_stats": {"season_adj_em": 19.5, "adj_o": 116.0, "adj_d": 96.5, "season_tempo": 68.5}},
        {"rolling_stats": {"season_adj_em": 23.0, "adj_o": 118.5, "adj_d": 95.5, "season_tempo": 66.5}},
    )
    assert cbb_res["top_decision"]
    print(f"[4/9] CBB OK  -> Top: {cbb_res['top_decision']['label']} (EV {cbb_res['top_decision']['ev_pct']}% | Conf {cbb_res['top_decision']['confidence_score']})")

    # 5. NHL
    nhl_res = evaluate_nhl_matchup(
        {"home_team": "Wild", "away_team": "Avalanche", "pregame_spread_home": 1.5, "pregame_total": 6.0, "pregame_ml_home": 110, "pregame_ml_away": -130, "starter_info": {"home_goalie": "Gustavsson", "home_goalie_gsax_60": 0.35, "away_goalie": "Blackwood", "away_goalie_gsax_60": 0.10}},
        {"rolling_stats": {"season_xgf_pct": 0.515, "goals_for_pg": 3.1, "goals_against_pg": 2.8}},
        {"rolling_stats": {"season_xgf_pct": 0.530, "goals_for_pg": 3.3, "goals_against_pg": 3.0}},
    )
    nhl_prop = evaluate_nhl_player_prop({"pregame_line": 3.5}, {"season_avg": 3.9, "last5_avg": 4.2, "last3_avg": 4.5})
    assert nhl_res["top_decision"] and nhl_prop["recommended_side"] in {"OVER", "UNDER"}
    print(f"[5/9] NHL OK  -> Top: {nhl_res['top_decision']['label']} (EV {nhl_res['top_decision']['ev_pct']}% | Conf {nhl_res['top_decision']['confidence_score']}) | Prop: {nhl_prop['recommended_side']} {nhl_prop['line']}")

    # 6. MLB
    mlb_res = evaluate_mlb_matchup(
        {"home_team": "Brewers", "away_team": "Cubs", "pregame_spread_home": -1.5, "pregame_total": 8.0, "pregame_ml_home": -135, "pregame_ml_away": 115, "starter_info": {"home_pitcher": "Peralta", "home_sp_xfip": 3.45, "away_pitcher": "Imanaga", "away_sp_xfip": 3.75}},
        {"rolling_stats": {"wrc_plus": 106.0, "season_bp_xfip": 3.65}},
        {"rolling_stats": {"wrc_plus": 101.0, "season_bp_xfip": 4.05}},
    )
    mlb_prop = evaluate_mlb_player_prop({"pregame_line": 6.5}, {"season_avg": 7.1, "last5_avg": 7.6, "last3_avg": 8.0})
    assert mlb_res["top_decision"] and mlb_prop["recommended_side"] in {"OVER", "UNDER"}
    print(f"[6/9] MLB OK  -> Top: {mlb_res['top_decision']['label']} (EV {mlb_res['top_decision']['ev_pct']}% | Conf {mlb_res['top_decision']['confidence_score']}) | Prop: {mlb_prop['recommended_side']} {mlb_prop['line']}")

    # 7. MMA
    mma_res = evaluate_mma_matchup(
        {"home_team": "Islam Makhachev", "away_team": "Arman Tsarukyan", "pregame_ml_home": -210, "pregame_ml_away": 175, "pregame_total": 3.5, "scheduled_rounds": 5},
        {"rolling_stats": {"career_slpm": 3.85, "sapm": 1.90, "td_avg_15m": 3.2, "td_accuracy_pct": 0.38}},
        {"rolling_stats": {"career_slpm": 2.65, "sapm": 1.45, "td_avg_15m": 3.5, "td_accuracy_pct": 0.54}},
    )
    assert mma_res["top_decision"]
    print(f"[7/9] MMA OK  -> Top: {mma_res['top_decision']['label']} (EV {mma_res['top_decision']['ev_pct']}% | Conf {mma_res['top_decision']['confidence_score']})")

    # 8. TENNIS
    ten_res = evaluate_tennis_matchup(
        {"home_team": "Jannik Sinner", "away_team": "Carlos Alcaraz", "surface": "Hard", "pregame_ml_home": -145, "pregame_ml_away": 122, "pregame_spread_home": -2.5, "pregame_total": 22.5},
        {"rolling_stats": {"hard_last10_win_pct": 0.80, "first_serve_win_pct": 0.74}},
        {"rolling_stats": {"hard_last10_win_pct": 0.90, "first_serve_win_pct": 0.78}},
    )
    assert ten_res["top_decision"]
    print(f"[8/9] TEN OK  -> Top: {ten_res['top_decision']['label']} (EV {ten_res['top_decision']['ev_pct']}% | Conf {ten_res['top_decision']['confidence_score']})")

    # 9. GOLF
    golf_res = evaluate_golf_matchup(
        {"home_team": "Scottie Scheffler", "away_team": "Rory McIlroy", "pregame_ml_home": -140, "pregame_ml_away": 118, "pregame_spread_home": -1.5},
        {"rolling_stats": {"season_sg_total": 1.85, "sg_ott": 0.85, "sg_app": 0.65}},
        {"rolling_stats": {"season_sg_total": 2.45, "sg_ott": 0.80, "sg_app": 1.25}},
    )
    assert golf_res["top_decision"]
    print(f"[9/9] GOLF OK -> Top: {golf_res['top_decision']['label']} (EV {golf_res['top_decision']['ev_pct']}% | Conf {golf_res['top_decision']['confidence_score']})")

    print("=== ALL 9 SPORT MODULES PASSED 100%! ===")

if __name__ == "__main__":
    run_all_phase2_checks()
