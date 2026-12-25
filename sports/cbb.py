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

# CBB Default Stage 1 Feature Weights (Auto-calibrated in Stage 2 after 150 graded games)
DEFAULT_CBB_WEIGHTS: Dict[str, float] = {
    "adj_em_weight": 0.96,
    "efg_pct_weight": 36.0,
    "tov_pct_weight": 30.0,
    "orb_pct_weight": 20.0,
    "ft_rate_weight": 10.0,
    "home_court_pts": 3.25,
    "travel_tz_penalty_per_hr": 0.40,
}

def evaluate_cbb_matchup(
    game: Dict[str, Any],
    home_profile: Dict[str, Any],
    away_profile: Dict[str, Any],
    weights: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """
    Step 1: Computes pure CBB Model Projected Margin & Total untouched by book lines,
            using opponent-adjusted Efficiency Margin (AdjEM), tempo, Four Factors,
            neutral-site vs. true college home-court edge, and travel shifts.
    Step 2: Evaluates Spread, Total, and Moneyline across both sides using CBB key numbers
            (5, 6, 7, 8 with 1.25x late-foul clustering), hold %, sharp anchor, and 3-wave movement.
    """
    w = weights or DEFAULT_CBB_WEIGHTS

    h_stats = home_profile.get("rolling_stats", {})
    a_stats = away_profile.get("rolling_stats", {})

    # 1. Blend CBB Rolling Windows (Season + Last 10, Last 5, Last 3)
    h_em = blend_rolling_windows(
        h_stats.get("season_adj_em", 0.0),
        h_stats.get("last10_adj_em", 0.0),
        h_stats.get("last5_adj_em", 0.0),
        h_stats.get("last3_adj_em", 0.0),
    )
    a_em = blend_rolling_windows(
        a_stats.get("season_adj_em", 0.0),
        a_stats.get("last10_adj_em", 0.0),
        a_stats.get("last5_adj_em", 0.0),
        a_stats.get("last3_adj_em", 0.0),
    )

    # Possessions per 40 minutes
    h_tempo = blend_rolling_windows(
        h_stats.get("season_tempo", 67.5),
        h_stats.get("last10_tempo", 67.5),
        h_stats.get("last5_tempo", 67.5),
        h_stats.get("last3_tempo", 67.5),
    )
    a_tempo = blend_rolling_windows(
        a_stats.get("season_tempo", 67.5),
        a_stats.get("last10_tempo", 67.5),
        a_stats.get("last5_tempo", 67.5),
        a_stats.get("last3_tempo", 67.5),
    )
    expected_tempo = (h_tempo + a_tempo) / 2.0
    tempo_factor = expected_tempo / 100.0

    # Four Factors differential (eFG%, TOV%, ORB%, FT Rate)
    efg_edge = (h_stats.get("efg_pct", 0.505) - a_stats.get("efg_pct", 0.505)) * w["efg_pct_weight"]
    tov_edge = (a_stats.get("tov_pct", 0.175) - h_stats.get("tov_pct", 0.175)) * w["tov_pct_weight"]
    orb_edge = (h_stats.get("orb_pct", 0.285) - a_stats.get("orb_pct", 0.285)) * w["orb_pct_weight"]
    ftr_edge = (h_stats.get("ft_rate", 0.310) - a_stats.get("ft_rate", 0.310)) * w["ft_rate_weight"]

    # Neutral site tournament/showcase check vs. college home-court advantage
    is_neutral = bool(game.get("is_neutral_site", False))
    hca_pts = 0.0 if is_neutral else w["home_court_pts"]

    tz_shift = abs(float(game.get("away_tz_shift_hours", 0.0)))
    travel_adj = tz_shift * w["travel_tz_penalty_per_hr"]
    bias_adj = float(home_profile.get("residual_bias", 0.0)) - float(away_profile.get("residual_bias", 0.0))

    raw_margin = ((h_em - a_em) * w["adj_em_weight"] * tempo_factor) + efg_edge + tov_edge + orb_edge + ftr_edge
    proj_margin_home = round(raw_margin + hca_pts + travel_adj + bias_adj, 2)

    # Pure Step 1 Projected Total from Adjusted Offensive/Defensive Efficiency & Tempo
    h_adjo = float(h_stats.get("adj_o", 106.0))
    h_adjd = float(h_stats.get("adj_d", 106.0))
    a_adjo = float(a_stats.get("adj_o", 106.0))
    a_adjd = float(a_stats.get("adj_d", 106.0))

    home_expected_pts = ((h_adjo + a_adjd) / 2.0) * tempo_factor
    away_expected_pts = ((a_adjo + h_adjd) / 2.0) * tempo_factor
    proj_total = round(home_expected_pts + away_expected_pts, 2)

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

    p_sp_home = margin_to_cover_prob(proj_margin_home, spread_home, "CBB")
    p_sp_away = margin_to_cover_prob(-proj_margin_home, spread_away, "CBB")

    p_over = total_to_over_prob(proj_total, book_total, "CBB")
    p_under = round(1.0 - p_over, 4)

    p_ml_home = margin_to_cover_prob(proj_margin_home, 0.0, "CBB")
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
        f"Adjusted Efficiency Edge: {h_em - a_em:+.1f} | Expected Tempo: {expected_tempo:.1f} poss",
        f"Venue Adjustment: {'Neutral Court (0.0 HCA)' if is_neutral else f'College Home Court (+{hca_pts:.2f} pts)'}",
    ]
    if move_info["steam_flag"] or move_info["rlm_flag"]:
        drivers.append(f"3-Wave Market Signal: {move_info['steam_flag'] or ''} {move_info['rlm_flag'] or ''}".strip())

    return {
        "sport": "CBB",
        "proj_margin_home": proj_margin_home,
        "proj_total": proj_total,
        "top_decision": top_pick,
        "all_markets": ranked,
        "movement": move_info,
        "half_splits": {
            "home_1h_2h": home_profile.get("period_splits", {}),
            "away_1h_2h": away_profile.get("period_splits", {}),
        },
        "drivers": drivers,
    }

