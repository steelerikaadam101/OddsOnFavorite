import math
from typing import Any, Dict, List, Optional
from base_sport import (
    american_to_implied_prob,
    analyze_three_wave_movement,
    blend_rolling_windows,
    calculate_confidence_score,
    calculate_ev_and_kelly,
    remove_vig_two_way,
)

# Golf Default Stage 1 Feature Weights (Auto-calibrated in Stage 2 after 150 graded matchups)
DEFAULT_GOLF_WEIGHTS: Dict[str, float] = {
    "sg_ott_weight": 0.95,
    "sg_app_weight": 1.25,
    "sg_arg_weight": 0.85,
    "sg_putt_weight": 0.70,
    "course_history_weight": 0.45,
    "cut_made_rate_weight": 0.90,
    "wind_fit_weight": 0.35,
}

def _compute_golfer_sg_index(stats: Dict[str, Any], w: Dict[str, float]) -> float:
    """Computes blended Strokes Gained per round across Last 24 & Last 12 rounds + 4 SG pillars."""
    sg_total_blend = blend_rolling_windows(
        float(stats.get("season_sg_total", 0.0)),
        float(stats.get("last24_rds_sg_total", 0.0)),
        float(stats.get("last12_rds_sg_total", 0.0)),
        float(stats.get("last3_tourn_sg_total", 0.0)),
    )
    pillar_score = (
        float(stats.get("sg_ott", 0.0)) * w["sg_ott_weight"]
        + float(stats.get("sg_app", 0.0)) * w["sg_app_weight"]
        + float(stats.get("sg_arg", 0.0)) * w["sg_arg_weight"]
        + float(stats.get("sg_putt", 0.0)) * w["sg_putt_weight"]
    )
    return round((sg_total_blend * 0.45) + (pillar_score * 0.55), 4)

def evaluate_golf_matchup(
    game: Dict[str, Any],
    golfer_a_profile: Dict[str, Any],
    golfer_b_profile: Dict[str, Any],
    weights: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """
    Step 1: Computes pure Golf Tournament/Round H2H Win Probability & Projected Stroke Margin
            using Last 3/5/10 tournaments, Last 12 & Last 24 rounds, Strokes Gained (OTT/APP/ARG/PUTT),
            course history SG, cut-made rate, Round 1-4 scoring averages, and wind/weather fit.
    Step 2: Evaluates Tournament/Round H2H Moneyline & Stroke Spread across both golfers with
            hold %, sharp anchor, 3-wave movement, and Dead-Heat tie payout rules.
    Note: By convention in our `games` schema, golfer_a = away_team, golfer_b = home_team.
    """
    w = weights or DEFAULT_GOLF_WEIGHTS

    a_stats = golfer_a_profile.get("rolling_stats", {})
    b_stats = golfer_b_profile.get("rolling_stats", {})

    # 1. Blended Strokes Gained + Course History + Cut Rate + Wind Fit
    a_sg = _compute_golfer_sg_index(a_stats, w)
    b_sg = _compute_golfer_sg_index(b_stats, w)

    course_edge = (float(b_stats.get("course_sg_avg", 0.0)) - float(a_stats.get("course_sg_avg", 0.0))) * w["course_history_weight"]
    cut_edge = (float(b_stats.get("cut_made_pct", 0.72)) - float(a_stats.get("cut_made_pct", 0.72))) * w["cut_made_rate_weight"]

    weather = game.get("weather", {}) or {}
    wind_mph = float(weather.get("wind_mph", 8.0))
    wind_mult = 1.4 if wind_mph >= 15.0 else 0.6
    wind_edge = (float(b_stats.get("wind_sg_delta", 0.0)) - float(a_stats.get("wind_sg_delta", 0.0))) * w["wind_fit_weight"] * wind_mult

    bias_adj = float(golfer_b_profile.get("residual_bias", 0.0)) - float(golfer_a_profile.get("residual_bias", 0.0))

    # Projected 72-hole (or 18-hole round) stroke advantage for Golfer B (positive = B beats A)
    rounds_count = int(game.get("tournament_rounds", 4))
    per_round_edge_b = (b_sg - a_sg) + course_edge + cut_edge + wind_edge + bias_adj
    proj_stroke_margin_b = round(per_round_edge_b * (rounds_count * 0.65), 2)

    # Logistic win probability (accounting for golf variance & dead-heat tie compression)
    scale = 0.42 if rounds_count == 4 else 0.34
    p_ml_b = round(max(0.10, min(0.90, 1.0 / (1.0 + math.exp(-proj_stroke_margin_b * scale)))), 4)
    p_ml_a = round(1.0 - p_ml_b, 4)

    # Projected combined Round Scoring Average
    a_rd_avg = float(a_stats.get("round_scoring_avg", 70.4))
    b_rd_avg = float(b_stats.get("round_scoring_avg", 70.4))
    proj_total_strokes = round((a_rd_avg + b_rd_avg) * (rounds_count / 2.0), 2)

     # 2. Step 2 Pricing: Evaluate Both Golfers across Tournament/Round H2H Moneyline & Stroke Spread
    ml_b = int(game.get("pregame_ml_home") or game.get("afternoon_ml_home") or game.get("morning_ml_home") or -110)
    ml_a = int(game.get("pregame_ml_away") or game.get("afternoon_ml_away") or game.get("morning_ml_away") or -110)

    spread_b = float(game.get("pregame_spread_home") or game.get("afternoon_spread_home") or game.get("morning_spread_home") or -0.5)
    spread_a = -spread_b
    sp_b_odds = int(game.get("pregame_spread_home_odds") or -110)
    sp_a_odds = int(game.get("pregame_spread_away_odds") or -110)

    sharp_ml_b = game.get("pregame_sharp_ml_home") or ml_b
    sharp_ml_a = game.get("pregame_sharp_ml_away") or ml_a
    sharp_prob_b, sharp_prob_a, _ = remove_vig_two_way(int(sharp_ml_b), int(sharp_ml_a))
    _, _, ml_hold = remove_vig_two_way(ml_b, ml_a)
    _, _, sp_hold = remove_vig_two_way(sp_b_odds, sp_a_odds)

    move_info = analyze_three_wave_movement(game)
    has_move = bool(move_info["steam_flag"] or move_info["rlm_flag"])

    # Stroke spread cover probability (positive spread_b = getting strokes, negative = giving strokes)
    adj_stroke_b = proj_stroke_margin_b + spread_b
    p_sp_b = round(max(0.08, min(0.92, 1.0 / (1.0 + math.exp(-adj_stroke_b * scale)))), 4)
    p_sp_a = round(max(0.08, min(0.92, 1.0 / (1.0 + math.exp(-(-proj_stroke_margin_b + spread_a) * scale)))), 4)

    golfer_b_name = game.get("home_team", "Golfer B")
    golfer_a_name = game.get("away_team", "Golfer A")

    candidates: List[Dict[str, Any]] = []
    market_specs = [
        ("ML",     "HOME", f"{golfer_b_name} H2H ML", None, ml_b, p_ml_b, ml_hold, sharp_prob_b > american_to_implied_prob(ml_b)),
        ("ML",     "AWAY", f"{golfer_a_name} H2H ML", None, ml_a, p_ml_a, ml_hold, sharp_prob_a > american_to_implied_prob(ml_a)),
        ("SPREAD", "HOME", f"{golfer_b_name} {spread_b:+.1f} Strokes", spread_b, sp_b_odds, p_sp_b, sp_hold, p_sp_b > american_to_implied_prob(sp_b_odds)),
        ("SPREAD", "AWAY", f"{golfer_a_name} {spread_a:+.1f} Strokes", spread_a, sp_a_odds, p_sp_a, sp_hold, p_sp_a > american_to_implied_prob(sp_a_odds)),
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
        f"Pure Model H2H: {golfer_b_name} {p_ml_b*100:.1f}% vs {golfer_a_name} {p_ml_a*100:.1f}% | Edge: {proj_stroke_margin_b:+.2f} strokes",
        f"Blended Strokes Gained: {golfer_b_name} {b_sg:+.2f}/rd vs {golfer_a_name} {a_sg:+.2f}/rd",
        f"Course SG: {b_stats.get('course_sg_avg', 0.0):+.2f} vs {a_stats.get('course_sg_avg', 0.0):+.2f} | Cut Rate: {b_stats.get('cut_made_pct', 0.72)*100:.0f}% vs {a_stats.get('cut_made_pct', 0.72)*100:.0f}%",
    ]
    if wind_mph >= 15.0:
        drivers.append(f"High-wind tournament conditions ({wind_mph:.0f} mph) boosting wind-SG weight")
    if move_info["steam_flag"] or move_info["rlm_flag"]:
        drivers.append(f"3-Wave Market Signal: {move_info['steam_flag'] or ''} {move_info['rlm_flag'] or ''}".strip())

    return {
        "sport": "GOLF",
        "proj_margin_home": proj_stroke_margin_b,
        "proj_total": proj_total_strokes,
        "top_decision": top_pick,
        "all_markets": ranked,
        "movement": move_info,
        "round_scoring_splits": {
            "golfer_b_r1_r4": golfer_b_profile.get("situational", {}),
            "golfer_a_r1_r4": golfer_a_profile.get("situational", {}),
        },
        "drivers": drivers,
    }