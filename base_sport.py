import math
from typing import Any, Dict, List, Optional, Tuple

# Built-in Key Number Landing Frequencies & Win-Prob Shifts
KEY_NUMBERS: Dict[str, Dict[float, Dict[str, float]]] = {
    "NFL": {
        3.0:  {"freq": 0.150, "prob_shift": 0.048, "juice_cents": 22.0},
        7.0:  {"freq": 0.090, "prob_shift": 0.032, "juice_cents": 15.0},
        10.0: {"freq": 0.060, "prob_shift": 0.022, "juice_cents": 10.0},
        6.0:  {"freq": 0.055, "prob_shift": 0.020, "juice_cents": 9.0},
        14.0: {"freq": 0.050, "prob_shift": 0.018, "juice_cents": 8.0},
        4.0:  {"freq": 0.045, "prob_shift": 0.016, "juice_cents": 7.0},
        17.0: {"freq": 0.035, "prob_shift": 0.013, "juice_cents": 6.0},
    },
    "CFB": {
        3.0:  {"freq": 0.110, "prob_shift": 0.038, "juice_cents": 18.0},
        7.0:  {"freq": 0.075, "prob_shift": 0.028, "juice_cents": 13.0},
        10.0: {"freq": 0.050, "prob_shift": 0.019, "juice_cents": 9.0},
        14.0: {"freq": 0.050, "prob_shift": 0.019, "juice_cents": 9.0},
        4.0:  {"freq": 0.045, "prob_shift": 0.016, "juice_cents": 7.0},
        6.0:  {"freq": 0.040, "prob_shift": 0.015, "juice_cents": 7.0},
    },
    "NBA": {
        5.0: {"freq": 0.068, "prob_shift": 0.024, "foul_weight": 1.25},
        6.0: {"freq": 0.072, "prob_shift": 0.025, "foul_weight": 1.25},
        7.0: {"freq": 0.070, "prob_shift": 0.024, "foul_weight": 1.25},
        8.0: {"freq": 0.065, "prob_shift": 0.022, "foul_weight": 1.25},
    },
    "CBB": {
        5.0: {"freq": 0.066, "prob_shift": 0.024, "foul_weight": 1.25},
        6.0: {"freq": 0.070, "prob_shift": 0.025, "foul_weight": 1.25},
        7.0: {"freq": 0.068, "prob_shift": 0.024, "foul_weight": 1.25},
        8.0: {"freq": 0.064, "prob_shift": 0.022, "foul_weight": 1.25},
    },
    "NHL": {
        1.0: {"freq": 0.290, "prob_shift": 0.145},
        2.0: {"freq": 0.190, "prob_shift": 0.095},
    },
    "MLB": {
        1.0: {"freq": 0.285, "prob_shift": 0.142},
        2.0: {"freq": 0.175, "prob_shift": 0.088},
    },
}

DEFAULT_SPORT_STD: Dict[str, float] = {
    "NFL": 13.5,
    "CFB": 16.5,
    "NBA": 11.8,
    "CBB": 11.2,
    "NHL": 1.65,
    "MLB": 2.85,
}


def american_to_decimal(odds: int) -> float:
    if odds is None or odds == 0:
        return 1.9091
    if odds > 0:
        return 1.0 + (odds / 100.0)
    return 1.0 + (100.0 / abs(odds))


def decimal_to_american(dec: float) -> int:
    if dec <= 1.01:
        return -10000
    if dec >= 2.0:
        return int(round((dec - 1.0) * 100.0))
    return int(round(-100.0 / (dec - 1.0)))


def american_to_implied_prob(odds: int) -> float:
    if odds is None or odds == 0:
        return 0.5238
    if odds > 0:
        return 100.0 / (odds + 100.0)
    return abs(odds) / (abs(odds) + 100.0)


def prob_to_american(prob: float) -> int:
    p = max(0.005, min(0.995, prob))
    if p >= 0.5:
        return int(round(-100.0 * p / (1.0 - p)))
    return int(round(100.0 * (1.0 - p) / p))


def remove_vig_two_way(odds_a: int, odds_b: int) -> Tuple[float, float, float]:
    """Returns (no_vig_prob_a, no_vig_prob_b, hold_pct)."""
    imp_a = american_to_implied_prob(odds_a)
    imp_b = american_to_implied_prob(odds_b)
    total_imp = imp_a + imp_b
    if total_imp <= 0:
        return 0.5, 0.5, 0.0
    hold_pct = round((total_imp - 1.0) * 100.0, 2)
    return imp_a / total_imp, imp_b / total_imp, hold_pct

def _norm_cdf(z: float) -> float:
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def margin_to_cover_prob(
    proj_margin: float,
    spread_line: float,
    sport: str,
    custom_std: Optional[float] = None,
) -> float:
    """
    Computes cover probability given pure Model Projected Margin and sportsbook spread.
    spread_line is from the target side's perspective (e.g., -3.0 for favorite, +3.0 for dog).
    """
    sport_up = sport.strip().upper()
    std = custom_std or DEFAULT_SPORT_STD.get(sport_up, 12.0)
    # Cover occurs when (actual_margin + spread_line) > 0
    expected_cover_margin = proj_margin + spread_line
    base_prob = _norm_cdf(expected_cover_margin / std)

    # Apply built-in key-number push/hook value adjustments
    key_edge = compute_key_number_edge(sport_up, spread_line)
    adjusted = base_prob + key_edge
    return max(0.01, min(0.99, adjusted))


def total_to_over_prob(
    proj_total: float,
    book_total: float,
    sport: str,
    custom_std: Optional[float] = None,
) -> float:
    sport_up = sport.strip().upper()
    std = custom_std or (DEFAULT_SPORT_STD.get(sport_up, 12.0) * 1.15)
    diff = proj_total - book_total
    return max(0.01, min(0.99, _norm_cdf(diff / std)))


def compute_key_number_edge(sport: str, spread_line: float) -> float:
    """
    Evaluates hook value around built-in key numbers without altering pure Model Projected Margin.
    Getting +3.5 instead of +3.0 or laying -2.5 instead of -3.0 captures key-number push equity.
    """
    sport_up = sport.strip().upper()
    keys = KEY_NUMBERS.get(sport_up, {})
    if not keys:
        return 0.0

    abs_line = abs(spread_line)
    half_point_offset = round(abs_line - math.floor(abs_line), 2)
    edge = 0.0

    for kn, meta in keys.items():
        foul_mult = meta.get("foul_weight", 1.0)
        shift = meta.get("prob_shift", 0.0) * foul_mult
        # Favorable hook: laying -2.5 (just under 3) or taking +3.5 (just over 3)
        if spread_line < 0 and math.isclose(abs_line, kn - 0.5, abs_tol=0.05):
            edge += shift * 0.5
        elif spread_line > 0 and math.isclose(abs_line, kn + 0.5, abs_tol=0.05):
            edge += shift * 0.5
        # Unfavorable hook: laying -3.5 (just over 3) or taking +2.5 (just under 3)
        elif spread_line < 0 and math.isclose(abs_line, kn + 0.5, abs_tol=0.05):
            edge -= shift * 0.5
        elif spread_line > 0 and math.isclose(abs_line, kn - 0.5, abs_tol=0.05):
            edge -= shift * 0.5

    # Basketball 1-3 point half-point scaling (~2.2% per half-point)
    if sport_up in {"NBA", "CBB"} and 0.5 <= abs_line <= 3.5 and half_point_offset == 0.5:
        edge += 0.011 if spread_line > 0 else -0.011

    return edge


def ml_to_puck_or_run_line_fair_odds(
    sport: str,
    ml_win_prob: float,
    proj_total: float,
    side_is_favorite: bool = True,
) -> Dict[str, int]:
    """
    Converts Moneyline win probability to fair -1.5 / +1.5 Puck Line (NHL) or Run Line (MLB) odds,
    adjusted for empty-net rates (NHL) and projected game total (MLB).
    """
    sport_up = sport.strip().upper()
    p = max(0.05, min(0.95, ml_win_prob))

    if sport_up == "NHL":
        # NHL empty-net goals inflate 2+ goal wins when total is higher
        one_goal_share = max(0.22, min(0.36, 0.31 - (proj_total - 6.0) * 0.015))
    else:
        # MLB lower-scoring games have higher 1-run game rates
        one_goal_share = max(0.22, min(0.35, 0.29 - (proj_total - 8.5) * 0.012))

    if side_is_favorite:
        cover_minus_1_5 = max(0.05, p * (1.0 - one_goal_share))
        cover_plus_1_5 = min(0.95, p + (1.0 - p) * one_goal_share)
    else:
        cover_minus_1_5 = max(0.05, p * (1.0 - one_goal_share))
        cover_plus_1_5 = min(0.95, p + (1.0 - p) * one_goal_share)

    return {
        "minus_1_5_fair_odds": prob_to_american(cover_minus_1_5),
        "plus_1_5_fair_odds": prob_to_american(cover_plus_1_5),
    }


def calculate_ev_and_kelly(
    true_prob: float,
    american_odds: int,
    kelly_fraction: float = 0.25,
    max_single_bet_units: float = 3.0,
) -> Dict[str, float]:
    """
    Computes Expected Value (EV %) and Fractional Kelly Unit Size (1 unit = 1% bankroll).
    Never discards negative or small edges so 100% of markets are logged and ranked.
    """
    p = max(0.005, min(0.995, true_prob))
    q = 1.0 - p
    dec = american_to_decimal(american_odds)
    b = dec - 1.0

    ev_pct = ((p * b) - q) * 100.0
    if b <= 0 or ev_pct <= 0:
        kelly_units = 0.0
    else:
        full_kelly_pct = ((p * b) - q) / b
        kelly_units = min(max_single_bet_units, max(0.0, full_kelly_pct * kelly_fraction * 100.0))

    return {
        "true_prob_pct": round(p * 100.0, 2),
        "implied_prob_pct": round(american_to_implied_prob(american_odds) * 100.0, 2),
        "ev_pct": round(ev_pct, 2),
        "kelly_units": round(kelly_units, 2),
    }


def apply_daily_slate_exposure_cap(
    plays: List[Dict[str, Any]],
    max_daily_units: float = 12.0,
) -> List[Dict[str, Any]]:
    """
    Scales down Fractional Kelly unit sizes proportionally if total concurrent slate
    exposure exceeds max_daily_units (e.g., 12 units = 12% of bankroll).
    """
    total_units = sum(max(0.0, float(p.get("kelly_units", 0.0))) for p in plays)
    if total_units <= max_daily_units or total_units <= 0:
        return plays

    scale = max_daily_units / total_units
    for p in plays:
        raw_u = float(p.get("kelly_units", 0.0))
        p["kelly_units"] = round(raw_u * scale, 2)
        p["exposure_scaled"] = True
    return plays


def calculate_clv(
    bet_odds: int,
    closing_odds: int,
    bet_line: Optional[float] = None,
    closing_line: Optional[float] = None,
) -> Dict[str, float]:
    """
    Computes Closing Line Value (CLV) in probability difference and American cents,
    plus line difference for spreads/totals/props.
    """
    bet_prob = american_to_implied_prob(bet_odds)
    close_prob = american_to_implied_prob(closing_odds)
    clv_prob_diff = round((close_prob - bet_prob) * 100.0, 2)

    # Approximate American cents gained (positive = beat closing price)
    clv_cents = round((closing_odds - bet_odds) if (bet_odds > 0 and closing_odds > 0) else (clv_prob_diff * 4.5), 1)
    clv_line_diff = 0.0
    if bet_line is not None and closing_line is not None:
        clv_line_diff = round(bet_line - closing_line, 2)

    return {
        "clv_cents": clv_cents,
        "clv_prob_diff": clv_prob_diff,
        "clv_line_diff": clv_line_diff,
    }


def analyze_three_wave_movement(game: Dict[str, Any]) -> Dict[str, Any]:
    """
    Tracks Morning -> Afternoon -> Pre-Game deltas for Spread, Total, and Moneyline,
    and flags Early Afternoon Steam, Late Steam, and Reverse Line Movement (RLM).
    """
    if game.get("late_injury_reset_at"):
        return {
            "spread_move_total": 0.0,
            "total_move_total": 0.0,
            "ml_prob_move_home": 0.0,
            "steam_flag": "RESET_2HR_INJURY",
            "rlm_flag": None,
        }

    m_sp = game.get("morning_spread_home")
    a_sp = game.get("afternoon_spread_home")
    p_sp = game.get("pregame_spread_home")

    m_tot = game.get("morning_total")
    p_tot = game.get("pregame_total")

    m_ml_h = game.get("morning_ml_home")
    p_ml_h = game.get("pregame_ml_home")

    spread_move = round((p_sp - m_sp), 2) if (m_sp is not None and p_sp is not None) else 0.0
    early_sp_move = round((a_sp - m_sp), 2) if (m_sp is not None and a_sp is not None) else 0.0
    late_sp_move = round((p_sp - a_sp), 2) if (a_sp is not None and p_sp is not None) else 0.0

    total_move = round((p_tot - m_tot), 2) if (m_tot is not None and p_tot is not None) else 0.0
    ml_prob_move = 0.0
    if m_ml_h is not None and p_ml_h is not None:
        ml_prob_move = round((american_to_implied_prob(p_ml_h) - american_to_implied_prob(m_ml_h)) * 100.0, 2)

    steam_flag = None
    if abs(early_sp_move) >= 1.5 and abs(late_sp_move) >= 1.0:
        steam_flag = "MULTI_WAVE_STEAM"
    elif abs(early_sp_move) >= 1.5:
        steam_flag = "EARLY_AFTERNOON_STEAM"
    elif abs(late_sp_move) >= 1.5:
        steam_flag = "LATE_PREGAME_STEAM"

    # Reverse Line Movement check against public ticket %
    rlm_flag = None
    dk_home_tix = game.get("dk_spread_home_tickets")
    if dk_home_tix is not None and abs(spread_move) >= 1.0:
        if dk_home_tix >= 65.0 and spread_move > 0:
            rlm_flag = "RLM_AWAY"
        elif dk_home_tix <= 35.0 and spread_move < 0:
            rlm_flag = "RLM_HOME"

    return {
        "spread_move_total": spread_move,
        "total_move_total": total_move,
        "ml_prob_move_home": ml_prob_move,
        "steam_flag": steam_flag,
        "rlm_flag": rlm_flag,
    }

def calculate_confidence_score(
    ev_pct: float,
    true_prob: float,
    hold_pct: float = 4.5,
    sharp_aligned: bool = False,
    steam_or_rlm: bool = False,
) -> float:
    """
    Produces a continuous 0-100 Confidence Score (never discards small edges).
    Combines EV %, probability edge, low market hold bonus, and sharp/steam confirmation.
    """
    base = 50.0
    ev_component = max(-25.0, min(28.0, ev_pct * 2.4))
    prob_component = (true_prob - 0.50) * 18.0
    hold_bonus = max(-4.0, min(4.0, (4.8 - hold_pct) * 1.2))
    sharp_bonus = 4.5 if sharp_aligned else 0.0
    move_bonus = 4.5 if steam_or_rlm else 0.0

    raw_score = base + ev_component + prob_component + hold_bonus + sharp_bonus + move_bonus
    return round(max(1.0, min(99.0, raw_score)), 1)


def settle_bet_result(
    market: str,
    side: str,
    line: Optional[float],
    odds: int,
    units: float,
    home_score: Optional[float],
    away_score: Optional[float],
    status: str = "FINAL",
    dead_heat_divisor: float = 1.0,
) -> Dict[str, Any]:
    """
    Settles WIN, LOSS, PUSH, VOID (retirements/walkovers/DNP), and Golf Dead-Heat tie splits.
    """
    status_up = (status or "FINAL").strip().upper()
    if status_up in {"VOID", "CANCELLED", "POSTPONED", "DNP", "WALKOVER", "RETIRED"}:
        return {"result": "VOID", "net_units": 0.0}

    if home_score is None or away_score is None:
        return {"result": "PENDING", "net_units": 0.0}

    dec = american_to_decimal(odds)
    win_profit = units * (dec - 1.0)

    # Golf Dead-Heat Tie Split (e.g., 2-way tie for last Top-10 spot -> divisor = 2.0)
    if dead_heat_divisor > 1.0:
        effective_stake = units / dead_heat_divisor
        dead_heat_return = (effective_stake * dec) - units
        return {"result": "DEAD_HEAT", "net_units": round(dead_heat_return, 3)}

    mkt = market.strip().upper()
    sd = side.strip().upper()

    if mkt == "SPREAD" and line is not None:
        margin = (home_score - away_score) if sd == "HOME" else (away_score - home_score)
        cover_diff = margin + line
        if abs(cover_diff) < 1e-6:
            return {"result": "PUSH", "net_units": 0.0}
        if cover_diff > 0:
            return {"result": "WIN", "net_units": round(win_profit, 3)}
        return {"result": "LOSS", "net_units": round(-units, 3)}

    if mkt == "TOTAL" and line is not None:
        total_pts = home_score + away_score
        if abs(total_pts - line) < 1e-6:
            return {"result": "PUSH", "net_units": 0.0}
        is_over = sd == "OVER"
        won = (total_pts > line) if is_over else (total_pts < line)
        return {"result": "WIN" if won else "LOSS", "net_units": round(win_profit if won else -units, 3)}

    # Moneyline / Head-to-Head
    if abs(home_score - away_score) < 1e-6:
        return {"result": "PUSH", "net_units": 0.0}
    won = (home_score > away_score) if sd == "HOME" else (away_score > home_score)
    return {"result": "WIN" if won else "LOSS", "net_units": round(win_profit if won else -units, 3)}


def blend_rolling_windows(
    season_val: float,
    last_10: float,
    last_5: float,
    last_3: float,
    weights: Tuple[float, float, float, float] = (0.35, 0.25, 0.25, 0.15),
) -> float:
    """Blends season baseline with rolling windows (Last 10, Last 5, Last 3)."""
    w_s, w_10, w_5, w_3 = weights
    total_w = w_s + w_10 + w_5 + w_3
    if total_w <= 0:
        return season_val
    return round(
        (season_val * w_s + last_10 * w_10 + last_5 * w_5 + last_3 * w_3) / total_w,
        4,
    )


if __name__ == "__main__":
    p_cover = margin_to_cover_prob(proj_margin=4.2, spread_line=-2.5, sport="NFL")
    ev_info = calculate_ev_and_kelly(p_cover, -110)
    conf = calculate_confidence_score(ev_info["ev_pct"], p_cover, hold_pct=4.35, sharp_aligned=True)
    print("NFL -2.5 Hook Cover Prob:", round(p_cover * 100, 2), "%")
    print("EV & Fractional Kelly:", ev_info, "| Confidence:", conf)

