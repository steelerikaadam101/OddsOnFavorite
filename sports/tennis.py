import math
from typing import Any, Dict, List, Optional
from base_sport import (
    american_to_implied_prob,
    analyze_three_wave_movement,
    blend_rolling_windows,
    calculate_confidence_score,
    calculate_ev_and_kelly,
    margin_to_cover_prob,
    remove_vig_two_way,
    total_to_over_prob,
)

# Tennis Default Stage 1 Feature Weights (Auto-calibrated in Stage 2 after 150 graded matches)
DEFAULT_TENNIS_WEIGHTS: Dict[str, float] = {
    "surface_win_pct_weight": 2.60,
    "serve_hold_edge_weight": 3.40,
    "break_point_edge_weight": 2.20,
    "deciding_set_weight": 1.15,
    "court_fatigue_penalty_per_hr": 0.085,
}

def evaluate_tennis_matchup(
    game: Dict[str, Any],
    player_a_profile: Dict[str, Any],
    player_b_profile: Dict[str, Any],
    weights: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """
    Step 1: Computes pure Tennis Win Probability, Game Spread Margin & Total Games
            using Last 3/5/10 matches + Surface-Specific Last 10 (Hard/Clay/Grass),
            1st serve win %, break point save/conversion %, Set 1 & deciding-set rates,
            and 7-day court fatigue hours.
    Step 2: Evaluates Moneyline, Game Spread, and Total Games across both players with
            hold %, sharp anchor, 3-wave movement, and retirement/walkover void handling.
    Note: By convention in our `games` schema, player_a = away_team, player_b = home_team.
    """
    w = weights or DEFAULT_TENNIS_WEIGHTS

    a_stats = player_a_profile.get("rolling_stats", {})
    b_stats = player_b_profile.get("rolling_stats", {})
    surface = (game.get("surface") or "Hard").strip().title()  # 'Hard', 'Clay', 'Grass'

    # 1. Blend Overall Rolling Form (Season + Last 10, Last 5, Last 3) & Surface-Specific Last 10
    a_form = blend_rolling_windows(
        a_stats.get("season_win_pct", 0.55),
        a_stats.get("last10_win_pct", 0.55),
        a_stats.get("last5_win_pct", 0.55),
        a_stats.get("last3_win_pct", 0.55),
    )
    b_form = blend_rolling_windows(
        b_stats.get("season_win_pct", 0.55),
        b_stats.get("last10_win_pct", 0.55),
        b_stats.get("last5_win_pct", 0.55),
        b_stats.get("last3_win_pct", 0.55),
    )

    surf_key = f"{surface.lower()}_last10_win_pct"
    a_surf_win = float(a_stats.get(surf_key, a_form))
    b_surf_win = float(b_stats.get(surf_key, b_form))
    blended_win_diff = ((b_surf_win * 0.60 + b_form * 0.40) - (a_surf_win * 0.60 + a_form * 0.40)) * w["surface_win_pct_weight"]

    # Serve & Return Dominance (1st Serve Win % + Break Point Save/Conversion %)
    a_serve = float(a_stats.get("first_serve_win_pct", 0.71)) + float(a_stats.get("bp_save_pct", 0.62)) * 0.35
    b_serve = float(b_stats.get("first_serve_win_pct", 0.71)) + float(b_stats.get("bp_save_pct", 0.62)) * 0.35
    serve_edge = (b_serve - a_serve) * w["serve_hold_edge_weight"]

    bp_conv_edge = (float(b_stats.get("bp_convert_pct", 0.40)) - float(a_stats.get("bp_convert_pct", 0.40))) * w["break_point_edge_weight"]
    deciding_edge = (float(b_stats.get("deciding_set_win_pct", 0.50)) - float(a_stats.get("deciding_set_win_pct", 0.50))) * w["deciding_set_weight"]

    # 7-Day Court Fatigue (heavy tournament minutes over past 7 days)
    fatigue_hrs_a = max(0.0, float(a_stats.get("court_hours_last7d", 4.0)) - 6.0)
    fatigue_hrs_b = max(0.0, float(b_stats.get("court_hours_last7d", 4.0)) - 6.0)
    fatigue_edge = (fatigue_hrs_a - fatigue_hrs_b) * w["court_fatigue_penalty_per_hr"]

    bias_adj = float(player_b_profile.get("residual_bias", 0.0)) - float(player_a_profile.get("residual_bias", 0.0))
    logit_b = blended_win_diff + serve_edge + bp_conv_edge + deciding_edge + fatigue_edge + bias_adj

    p_ml_b = round(max(0.04, min(0.96, 1.0 / (1.0 + math.exp(-logit_b)))), 4)
    p_ml_a = round(1.0 - p_ml_b, 4)

    # Pure Step 1 Projected Game Margin & Total Games (Best-of-3 vs Best-of-5 Slam)
    best_of = int(game.get("best_of_sets", 3))
    proj_margin_b = round((p_ml_b - 0.5) * (15.5 if best_of == 5 else 11.5), 2)
    base_games = 36.5 if best_of == 5 else 22.2
    serve_total_boost = ((a_serve + b_serve) - 1.85) * (9.0 if best_of == 5 else 6.0)
    proj_total_games = round(max(14.0, base_games + serve_total_boost), 2)

      # 2. Step 2 Pricing: Evaluate Both Players across Moneyline, Game Spread, and Total Games
    spread_b = float(game.get("pregame_spread_home") or game.get("afternoon_spread_home") or game.get("morning_spread_home") or 0.0)
    spread_a = -spread_b
    sp_b_odds = int(game.get("pregame_spread_home_odds") or -110)
    sp_a_odds = int(game.get("pregame_spread_away_odds") or -110)

    book_total = float(game.get("pregame_total") or game.get("afternoon_total") or game.get("morning_total") or proj_total_games)
    over_odds = int(game.get("pregame_over_odds") or -110)
    under_odds = int(game.get("pregame_under_odds") or -110)

    ml_b = int(game.get("pregame_ml_home") or -110)
    ml_a = int(game.get("pregame_ml_away") or -110)

    sharp_ml_b = game.get("pregame_sharp_ml_home") or ml_b
    sharp_ml_a = game.get("pregame_sharp_ml_away") or ml_a
    sharp_prob_b, sharp_prob_a, _ = remove_vig_two_way(int(sharp_ml_b), int(sharp_ml_a))
    _, _, ml_hold = remove_vig_two_way(ml_b, ml_a)
    _, _, sp_hold = remove_vig_two_way(sp_b_odds, sp_a_odds)
    _, _, tot_hold = remove_vig_two_way(over_odds, under_odds)

    move_info = analyze_three_wave_movement(game)
    has_move = bool(move_info["steam_flag"] or move_info["rlm_flag"])

    game_std = 5.2 if best_of == 5 else 3.8
    p_sp_b = margin_to_cover_prob(proj_margin_b, spread_b, "TENNIS", custom_std=game_std)
    p_sp_a = margin_to_cover_prob(-proj_margin_b, spread_a, "TENNIS", custom_std=game_std)

    p_over = total_to_over_prob(proj_total_games, book_total, "TENNIS", custom_std=game_std * 1.15)
    p_under = round(1.0 - p_over, 4)

    player_b_name = game.get("home_team", "Player B")
    player_a_name = game.get("away_team", "Player A")

    candidates: List[Dict[str, Any]] = []
    market_specs = [
        ("ML",     "HOME", f"{player_b_name} ML", None, ml_b, p_ml_b, ml_hold, sharp_prob_b > american_to_implied_prob(ml_b)),
        ("ML",     "AWAY", f"{player_a_name} ML", None, ml_a, p_ml_a, ml_hold, sharp_prob_a > american_to_implied_prob(ml_a)),
        ("SPREAD", "HOME", f"{player_b_name} {spread_b:+.1f} Games", spread_b, sp_b_odds, p_sp_b, sp_hold, p_sp_b > american_to_implied_prob(sp_b_odds)),
        ("SPREAD", "AWAY", f"{player_a_name} {spread_a:+.1f} Games", spread_a, sp_a_odds, p_sp_a, sp_hold, p_sp_a > american_to_implied_prob(sp_a_odds)),
        ("TOTAL",  "OVER", f"Over {book_total} Games", book_total, over_odds, p_over, tot_hold, p_over > american_to_implied_prob(over_odds)),
        ("TOTAL",  "UNDER", f"Under {book_total} Games", book_total, under_odds, p_under, tot_hold, p_under > american_to_implied_prob(under_odds)),
    ]

    for mkt, side, label, line_val, odds_val, t_prob, hold_val, sharp_ok in market_specs:
        ev_info = calculate_ev_and_kelly(t_prob, odds_val)
        conf = calculate_confidence_score(
            ev_info["ev_pct"], t_prob, hold_pct=hold_val, sharp_aligned=sharp_ok, steam_or_rlm=has_move
        )
        candidates.append({
            "market": mkt,
            "side": side,
            "label": label,
            "line": line_val,
            "odds": odds_val,
            "hold_pct": hold_val,
            "true_prob": round(t_prob, 4),
            "true_prob_pct": ev_info["true_prob_pct"],
            "implied_prob_pct": ev_info["implied_prob_pct"],
            "ev_pct": ev_info["ev_pct"],
            "kelly_units": ev_info["kelly_units"],
            "confidence_score": conf,
        })

    ranked = sorted(candidates, key=lambda x: (x["confidence_score"], x["ev_pct"]), reverse=True)
    top_pick = ranked[0]

    drivers = [
        f"Pure Model Projection: {player_b_name} {p_ml_b*100:.1f}% Win | Game Margin {proj_margin_b:+.1f} | Total {proj_total_games:.1f}",
        f"{surface} Surface Last-10 Win%: {player_b_name} {b_surf_win*100:.0f}% vs {player_a_name} {a_surf_win*100:.0f}%",
        f"1st Serve Win%: {b_stats.get('first_serve_win_pct', 0.71)*100:.1f}% vs {a_stats.get('first_serve_win_pct', 0.71)*100:.1f}% | 7d Court Hrs: {b_stats.get('court_hours_last7d', 4.0):.1f}h vs {a_stats.get('court_hours_last7d', 4.0):.1f}h",
    ]
    if move_info["steam_flag"] or move_info["rlm_flag"]:
        drivers.append(f"3-Wave Market Signal: {move_info['steam_flag'] or ''} {move_info['rlm_flag'] or ''}".strip())

    return {
        "sport": "TENNIS",
        "proj_margin_home": proj_margin_b,
        "proj_total": proj_total_games,
        "top_decision": top_pick,
        "all_markets": ranked,
        "movement": move_info,
        "set_splits": {
            "player_b": player_b_profile.get("situational", {}),
            "player_a": player_a_profile.get("situational", {}),
        },
        "drivers": drivers,
    }
