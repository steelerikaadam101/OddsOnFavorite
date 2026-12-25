import itertools
import json
from datetime import datetime
from typing import Any, Dict, List, Optional
from base_sport import (
    american_to_decimal,
    calculate_confidence_score,
    calculate_ev_and_kelly,
    decimal_to_american,
)
from database import get_connection


def build_parlay_combinations(
    candidates: List[Dict[str, Any]],
    tab_category: str = "GAME_LINES",
    leg_counts: Optional[List[int]] = None,
    top_n: int = 25,
    max_per_event_usage: int = 4,
    same_game_corr_penalty: float = 0.035,
) -> List[Dict[str, Any]]:
    """
    Generates ranked 2-leg and 3-leg parlay combinations across all 9 sports.
    - tab_category: 'GAME_LINES', 'PLAYER_PROPS', or 'MIXED'
    - Enforces diversity caps so a single event/player isn't over-exposed.
    - Applies a correlation penalty when multiple legs come from the same event_id.
    """
    if not candidates:
        return []

    if leg_counts is None:
        leg_counts = [2, 3]

    # Sort pool by Confidence Score descending and cap candidate pool for fast combinations
    sorted_pool = sorted(
        candidates,
        key=lambda x: (float(x.get("confidence_score", 0.0)), float(x.get("ev_pct", 0.0))),
        reverse=True,
    )[:22]

    all_combos: List[Dict[str, Any]] = []

    for k in leg_counts:
        if len(sorted_pool) < k:
            continue
        for combo in itertools.combinations(sorted_pool, k):
            event_ids = [leg["event_id"] for leg in combo]
            # Prevent contradictory legs on the exact same market & event
            market_keys = {(leg["event_id"], leg.get("market", ""), leg.get("player_name", "")) for leg in combo}
            if len(market_keys) < k:
                continue

            # Mixed tab requires at least 1 game line and 1 player prop
            if tab_category == "MIXED":
                leg_types = {leg.get("leg_type", "GAME") for leg in combo}
                if not ({"GAME", "PROP"}.issubset(leg_types)):
                    continue

            # Calculate combined probability with same-game correlation adjustment
            unique_events = len(set(event_ids))
            same_game_pairs = k - unique_events
            corr_penalty = round(same_game_pairs * same_game_corr_penalty, 4)

            raw_prob = 1.0
            combined_dec = 1.0
            for leg in combo:
                p = max(0.05, min(0.95, float(leg.get("true_prob", 0.52))))
                raw_prob *= p
                combined_dec *= american_to_decimal(int(leg.get("odds", -110)))

            adj_prob = max(0.01, min(0.95, raw_prob * (1.0 - corr_penalty)))
            combined_american = decimal_to_american(combined_dec)
            ev_info = calculate_ev_and_kelly(adj_prob, combined_american, kelly_fraction=0.15, max_single_bet_units=1.5)
            conf = calculate_confidence_score(
                ev_info["ev_pct"],
                adj_prob,
                hold_pct=4.5,
                sharp_aligned=(same_game_pairs == 0),
            )

            all_combos.append({
                "tab_category": tab_category,
                "leg_count": k,
                "legs": list(combo),
                "combined_true_prob": round(adj_prob * 100.0, 2),
                "combined_odds": combined_american,
                "ev_pct": ev_info["ev_pct"],
                "kelly_units": ev_info["kelly_units"],
                "confidence_score": conf,
                "correlation_penalty": corr_penalty,
            })

    # Rank strongest to weakest and apply diversity cap across returned parlays
    all_combos.sort(key=lambda x: (x["confidence_score"], x["ev_pct"]), reverse=True)
    final_list: List[Dict[str, Any]] = []
    event_usage_counts: Dict[str, int] = {}

    for item in all_combos:
        if len(final_list) >= max(1, min(50, int(top_n))):
            break
        leg_events = [leg["event_id"] for leg in item["legs"]]
        if any(event_usage_counts.get(eid, 0) >= max_per_event_usage for eid in leg_events):
            continue
        for eid in leg_events:
            event_usage_counts[eid] = event_usage_counts.get(eid, 0) + 1
        final_list.append(item)

    return final_list


def recalculate_parlay_settlement(
    legs: List[Dict[str, Any]],
    units: float = 1.0,
) -> Dict[str, Any]:
    """
    Settles a 2-leg or 3-leg parlay with automatic DNP / VOID / PUSH leg recalculation:
    - Any LOSS -> entire parlay is LOSS (-units).
    - Any VOID or PUSH leg drops out (multiplier = 1.0) and remaining active legs recalculate.
    - If all legs VOID/PUSH -> parlay settles as VOID (0.0 net units).
    """
    active_dec = 1.0
    active_legs = 0

    for leg in legs:
        res = (leg.get("result") or "PENDING").strip().upper()
        if res == "PENDING":
            return {"result": "PENDING", "net_units": 0.0, "recalculated_odds": None}
        if res == "LOSS":
            return {"result": "LOSS", "net_units": round(-units, 3), "recalculated_odds": None}
        if res in {"VOID", "PUSH", "DNP", "WALKOVER", "RETIRED"}:
            continue
        if res == "WIN":
            active_dec *= american_to_decimal(int(leg.get("odds", -110)))
            active_legs += 1

    if active_legs == 0:
        return {"result": "VOID", "net_units": 0.0, "recalculated_odds": 100}

    net_profit = units * (active_dec - 1.0)
    return {
        "result": "WIN",
        "net_units": round(net_profit, 3),
        "recalculated_odds": decimal_to_american(active_dec),
    }


def save_generated_parlays(
    game_date: str,
    parlays: List[Dict[str, Any]],
    db_path=None,
) -> int:
    """Saves generated parlay combinations into `parlays_log`."""
    now = datetime.utcnow().isoformat()
    saved = 0
    with get_connection(db_path) as conn:
        for idx, p in enumerate(parlays, start=1):
            pid = f"PARLAY::{game_date}::{p['tab_category']}::{p['leg_count']}L::{idx}"
            conn.execute("""
                INSERT OR REPLACE INTO parlays_log (
                    parlay_id, game_date, tab_category, leg_count, legs_json,
                    combined_true_prob, combined_odds, ev_pct, kelly_units,
                    confidence_score, correlation_penalty, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """, (
                pid,
                game_date,
                p["tab_category"],
                p["leg_count"],
                json.dumps(p["legs"]),
                p["combined_true_prob"],
                p["combined_odds"],
                p["ev_pct"],
                p["kelly_units"],
                p["confidence_score"],
                p["correlation_penalty"],
                now,
            ))
            saved += 1
        conn.commit()
    return saved


if __name__ == "__main__":
    sample_candidates = [
        {"event_id": "NFL::2026-12-27::1::Packers@Bears", "leg_type": "GAME", "market": "SPREAD", "selection": "Packers -2.5", "odds": -110, "true_prob": 0.565, "ev_pct": 7.86, "confidence_score": 71.2},
        {"event_id": "NBA::2026-12-27::1::Spurs@Knicks", "leg_type": "GAME", "market": "TOTAL", "selection": "Over 211.5", "odds": -112, "true_prob": 0.558, "ev_pct": 5.62, "confidence_score": 65.4},
        {"event_id": "NBA::2026-12-27::1::Spurs@Knicks", "leg_type": "PROP", "player_name": "Jalen Brunson", "market": "PTS", "selection": "Over 26.5", "odds": -115, "true_prob": 0.575, "ev_pct": 7.50, "confidence_score": 69.8},
    ]
    mixed = build_parlay_combinations(sample_candidates, tab_category="MIXED", leg_counts=[2, 3], top_n=10)
    print("Mixed Parlays Built:", len(mixed))
    if mixed:
        print("Top Mixed Combo:", mixed[0]["combined_odds"], "EV:", mixed[0]["ev_pct"], "%")
    settled = recalculate_parlay_settlement([
        {"odds": -110, "result": "WIN"},
        {"odds": -115, "result": "VOID"},
    ])
    print("Void-Recalculated Settlement:", settled)
