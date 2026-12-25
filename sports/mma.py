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

# MMA Default Stage 1 Feature Weights (Auto-calibrated in Stage 2 after 150 graded fights)
DEFAULT_MMA_WEIGHTS: Dict[str, float] = {
    "sig_strike_diff_weight": 0.42,
    "strike_defense_weight": 2.40,
    "takedown_edge_weight": 0.38,
    "td_defense_weight": 2.10,
    "reach_diff_per_inch": 0.065,
    "southpaw_vs_orthodox_bonus": 0.14,
    "layoff_penalty_over_365d": 0.28,
}

def evaluate_mma_matchup(
    game: Dict[str, Any],
    fighter_a_profile: Dict[str, Any],
    fighter_b_profile: Dict[str, Any],
    weights: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """
    Step 1: Computes pure MMA Win Probability & Projected Rounds/Finish Likelihood
            using Last 2, Last 3, Last 5 fights, sig strikes landed/absorbed per min,
            takedown accuracy & defense %, reach/height diff, stance matchup, and layoff days.
    Step 2: Evaluates Moneyline & Total Rounds (Over/Under) across both fighters with
            hold %, sharp anchor, 3-wave movement, and retirement/NC void protection.
    Note: By convention in our `games` schema, fighter_a = away_team, fighter_b = home_team.
    """
    w = weights or DEFAULT_MMA_WEIGHTS

    a_stats = fighter_a_profile.get("rolling_stats", {})
    b_stats = fighter_b_profile.get("rolling_stats", {})

    # 1. Blend MMA Rolling Windows (Career + Last 5, Last 3, Last 2 fights)
    a_slpm = blend_rolling_windows(
        a_stats.get("career_slpm", 4.0),
        a_stats.get("last5_slpm", 4.0),
        a_stats.get("last3_slpm", 4.0),
        a_stats.get("last2_slpm", 4.0),
    )
    b_slpm = blend_rolling_windows(
        b_stats.get("career_slpm", 4.0),
        b_stats.get("last5_slpm", 4.0),
        b_stats.get("last3_slpm", 4.0),
        b_stats.get("last2_slpm", 4.0),
    )

    a_sapm = float(a_stats.get("sapm", 3.6))
    b_sapm = float(b_stats.get("sapm", 3.6))
    a_str_def = float(a_stats.get("str_defense_pct", 0.55))
    b_str_def = float(b_stats.get("str_defense_pct", 0.55))

    # Net striking efficiency
    a_net_strike = (a_slpm - a_sapm)
    b_net_strike = (b_slpm - b_sapm)
    strike_edge = (b_net_strike - a_net_strike) * w["sig_strike_diff_weight"]
    str_def_edge = (b_str_def - a_str_def) * w["strike_defense_weight"]

    # Grappling: Takedown volume & defense
    a_td_eff = float(a_stats.get("td_avg_15m", 1.5)) * float(a_stats.get("td_accuracy_pct", 0.40))
    b_td_eff = float(b_stats.get("td_avg_15m", 1.5)) * float(b_stats.get("td_accuracy_pct", 0.40))
    td_edge = (b_td_eff - a_td_eff) * w["takedown_edge_weight"]
    td_def_edge = (float(b_stats.get("td_defense_pct", 0.65)) - float(a_stats.get("td_defense_pct", 0.65))) * w["td_defense_weight"]

    # Physical & Stance matchups
    reach_diff_b = float(b_stats.get("reach_inches", 72.0)) - float(a_stats.get("reach_inches", 72.0))
    reach_edge = reach_diff_b * w["reach_diff_per_inch"]

    stance_a = (a_stats.get("stance") or "Orthodox").strip().title()
    stance_b = (b_stats.get("stance") or "Orthodox").strip().title()
    stance_edge = 0.0
    if stance_b == "Southpaw" and stance_a == "Orthodox":
        stance_edge += w["southpaw_vs_orthodox_bonus"]
    elif stance_a == "Southpaw" and stance_b == "Orthodox":
        stance_edge -= w["southpaw_vs_orthodox_bonus"]

    # Ring rust / Layoff days (> 365 days penalty)
    layoff_a = int(a_stats.get("layoff_days", 120))
    layoff_b = int(b_stats.get("layoff_days", 120))
    layoff_edge = (w["layoff_penalty_over_365d"] if layoff_a > 365 else 0.0) - (w["layoff_penalty_over_365d"] if layoff_b > 365 else 0.0)

    bias_adj = float(fighter_b_profile.get("residual_bias", 0.0)) - float(fighter_a_profile.get("residual_bias", 0.0))
    logit_b = strike_edge + str_def_edge + td_edge + td_def_edge + reach_edge + stance_edge + layoff_edge + bias_adj

    p_ml_b = round(max(0.05, min(0.95, 1.0 / (1.0 + math.exp(-logit_b)))), 4)
    p_ml_a = round(1.0 - p_ml_b, 4)

    # Projected Rounds / Finish Likelihood (3-round vs 5-round bout)
    scheduled_rounds = int(game.get("scheduled_rounds", 3))
    avg_finish_rate = (float(a_stats.get("finish_rate_pct", 0.55)) + float(b_stats.get("finish_rate_pct", 0.55))) / 2.0
    proj_rounds = round(scheduled_rounds * (1.0 - (avg_finish_rate * 0.42)), 2)


# 2. Step 2 Pricing: Evaluate Both Fighters across Moneyline & Total Rounds
    ml_b = int(game.get("pregame_ml_home") or game.get("afternoon_ml_home") or game.get("morning_ml_home") or -110)
    ml_a = int(game.get("pregame_ml_away") or game.get("afternoon_ml_away") or game.get("morning_ml_away") or -110)

    book_rounds = float(game.get("pregame_total") or game.get("afternoon_total") or game.get("morning_total") or (2.5 if scheduled_rounds == 3 else 4.5))
    over_odds = int(game.get("pregame_over_odds") or -110)
    under_odds = int(game.get("pregame_under_odds") or -110)

    sharp_ml_b = game.get("pregame_sharp_ml_home") or ml_b
    sharp_ml_a = game.get("pregame_sharp_ml_away") or ml_a
    sharp_prob_b, sharp_prob_a, _ = remove_vig_two_way(int(sharp_ml_b), int(sharp_ml_a))
    _, _, ml_hold = remove_vig_two_way(ml_b, ml_a)
    _, _, tot_hold = remove_vig_two_way(over_odds, under_odds)

    move_info = analyze_three_wave_movement(game)
    has_move = bool(move_info["steam_flag"] or move_info["rlm_flag"])

    # Logistic probability for Total Rounds Over/Under
    rounds_diff = proj_rounds - book_rounds
    p_over = round(max(0.05, min(0.95, 1.0 / (1.0 + math.exp(-rounds_diff * 2.1)))), 4)
    p_under = round(1.0 - p_over, 4)

    fighter_b_name = game.get("home_team", "Fighter B")
    fighter_a_name = game.get("away_team", "Fighter A")

    candidates: List[Dict[str, Any]] = []
    market_specs = [
        ("ML",    "HOME", f"{fighter_b_name} ML", None, ml_b, p_ml_b, ml_hold, sharp_prob_b > american_to_implied_prob(ml_b)),
        ("ML",    "AWAY", f"{fighter_a_name} ML", None, ml_a, p_ml_a, ml_hold, sharp_prob_a > american_to_implied_prob(ml_a)),
        ("TOTAL", "OVER", f"Over {book_rounds} Rds", book_rounds, over_odds, p_over, tot_hold, p_over > american_to_implied_prob(over_odds)),
        ("TOTAL", "UNDER", f"Under {book_rounds} Rds", book_rounds, under_odds, p_under, tot_hold, p_under > american_to_implied_prob(under_odds)),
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
        f"Pure Model Win Prob: {fighter_b_name} {p_ml_b*100:.1f}% vs {fighter_a_name} {p_ml_a*100:.1f}% | Proj Rds: {proj_rounds:.2f}",
        f"Net Sig Strikes/Min: {fighter_b_name} {b_net_strike:+.2f} vs {fighter_a_name} {a_net_strike:+.2f}",
        f"Reach & Stance: {reach_diff_b:+.1f}\" reach ({stance_b} vs {stance_a}) | Layoff: {layoff_b}d vs {layoff_a}d",
    ]
    if move_info["steam_flag"] or move_info["rlm_flag"]:
        drivers.append(f"3-Wave Market Signal: {move_info['steam_flag'] or ''} {move_info['rlm_flag'] or ''}".strip())

    return {
        "sport": "MMA",
        "proj_margin_home": round((p_ml_b - 0.5) * 10.0, 2),
        "proj_total": proj_rounds,
        "top_decision": top_pick,
        "all_markets": ranked,
        "movement": move_info,
        "round_finish_rates": {
            "fighter_b": fighter_b_profile.get("situational", {}),
            "fighter_a": fighter_a_profile.get("situational", {}),
        },
        "drivers": drivers,
    }