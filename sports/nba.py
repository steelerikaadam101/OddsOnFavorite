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

# NBA Default Stage 1 Feature Weights (Auto-calibrated in Stage 2 after 150 graded games)
DEFAULT_NBA_WEIGHTS: Dict[str, float] = {
    "net_rating_weight": 0.95,
    "efg_pct_weight": 38.0,
    "tov_pct_weight": 32.0,
    "orb_pct_weight": 18.0,
    "home_court_pts": 2.2,
    "b2b_penalty_pts": 1.65,
    "road_trip_penalty_per_game": 0.25,
    "travel_tz_penalty_per_hr": 0.35,
}

def evaluate_nba_matchup(
    game: Dict[str, Any],
    home_profile: Dict[str, Any],
    away_profile: Dict[str, Any],
    weights: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """
    Step 1: Computes pure NBA Model Projected Margin & Total untouched by book lines,
            using opponent-adjusted Net Rating, garbage-time-filtered Pace, Four Factors,
            B2B rest, road-trip game #, and travel shifts.
    Step 2: Evaluates Spread, Total, and Moneyline across both sides using NBA key numbers
            (5, 6, 7, 8 with 1.25x late-foul clustering), hold %, sharp anchor, and 3-wave movement.
    """
    w = weights or DEFAULT_NBA_WEIGHTS

    h_stats = home_profile.get("rolling_stats", {})
    a_stats = away_profile.get("rolling_stats", {})

    # 1. Blend NBA Rolling Windows (Season + Last 10, Last 5, Last 3)
    h_net = blend_rolling_windows(
        h_stats.get("season_net_rtg", 0.0),
        h_stats.get("last10_net_rtg", 0.0),
        h_stats.get("last5_net_rtg", 0.0),
        h_stats.get("last3_net_rtg", 0.0),
    )
    a_net = blend_rolling_windows(
        a_stats.get("season_net_rtg", 0.0),
        a_stats.get("last10_net_rtg", 0.0),
        a_stats.get("last5_net_rtg", 0.0),
        a_stats.get("last3_net_rtg", 0.0),
    )

    # Garbage-time-filtered Pace (possessions per 48 min)
    h_pace = blend_rolling_windows(
        h_stats.get("season_pace", 99.5),
        h_stats.get("last10_pace", 99.5),
        h_stats.get("last5_pace", 99.5),
        h_stats.get("last3_pace", 99.5),
    )
    a_pace = blend_rolling_windows(
        a_stats.get("season_pace", 99.5),
        a_stats.get("last10_pace", 99.5),
        a_stats.get("last5_pace", 99.5),
        a_stats.get("last3_pace", 99.5),
    )
    expected_pace = (h_pace + a_pace) / 2.0
    pace_factor = expected_pace / 100.0

    # Four Factors differential (eFG%, TOV%, ORB%)
    efg_edge = (h_stats.get("efg_pct", 0.545) - a_stats.get("efg_pct", 0.545)) * w["efg_pct_weight"]
    tov_edge = (a_stats.get("tov_pct", 0.135) - h_stats.get("tov_pct", 0.135)) * w["tov_pct_weight"]
    orb_edge = (h_stats.get("orb_pct", 0.250) - a_stats.get("orb_pct", 0.250)) * w["orb_pct_weight"]

    # Situational fatigue: Back-to-Back (B2B), road-trip game #, time-zone shift
    home_b2b = -w["b2b_penalty_pts"] if bool(game.get("home_is_b2b", False)) else 0.0
    away_b2b = w["b2b_penalty_pts"] if bool(game.get("away_is_b2b", False)) else 0.0
    road_trip_num = max(0, int(game.get("away_road_trip_game", 1)) - 1)
    road_trip_adj = road_trip_num * w["road_trip_penalty_per_game"]
    tz_shift = abs(float(game.get("away_tz_shift_hours", 0.0)))
    travel_adj = tz_shift * w["travel_tz_penalty_per_hr"]
    bias_adj = float(home_profile.get("residual_bias", 0.0)) - float(away_profile.get("residual_bias", 0.0))

    raw_margin = ((h_net - a_net) * w["net_rating_weight"] * pace_factor) + efg_edge + tov_edge + orb_edge
    proj_margin_home = round(
        raw_margin + (0.0 if bool(game.get("is_neutral_site", False)) else w["home_court_pts"]) + home_b2b + away_b2b + road_trip_adj + travel_adj + bias_adj,
        2,
    )

    # Pure Step 1 Projected Total from Pace & Offensive/Defensive Ratings
    h_ortg = float(h_stats.get("ortg", 114.5))
    h_drtg = float(h_stats.get("drtg", 114.5))
    a_ortg = float(a_stats.get("ortg", 114.5))
    a_drtg = float(a_stats.get("drtg", 114.5))

    home_expected_pts = ((h_ortg + a_drtg) / 2.0) * pace_factor
    away_expected_pts = ((a_ortg + h_drtg) / 2.0) * pace_factor
    b2b_total_drag = -1.2 if (game.get("home_is_b2b") or game.get("away_is_b2b")) else 0.0
    proj_total = round(home_expected_pts + away_expected_pts + b2b_total_drag, 2)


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

    p_sp_home = margin_to_cover_prob(proj_margin_home, spread_home, "NBA")
    p_sp_away = margin_to_cover_prob(-proj_margin_home, spread_away, "NBA")

    p_over = total_to_over_prob(proj_total, book_total, "NBA")
    p_under = round(1.0 - p_over, 4)

    p_ml_home = margin_to_cover_prob(proj_margin_home, 0.0, "NBA")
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
        f"Blended Net Rating Edge: {h_net - a_net:+.1f} | Filtered Pace: {expected_pace:.1f} poss",
        f"Four Factors Edge: eFG% {(h_stats.get('efg_pct', 0.545) - a_stats.get('efg_pct', 0.545))*100:+.1f}%",
    ]
    if game.get("home_is_b2b") or game.get("away_is_b2b"):
        drivers.append("Back-to-Back (B2B) rest penalty applied to fatigue & total")
    if move_info["steam_flag"] or move_info["rlm_flag"]:
        drivers.append(f"3-Wave Market Signal: {move_info['steam_flag'] or ''} {move_info['rlm_flag'] or ''}".strip())

    return {
        "sport": "NBA",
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

def evaluate_nba_player_prop(
    prop: Dict[str, Any],
    player_context: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Evaluates core NBA player props (PTS, REB, AST, and PRA combos)
    using Last 3/5/10 rolling averages, quarter/half splits, minutes/usage trend,
    game pace factor, B2B fatigue, and teammate injury usage bumps.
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
    pace_mult = float(player_context.get("pace_multiplier", 1.0))
    usage_bump = float(player_context.get("teammate_injury_bump", 0.0))
    opp_adj = float(player_context.get("opp_matchup_adj", 0.0))
    b2b_drag = -0.8 if bool(player_context.get("is_b2b", False)) else 0.0

    proj_stat = round((base_proj * pace_mult) + usage_bump + opp_adj + b2b_drag, 2)
    std_dev = max(2.2, float(player_context.get("stat_std", max(3.5, line * 0.24))))

    p_over = total_to_over_prob(proj_stat, line, "NBA", custom_std=std_dev)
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