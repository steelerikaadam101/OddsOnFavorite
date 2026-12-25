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

# MLB Default Stage 1 Feature Weights (Auto-calibrated in Stage 2 after 150 graded games)
DEFAULT_MLB_WEIGHTS: Dict[str, float] = {
    "sp_xfip_weight": 0.62,
    "bullpen_xfip_weight": 0.32,
    "platoon_wrc_weight": 0.045,
    "home_field_runs": 0.24,
    "umpire_runs_weight": 1.0,
    "temp_runs_per_10deg": 0.18,
    "wind_out_runs_per_mph": 0.045,
}

def evaluate_mlb_matchup(
    game: Dict[str, Any],
    home_profile: Dict[str, Any],
    away_profile: Dict[str, Any],
    weights: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """
    Step 1: Computes pure MLB Model Projected Run Margin & Total untouched by book lines,
            using starting pitcher xFIP/SIERA, bullpen xFIP, platoon wRC+, park factor,
            home-plate umpire run tendencies, and outdoor wind/temperature (excluding domes).
    Step 2: Evaluates Moneyline, -1.5 / +1.5 Run Line (total-adjusted), and Total across both sides.
    """
    w = weights or DEFAULT_MLB_WEIGHTS

    h_stats = home_profile.get("rolling_stats", {})
    a_stats = away_profile.get("rolling_stats", {})
    starters = game.get("starter_info", {}) or {}

    # Starting Pitchers & Platoon wRC+ (vs LHP / vs RHP)
    h_sp_name = starters.get("home_pitcher", "TBD")
    a_sp_name = starters.get("away_pitcher", "TBD")
    h_sp_xfip = float(starters.get("home_sp_xfip", 4.10))
    a_sp_xfip = float(starters.get("away_sp_xfip", 4.10))

    h_bp_xfip = blend_rolling_windows(
        h_stats.get("season_bp_xfip", 4.00),
        h_stats.get("last10_bp_xfip", 4.00),
        h_stats.get("last5_bp_xfip", 4.00),
        h_stats.get("last3_bp_xfip", 4.00),
    )
    a_bp_xfip = blend_rolling_windows(
        a_stats.get("season_bp_xfip", 4.00),
        a_stats.get("last10_bp_xfip", 4.00),
        a_stats.get("last5_bp_xfip", 4.00),
        a_stats.get("last3_bp_xfip", 4.00),
    )

    h_platoon_wrc = float(starters.get("home_lineup_platoon_wrc", h_stats.get("wrc_plus", 100.0)))
    a_platoon_wrc = float(starters.get("away_lineup_platoon_wrc", a_stats.get("wrc_plus", 100.0)))

    # Pitching & Lineup Run Differentials
    sp_edge = (a_sp_xfip - h_sp_xfip) * w["sp_xfip_weight"]
    bp_edge = (a_bp_xfip - h_bp_xfip) * w["bullpen_xfip_weight"]
    off_edge = (h_platoon_wrc - a_platoon_wrc) * w["platoon_wrc_weight"]
    bias_adj = float(home_profile.get("residual_bias", 0.0)) - float(away_profile.get("residual_bias", 0.0))

    proj_margin_home = round(sp_edge + bp_edge + off_edge + w["home_field_runs"] + bias_adj, 2)

    # Pure Step 1 Projected Total (Park Factor, Home-Plate Umpire & Outdoor Weather)
    park_factor = float(home_profile.get("park_factor", 1.00))
    ump_name = starters.get("home_plate_umpire", "Average")
    ump_runs_delta = float(starters.get("umpire_runs_delta", 0.0)) * w["umpire_runs_weight"]

    weather = game.get("weather", {}) or {}
    is_outdoor = bool(game.get("is_outdoor", False)) and not bool(home_profile.get("is_dome", False))
    temp_f = float(weather.get("temp_f", 72.0))
    wind_out_mph = float(weather.get("wind_out_mph", 0.0))  # positive = blowing out, negative = blowing in

    weather_runs = 0.0
    if is_outdoor:
        weather_runs += ((temp_f - 72.0) / 10.0) * w["temp_runs_per_10deg"]
        weather_runs += wind_out_mph * w["wind_out_runs_per_mph"]

    home_runs_proj = (((h_platoon_wrc / 100.0) * 4.45) + ((a_sp_xfip * 0.62 + a_bp_xfip * 0.38) - 4.10)) * park_factor
    away_runs_proj = (((a_platoon_wrc / 100.0) * 4.45) + ((h_sp_xfip * 0.62 + h_bp_xfip * 0.38) - 4.10)) * park_factor
    proj_total = round(max(4.5, home_runs_proj + away_runs_proj + ump_runs_delta + weather_runs), 2)


# 2. Step 2 Pricing: Evaluate Both Sides Across Run Line (-1.5/+1.5), Total, and Moneyline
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

    # Moneyline True Probabilities & Total-Adjusted Run Line Conversions
    p_ml_home = margin_to_cover_prob(proj_margin_home, 0.0, "MLB")
    p_ml_away = round(1.0 - p_ml_home, 4)

    home_rl_fair = ml_to_puck_or_run_line_fair_odds("MLB", p_ml_home, proj_total, side_is_favorite=(spread_home < 0))
    away_rl_fair = ml_to_puck_or_run_line_fair_odds("MLB", p_ml_away, proj_total, side_is_favorite=(spread_away < 0))

    p_sp_home = american_to_implied_prob(home_rl_fair["minus_1_5_fair_odds"] if spread_home < 0 else home_rl_fair["plus_1_5_fair_odds"])
    p_sp_away = american_to_implied_prob(away_rl_fair["minus_1_5_fair_odds"] if spread_away < 0 else away_rl_fair["plus_1_5_fair_odds"])

    p_over = total_to_over_prob(proj_total, book_total, "MLB")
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
        f"Pure Model Projection: {game.get('home_team', 'Home')} {proj_margin_home:+.2f} runs | Total {proj_total:.2f}",
        f"Pitching Matchup: {h_sp_name} ({h_sp_xfip:.2f} xFIP) vs {a_sp_name} ({a_sp_xfip:.2f} xFIP)",
        f"Bullpen xFIP: Home {h_bp_xfip:.2f} vs Away {a_bp_xfip:.2f} | Umpire: {ump_name} ({ump_runs_delta:+.2f} runs)",
    ]
    if is_outdoor and (abs(wind_out_mph) >= 8.0 or abs(temp_f - 72.0) >= 12.0):
        drivers.append(f"Outdoor Weather: {temp_f:.0f}F, wind {wind_out_mph:+.0f} mph ({weather_runs:+.2f} runs)")
    if move_info["steam_flag"] or move_info["rlm_flag"]:
        drivers.append(f"3-Wave Market Signal: {move_info['steam_flag'] or ''} {move_info['rlm_flag'] or ''}".strip())

    return {
        "sport": "MLB",
        "proj_margin_home": proj_margin_home,
        "proj_total": proj_total,
        "top_decision": top_pick,
        "all_markets": ranked,
        "movement": move_info,
        "inning_splits": {
            "home_f5_bullpen": home_profile.get("period_splits", {}),
            "away_f5_bullpen": away_profile.get("period_splits", {}),
        },
        "drivers": drivers,
    }

def evaluate_mlb_player_prop(
    prop: Dict[str, Any],
    player_context: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Evaluates core MLB player props (Pitcher Strikeouts, Hits, Total Bases, HRR)
    using Last 3/5/10 rolling averages, F5/inning splits, platoon splits, park factor,
    umpire strikeout tendency, and weather.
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
    park_mult = float(player_context.get("park_multiplier", 1.0))
    opp_adj = float(player_context.get("opp_matchup_adj", 0.0))
    ump_k_adj = float(player_context.get("umpire_k_adj", 0.0))

    proj_stat = round((base_proj * park_mult) + opp_adj + ump_k_adj, 2)
    std_dev = max(0.65, float(player_context.get("stat_std", max(0.95, line * 0.38))))

    p_over = total_to_over_prob(proj_stat, line, "MLB", custom_std=std_dev)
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