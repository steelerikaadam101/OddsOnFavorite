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

# CFB Default Stage 1 Feature Weights (Auto-calibrated in Stage 2 after 150 graded games)
DEFAULT_CFB_WEIGHTS: Dict[str, float] = {
    "sp_plus_weight": 0.65,
    "epa_net_weight": 15.0,
    "home_field_pts": 2.65,
    "redzone_td_weight": 4.2,
    "third_down_weight": 3.5,
    "turnover_diff_weight": 1.25,
    "travel_tz_penalty_per_hr": 0.50,
    "wind_total_penalty_per_mph": 0.16,
}

def evaluate_cfb_matchup(
    game: Dict[str, Any],
    home_profile: Dict[str, Any],
    away_profile: Dict[str, Any],
    weights: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """
    Step 1: Computes pure CFB Model Projected Margin & Total untouched by book lines.
    Step 2: Evaluates Spread, Total, and Moneyline across both sides using CFB key numbers
            (3, 7, 10, 14, 4, 6), hold %, sharp anchor, and 3-wave movement.
    """
    w = weights or DEFAULT_CFB_WEIGHTS

    # 1. Blend CFB Rolling Windows (Season + Last 5, Last 3, Last 2)
    h_stats = home_profile.get("rolling_stats", {})
    a_stats = away_profile.get("rolling_stats", {})

    h_epa = blend_rolling_windows(
        h_stats.get("season_net_epa", 0.0),
        h_stats.get("last5_net_epa", 0.0),
        h_stats.get("last3_net_epa", 0.0),
        h_stats.get("last2_net_epa", 0.0),
    )
    a_epa = blend_rolling_windows(
        a_stats.get("season_net_epa", 0.0),
        a_stats.get("last5_net_epa", 0.0),
        a_stats.get("last3_net_epa", 0.0),
        a_stats.get("last2_net_epa", 0.0),
    )

    h_sp = float(h_stats.get("sp_plus_rating", h_stats.get("fpi_rating", 0.0)))
    a_sp = float(a_stats.get("sp_plus_rating", a_stats.get("fpi_rating", 0.0)))
    rz_edge = (h_stats.get("redzone_td_pct", 0.58) - a_stats.get("redzone_td_pct", 0.58)) * w["redzone_td_weight"]
    third_edge = (h_stats.get("third_down_pct", 0.41) - a_stats.get("third_down_pct", 0.41)) * w["third_down_weight"]
    to_edge = (h_stats.get("turnover_margin_pg", 0.0) - a_stats.get("turnover_margin_pg", 0.0)) * w["turnover_diff_weight"]

    # Neutral site bowl/kickoff check vs. true college home-field advantage
    is_neutral = bool(game.get("is_neutral_site", False))
    hfa_pts = 0.0 if is_neutral else w["home_field_pts"]

    tz_shift = abs(float(game.get("away_tz_shift_hours", 0.0)))
    travel_adj = tz_shift * w["travel_tz_penalty_per_hr"]
    bias_adj = float(home_profile.get("residual_bias", 0.0)) - float(away_profile.get("residual_bias", 0.0))

    # Pure Step 1 Projected Home Margin
    proj_margin_home = round(
        ((h_sp - a_sp) * w["sp_plus_weight"])
        + ((h_epa - a_epa) * w["epa_net_weight"])
        + hfa_pts
        + rz_edge
        + third_edge
        + to_edge
        + travel_adj
        + bias_adj,
        2,
    )

    # Pure Step 1 Projected Total (with Outdoor Wind/Weather adjustment, domes excluded)
    base_total = (
        float(h_stats.get("pts_for_pg", 27.5))
        + float(a_stats.get("pts_for_pg", 27.5))
        + float(h_stats.get("pts_against_pg", 27.5))
        + float(a_stats.get("pts_against_pg", 27.5))
    ) / 2.0

    weather = game.get("weather", {}) or {}
    wind_mph = float(weather.get("wind_mph", 0.0))
    is_outdoor = bool(game.get("is_outdoor", False)) and not bool(home_profile.get("is_dome", False))
    weather_total_adj = -max(0.0, wind_mph - 10.0) * w["wind_total_penalty_per_mph"] if is_outdoor else 0.0
    proj_total = round(base_total + weather_total_adj, 2)

    # 2. Step 2 Pricing: Evaluate Both Sides Across Spread, Total, and Moneyline
    spread_home = float(game.get("pregame_spread_home") or game.get("afternoon_spread_home") or game.get("morning_spread_home") or 0.0)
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

    p_sp_home = margin_to_cover_prob(proj_margin_home, spread_home, "CFB")
    p_sp_away = margin_to_cover_prob(-proj_margin_home, spread_away, "CFB")

    p_over = total_to_over_prob(proj_total, book_total, "CFB")
    p_under = round(1.0 - p_over, 4)

    p_ml_home = margin_to_cover_prob(proj_margin_home, 0.0, "CFB")
    p_ml_away = round(1.0 - p_ml_home, 4)

    candidates: List[Dict[str, Any]] = []
    market_specs = [
        ("SPREAD", "HOME", game.get("home_team", "Home"), spread_home, sp_home_odds, p_sp_home, sp_hold, p_sp_home > american_to_implied_prob(sp_home_odds)),
        ("SPREAD", "AWAY", game.get("away_team", "Away"), spread_away, sp_away_odds, p_sp_away, sp_hold, p_sp_away > american_to_implied_prob(sp_away_odds)),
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
        f"Pure Model Projection: {game.get('home_team', 'Home')} {proj_margin_home:+.1f} | Total {proj_total:.1f}",
        f"SP+/FPI Efficiency Diff: {h_sp - a_sp:+.1f} | Blended EPA Edge: {h_epa - a_epa:+.3f}",
        f"Venue Adjustment: {'Neutral Site (0.0 HFA)' if is_neutral else f'College Home-Field (+{hfa_pts:.1f} pts)'}",
    ]
    if is_outdoor and wind_mph >= 12.0:
        drivers.append(f"Outdoor wind adjustment: {wind_mph:.0f} mph ({weather_total_adj:+.1f} pts on total)")
    if move_info["steam_flag"] or move_info["rlm_flag"]:
        drivers.append(f"3-Wave Market Signal: {move_info['steam_flag'] or ''} {move_info['rlm_flag'] or ''}".strip())

    return {
        "sport": "CFB",
        "proj_margin_home": proj_margin_home,
        "proj_total": proj_total,
        "top_decision": top_pick,
        "all_markets": ranked,
        "movement": move_info,
        "quarter_splits": {
            "home_1q_4q": home_profile.get("period_splits", {}),
            "away_1q_4q": away_profile.get("period_splits", {}),
        },
        "drivers": drivers,
    }
