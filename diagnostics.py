import json
import math
from datetime import datetime
from typing import Any, Dict, List, Optional
import numpy as np
from sklearn.linear_model import LogisticRegression, Ridge

from database import get_connection

MIN_BASELINE_EVENTS = 150
RETRAIN_CADENCE = 50

def compute_brier_and_log_loss(probs: List[float], outcomes: List[int]) -> Dict[str, float]:
    """Computes Brier Score (lower is better, 0.25 = coin flip) and Log-Loss."""
    if not probs or len(probs) != len(outcomes):
        return {"brier_score": 0.25, "log_loss": 0.6931}

    brier_sum = 0.0
    ll_sum = 0.0
    eps = 1e-6

    for p_raw, y in zip(probs, outcomes):
        p = max(eps, min(1.0 - eps, float(p_raw)))
        brier_sum += (p - y) ** 2
        ll_sum += -(y * math.log(p) + (1 - y) * math.log(1.0 - p))

    n = len(probs)
    return {
        "brier_score": round(brier_sum / n, 4),
        "log_loss": round(ll_sum / n, 4),
    }

def compute_splits_source_weights(sport: str, db_path=None) -> Dict[str, Dict[str, float]]:
    """
    Learns separate DraftKings vs. Cleatz market weights across SPREAD, TOTAL, and ML
    based on graded ROI % and sample depth in `gap_performance`.
    """
    sport_up = sport.strip().upper()
    weights: Dict[str, Dict[str, float]] = {
        "DraftKings": {"SPREAD": 1.0, "TOTAL": 1.0, "ML": 1.0},
        "Cleatz": {"SPREAD": 1.0, "TOTAL": 1.0, "ML": 1.0},
    }

    with get_connection(db_path) as conn:
        for source in ("DraftKings", "Cleatz"):
            for mkt in ("SPREAD", "TOTAL", "ML"):
                row = conn.execute("""
                    SELECT COUNT(*) AS n, COALESCE(SUM(net_units), 0.0) AS net_u
                    FROM gap_performance
                    WHERE sport = ? AND source = ? AND market = ? AND graded = 1 AND result IN ('WIN', 'LOSS');
                """, (sport_up, source, mkt)).fetchone()

                n = int(row["n"] or 0)
                if n >= 25:
                    roi = float(row["net_u"]) / n
                    # Shrink toward 1.0 based on sample size; bounded between 0.50x and 1.60x
                    shrink = min(1.0, n / 150.0)
                    learned = 1.0 + (roi * 2.5 * shrink)
                    weights[source][mkt] = round(max(0.50, min(1.60, learned)), 3)

    return weights

def compute_entity_residual_biases(sport: str, db_path=None) -> Dict[str, float]:
    """
    Tracks systematic team/athlete projection residuals (Actual Margin - Projected Margin)
    to auto-correct persistent over- or under-valuation per team/athlete.
    """
    sport_up = sport.strip().upper()
    biases: Dict[str, float] = {}

    with get_connection(db_path) as conn:
        rows = conn.execute("""
            SELECT home_team, away_team, home_score, away_score, proj_margin_home
            FROM games
            WHERE sport = ? AND graded = 1 AND proj_margin_home IS NOT NULL
              AND home_score IS NOT NULL AND away_score IS NOT NULL;
        """, (sport_up,)).fetchall()

        accum: Dict[str, List[float]] = {}
        for r in rows:
            actual_margin = float(r["home_score"]) - float(r["away_score"])
            residual = actual_margin - float(r["proj_margin_home"])
            accum.setdefault(r["home_team"], []).append(residual)
            accum.setdefault(r["away_team"], []).append(-residual)

        for entity, res_list in accum.items():
            if len(res_list) >= 8:
                mean_res = sum(res_list) / len(res_list)
                # Damped 35% adjustment to prevent overfitting noise
                biases[entity] = round(mean_res * 0.35, 3)

    return biases

def run_chronological_shadow_test(sport: str, db_path=None) -> Dict[str, Any]:
    """
    Runs strict chronological walk-forward validation (train on earlier dates,
    test on subsequent unseen dates) using Ridge & LogisticRegression.
    """
    sport_up = sport.strip().upper()
    with get_connection(db_path) as conn:
        rows = conn.execute("""
            SELECT event_id, start_time, home_score, away_score,
                   proj_margin_home, true_prob_home,
                   spread_move, total_move, ml_prob_move, clv_prob_diff
            FROM games
            WHERE sport = ? AND graded = 1
              AND home_score IS NOT NULL AND away_score IS NOT NULL
              AND proj_margin_home IS NOT NULL AND true_prob_home IS NOT NULL
            ORDER BY start_time ASC;
        """, (sport_up,)).fetchall()

    total_n = len(rows)
    if total_n < MIN_BASELINE_EVENTS:
        return {
            "ready": False,
            "graded_count": total_n,
            "needed": MIN_BASELINE_EVENTS - total_n,
        }

    split_idx = int(total_n * 0.75)
    train_rows = rows[:split_idx]
    test_rows = rows[split_idx:]

    def build_matrix(subset):
        X, y_margin, y_win, base_probs = [], [], [], []
        for r in subset:
            actual_m = float(r["home_score"]) - float(r["away_score"])
            if actual_m == 0:
                continue
            X.append([
                float(r["proj_margin_home"] or 0.0),
                float(r["spread_move"] or 0.0),
                float(r["ml_prob_move"] or 0.0),
                float(r["clv_prob_diff"] or 0.0),
            ])
            y_margin.append(actual_m)
            y_win.append(1 if actual_m > 0 else 0)
            base_probs.append(float(r["true_prob_home"]))
        return np.array(X), np.array(y_margin), np.array(y_win), base_probs

    X_train, ym_train, yw_train, _ = build_matrix(train_rows)
    X_test, ym_test, yw_test, base_test_probs = build_matrix(test_rows)

    if len(X_train) < 50 or len(X_test) < 20 or len(set(yw_train)) < 2:
        return {"ready": False, "graded_count": total_n, "reason": "Insufficient non-push class diversity"}

    ridge = Ridge(alpha=5.0)
    ridge.fit(X_train, ym_train)

    clf = LogisticRegression(C=0.5, max_iter=500)
    clf.fit(X_train, yw_train)
    shadow_probs = clf.predict_proba(X_test)[:, 1].tolist()

    baseline_metrics = compute_brier_and_log_loss(base_test_probs, yw_test.tolist())
    shadow_metrics = compute_brier_and_log_loss(shadow_probs, yw_test.tolist())

    improved = (
        shadow_metrics["brier_score"] < baseline_metrics["brier_score"]
        and shadow_metrics["log_loss"] < baseline_metrics["log_loss"]
    )

    return {
        "ready": True,
        "graded_count": total_n,
        "train_n": len(X_train),
        "test_n": len(X_test),
        "baseline_metrics": baseline_metrics,
        "shadow_metrics": shadow_metrics,
        "improved": improved,
        "proposed_ridge_weights": {
            "proj_margin_weight": round(float(ridge.coef_[0]), 4),
            "spread_move_weight": round(float(ridge.coef_[1]), 4),
            "ml_prob_move_weight": round(float(ridge.coef_[2]), 4),
            "clv_feedback_weight": round(float(ridge.coef_[3]), 4),
            "intercept": round(float(ridge.intercept_), 4),
        },
    }


def run_sport_diagnostics(sport: str, force: bool = False, db_path=None) -> Dict[str, Any]:
    """
    Evaluates whether a sport has hit the 150-event baseline and 50-event retrain cadence.
    Logs candidate weight updates to `diagnostics_log` with PENDING_APPROVAL status.
    """
    sport_up = sport.strip().upper()
    shadow_res = run_chronological_shadow_test(sport_up, db_path=db_path)

    if not shadow_res.get("ready"):
        return {
            "sport": sport_up,
            "status": "ACCUMULATING_DATA",
            "graded_count": shadow_res.get("graded_count", 0),
            "needed": shadow_res.get("needed", 0),
        }

    graded_count = shadow_res["graded_count"]

    with get_connection(db_path) as conn:
        last_run = conn.execute("""
            SELECT graded_count_at_run FROM diagnostics_log
            WHERE sport = ? ORDER BY id DESC LIMIT 1;
        """, (sport_up,)).fetchone()

        last_count = int(last_run["graded_count_at_run"]) if last_run else 0
        if not force and (graded_count - last_count) < RETRAIN_CADENCE and last_count > 0:
            return {
                "sport": sport_up,
                "status": "WAITING_FOR_CADENCE",
                "graded_count": graded_count,
                "next_retrain_at": last_count + RETRAIN_CADENCE,
            }

        splits_weights = compute_splits_source_weights(sport_up, db_path=db_path)
        residual_biases = compute_entity_residual_biases(sport_up, db_path=db_path)

        payload = {
            "ridge_weights": shadow_res["proposed_ridge_weights"],
            "splits_source_weights": splits_weights,
            "entity_residual_biases": residual_biases,
        }

        status = "PENDING_APPROVAL" if shadow_res["improved"] else "REJECTED_NO_GAIN"
        now_iso = datetime.utcnow().isoformat()

        cur = conn.execute("""
            INSERT INTO diagnostics_log (
                sport, run_timestamp, graded_count_at_run,
                baseline_brier, shadow_brier, baseline_log_loss, shadow_log_loss,
                proposed_weights_json, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
        """, (
            sport_up,
            now_iso,
            graded_count,
            shadow_res["baseline_metrics"]["brier_score"],
            shadow_res["shadow_metrics"]["brier_score"],
            shadow_res["baseline_metrics"]["log_loss"],
            shadow_res["shadow_metrics"]["log_loss"],
            json.dumps(payload),
            status,
        ))
        diag_id = cur.lastrowid

    return {
        "sport": sport_up,
        "diagnostic_id": diag_id,
        "status": status,
        "graded_count": graded_count,
        "baseline_metrics": shadow_res["baseline_metrics"],
        "shadow_metrics": shadow_res["shadow_metrics"],
        "proposed_payload": payload,
    }


def approve_diagnostic_proposal(diagnostic_id: int, approve: bool = True, db_path=None) -> Dict[str, Any]:
    """Human-in-the-loop approval helper called from the Streamlit Admin Diagnostics drawer."""
    new_status = "APPROVED" if approve else "DISMISSED"
    now_iso = datetime.utcnow().isoformat()
    with get_connection(db_path) as conn:
        conn.execute("""
            UPDATE diagnostics_log
            SET status = ?, reviewed_at = ?
            WHERE id = ?;
        """, (new_status, now_iso, diagnostic_id))
    return {"diagnostic_id": diagnostic_id, "status": new_status, "reviewed_at": now_iso}


if __name__ == "__main__":
    print("=== DIAGNOSTICS.PY PHASE 3 SELF-TEST ===")
    sample_probs = [0.65, 0.55, 0.72, 0.40, 0.60]
    sample_outcomes = [1, 0, 1, 0, 1]
    metrics = compute_brier_and_log_loss(sample_probs, sample_outcomes)
    print("Sample Calibration Metrics:", metrics)
    res = run_sport_diagnostics("NBA", force=True)
    print("NBA Diagnostics Check:", res)
