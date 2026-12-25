from typing import Any, Dict, List, Optional
from base_sport import (
    american_to_implied_prob,
    analyze_three_wave_movement,
    blend_rolling_windows,
    calculate_confidence_score,
    calculate_ev_and_kelly,
    margin_to_cover_prob,
    ml_to_puck_or_run_line_fair_odds,
    remove_vig_two_way,
    total_to_over_prob,
)

# NHL Default Stage 1 Feature Weights (Auto-calibrated in Stage 2 after 150 graded games)
DEFAULT_NHL_WEIGHTS: Dict[str, float] = {
    "xgf_pct_weight": 6.5,
    "goals_diff_weight": 0.45,
    "goalie_gsax_weight": 0.85,
    "special_teams_weight": 2.8,
    "home_ice_goals": 0.22,
    "b2b_goalie_penalty": 0.25,
    "travel_tz_penalty_per_hr": 0.06,
}

def evaluate_nhl_matchup(
    game: Dict[str, Any],
    home_profile: Dict[str, Any],
    away_profile: Dict[str, Any],
    weights: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """
    Step 1: Computes pure NHL Model Projected Goal Margin & Total untouched by book lines,
            using 5v5 xGF%, confirmed starting goalie GSAx/60, PP%/PK%, and B2B rest.
    Step 2: Evaluates Moneyline, -1.5 / +1.5 Puck Line (with empty-net conversion), and Total
            across both sides with hold %, sharp anchor, and 3-wave movement.
    """
    w = weights or DEFAULT_NHL_WEIGHTS

    h_stats = home_profile.get("rolling_stats", {})
    a_stats = away_profile.get("rolling_stats", {})

    # 1. Blend NHL Rolling Windows (Season + Last 10, Last 5, Last 3)
    h_xgf_pct = blend_rolling_windows(
        h_stats.get("season_xgf_pct", 0.50),
        h_stats.get("last10_xgf_pct", 0.50),
        h_stats.get("last5_xgf_pct", 0.50),
        h_stats.get("last3_xgf_pct", 0.50),
    )
    a_xgf_pct = blend_rolling_windows(
        a_stats.get("season_xgf_pct", 0.50),
        a_stats.get("last10_xgf_pct", 0.50),
        a_stats.get("last5_xgf_pct", 0.50),
        a_stats.get("last3_xgf_pct", 0.50),
    )

    # Confirmed Starting Goalie GSAx per 60 min (falls back to team goalie average if unconfirmed)
    starters = game.get("starter_info", {}) or {}
    h_goalie_name = starters.get("home_goalie", "TBD")
    a_goalie_name = starters.get("away_goalie", "TBD")
    h_gsax = float(starters.get("home_goalie_gsax_60", h_stats.get("team_goalie_gsax_60", 0.0)))
    a_gsax = float(starters.get("away_goalie_gsax_60", a_stats.get("team_goalie_gsax_60", 0.0)))

    # Special Teams net index: (Home PP% + Home PK%) - (Away PP% + Away PK%)
    h_st = float(h_stats.get("pp_pct", 0.20)) + float(h_stats.get("pk_pct", 0.80))
    a_st = float(a_stats.get("pp_pct", 0.20)) + float(a_stats.get("pk_pct", 0.80))

    home_b2b = -w["b2b_goalie_penalty"] if bool(game.get("home_is_b2b", False)) else 0.0
    away_b2b = w["b2b_goalie_penalty"] if bool(game.get("away_is_b2b", False)) else 0.0
    tz_shift = abs(float(game.get("away_tz_shift_hours", 0.0)))
    travel_adj = tz_shift * w["travel_tz_penalty_per_hr"]
    bias_adj = float(home_profile.get("residual_bias", 0.0)) - float(away_profile.get("residual_bias", 0.0))

    # Pure Step 1 Projected Home Goal Margin
    proj_margin_home = round(
        ((h_xgf_pct - a_xgf_pct) * w["xgf_pct_weight"])
        + ((h_gsax - a_gsax) * w["goalie_gsax_weight"])
        + ((h_st - a_st) * w["special_teams_weight"])
        + w["home_ice_goals"]
        + home_b2b
        + away_b2b
        + travel_adj
        + bias_adj,
        2,
    )

    # Pure Step 1 Projected Total Goals (adjusted for both starting goalies' GSAx)
    base_total = (
        float(h_stats.get("goals_for_pg", 3.05))
        + float(a_stats.get("goals_for_pg", 3.05))
        + float(h_stats.get("goals_against_pg", 3.05))
        + float(a_stats.get("goals_against_pg", 3.05))
    ) / 2.0
    goalie_total_adj = -(h_gsax + a_gsax) * 0.65
    proj_total = round(max(4.0, base_total + goalie_total_adj), 2)

    # 2. Step 2 Pricing: Evaluate Both Sides Across Puck Line (-1.5/+1.5), Total, and Moneyline
    spread_home = float(game.get("pregame_spread_home") or game.get("afternoon_spread_home") or game.get("morning_spread_home") or -1.5)
    spread_away = -spread_home
    sp_home_odds = int(game.get("pregame_spread_home_odds") or -110)
    sp_away_odds = int(game.get("pregame_spread_away_odds") or -110)

    book_total = float(game.get("pregame_total") or game.get("afternoon_total") or game.get("morning_total") or proj_total)
    over_odds = int(game.get("pregame_over_odds") or -110)
    under_odds = int(game.get("pregame_under_odds") or -110)

    ml_home = int(game.get("pregame_ml_home") or -110)
    ml_away = int(game.get("pregame_ml_away") or -110)

    sharp_ml_h = game.get("pregame_sharp_ml_home") or ml_home
    sharp_ml_a = game.get("pregame_sharp_ml_away") or ml_away
    sharp_prob_h, sharp_prob_a, _ = remove_vig_two_way(int(sharp_ml_h), int(sharp_ml_a))
    _, _, ml_hold = remove_vig_two_way(ml_home, ml_away)
    _, _, sp_hold = remove_vig_two_way(sp_home_odds, sp_away_odds)
    _, _, tot_hold = remove_vig_two_way(over_odds, under_odds)

    move_info = analyze_three_wave_movement(game)
    has_move = bool(move_info["steam_flag"] or move_info["rlm_flag"])

    # Moneyline True Probabilities & Empty-Net Puck Line Conversions
    p_ml_home = margin_to_cover_prob(proj_margin_home, 0.0, "NHL")
    p_ml_away = round(1.0 - p_ml_home, 4)

    home_pl_fair = ml_to_puck_or_run_line_fair_odds("NHL", p_ml_home, proj_total, side_is_favorite=(spread_home < 0))
    away_pl_fair = ml_to_puck_or_run_line_fair_odds("NHL", p_ml_away, proj_total, side_is_favorite=(spread_away < 0))

    p_sp_home = american_to_implied_prob(home_pl_fair["minus_1_5_fair_odds"] if spread_home < 0 else home_pl_fair["plus_1_5_fair_odds"])
    p_sp_away = american_to_implied_prob(away_pl_fair["minus_1_5_fair_odds"] if spread_away < 0 else away_pl_fair["plus_1_5_fair_odds"])

    p_over = total_to_over_prob(proj_total, book_total, "NHL")
    p_under = round(1.0 - p_over, 4)

    candidates: List[Dict[str, Any]] = []
    market_specs = [
        ("SPREAD", "HOME", f"{game.get('home_team', 'Home')} {spread_home:+.1f}", spread_home, sp_home_odds, p_sp_home, sp_hold, p_sp_home > american_to_implied_prob(sp_home_odds)),
        ("SPREAD", "AWAY", f"{game.get('away_team', 'Away')} {spread_away:+.1f}", spread_away, sp_away_odds, p_sp_away, sp_hold, p_sp_away > american_to_implied_prob(sp_away_odds)),
        ("TOTAL",  "OVER", f"Over {book_total}", book_total, over_odds, p_over, tot_hold, p_over > american_to_implied_prob(over_odds)),
        ("TOTAL",  "UNDER", f"Under {book_total}", book_total, under_odds, p_under, tot_hold, p_under > american_to_implied_prob(under_odds)),
        ("ML",     "HOME", f"{game.get('home_team', 'Home')} ML", None, ml_home, p_ml_home, ml_hold, sharp_prob_h > american_to_implied_prob(ml_home)),
        ("ML",     "AWAY", f"{game.get('away_team', 'Away')} ML", None, ml_away, p_ml_away, ml_hold, sharp_prob_a > american_to_implied_prob(ml_away)),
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
        f"Pure Model Projection: {game.get('home_team', 'Home')} {proj_margin_home:+.2f} goals | Total {proj_total:.2f}",
        f"Confirmed Goalies: {h_goalie_name} ({h_gsax:+.2f} GSAx/60) vs {a_goalie_name} ({a_gsax:+.2f} GSAx/60)",
        f"5v5 xGF% Edge: {(h_xgf_pct - a_xgf_pct)*100:+.1f}% | Special Teams Net: {(h_st - a_st)*100:+.1f}%",
    ]
    if move_info["steam_flag"] or move_info["rlm_flag"]:
        drivers.append(f"3-Wave Market Signal: {move_info['steam_flag'] or ''} {move_info['rlm_flag'] or ''}".strip())

    return {
        "sport": "NHL",
        "proj_margin_home": proj_margin_home,
        "proj_total": proj_total,
        "top_decision": top_pick,
        "all_markets": ranked,
        "movement": move_info,
        "period_splits": {
            "home_1p_3p": home_profile.get("period_splits", {}),
            "away_1p_3p": away_profile.get("period_splits", {}),
        },
        "drivers": drivers,
    }

def evaluate_nhl_player_prop(
    prop: Dict[str, Any],
    player_context: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Evaluates core NHL player props (SOG, Points, Goals, Assists)
    using Last 3/5/10 rolling averages, 1P-3P period splits, TOI/PP1 usage trend,
    opponent shot suppression, and teammate injury line bumps.
    """
    line = float(prop.get("pregame_line") or prop.get("morning_line") or 0.0)
    over_odds = int(prop.get("pregame_over_odds") or -110)
    under_odds = int(prop.get("pregame_under_odds") or -110)

    base_proj = blend_rolling_windows(
        float(player_context.get("season_avg", line)),
        float(player_context.get("last10_avg", line)),
        float(player_context.get("last5_avg", line)),
        float(player_context.get("last3_avg", line)),
    )
    toi_mult = float(player_context.get("toi_multiplier", 1.0))
    opp_adj = float(player_context.get("opp_matchup_adj", 0.0))
    injury_bump = float(player_context.get("teammate_injury_bump", 0.0))

    proj_stat = round((base_proj * toi_mult) + opp_adj + injury_bump, 2)
    std_dev = max(0.85, float(player_context.get("stat_std", max(1.1, line * 0.42))))

    p_over = total_to_over_prob(proj_stat, line, "NHL", custom_std=std_dev)
    p_under = round(1.0 - p_over, 4)

    over_ev = calculate_ev_and_kelly(p_over, over_odds)
    under_ev = calculate_ev_and_kelly(p_under, under_odds)
    _, _, hold_pct = remove_vig_two_way(over_odds, under_odds)

    if over_ev["ev_pct"] >= under_ev["ev_pct"]:
        rec_side, t_prob, ev_pack, odds_used = "OVER", p_over, over_ev, over_odds
    else:
        rec_side, t_prob, ev_pack, odds_used = "UNDER", p_under, under_ev, under_odds

    conf = calculate_confidence_score(ev_pack["ev_pct"], t_prob, hold_pct=hold_pct)
    return {
        "proj_stat": proj_stat,
        "recommended_side": rec_side,
        "line": line,
        "odds": odds_used,
        "true_prob": round(t_prob, 4),
        "ev_pct": ev_pack["ev_pct"],
        "kelly_units": ev_pack["kelly_units"],
        "confidence_score": conf,
    }
