import json
import math
from datetime import datetime
from typing import Any, Dict, List
import numpy as np
from sklearn.linear_model import LogisticRegression, Ridge
from database import get_connection

MIN_BASELINE_EVENTS = 150
RETRAIN_CADENCE = 50

def compute_brier_and_log_loss(probs: List[float], outcomes: List[int]) -> Dict[str, float]:
    if not probs or len(probs) != len(outcomes):
        return {'brier_score': 0.25, 'log_loss': 0.6931}
    brier_sum, ll_sum, eps = 0.0, 0.0, 1e-6
    for p_raw, y in zip(probs, outcomes):
        p = max(eps, min(1.0 - eps, float(p_raw)))
        brier_sum += (p - y) ** 2
        ll_sum += -(y * math.log(p) + (1 - y) * math.log(1.0 - p))
    n = len(probs)
    return {'brier_score': round(brier_sum / n, 4), 'log_loss': round(ll_sum / n, 4)}

def compute_splits_source_weights(sport: str, db_path=None) -> Dict[str, Dict[str, float]]:
    sport_up = sport.strip().upper()
    weights = {'DraftKings': {'SPREAD': 1.0, 'TOTAL': 1.0, 'ML': 1.0}, 'Cleatz': {'SPREAD': 1.0, 'TOTAL': 1.0, 'ML': 1.0}}
    with get_connection(db_path) as conn:
        for source in ('DraftKings', 'Cleatz'):
            for mkt in ('SPREAD', 'TOTAL', 'ML'):
                row = conn.execute("SELECT COUNT(*) AS n, COALESCE(SUM(net_units), 0.0) AS net_u FROM gap_performance WHERE sport = ? AND source = ? AND market = ? AND graded = 1 AND result IN ('WIN', 'LOSS');", (sport_up, source, mkt)).fetchone()
                n = int(row['n'] or 0)
                if n >= 25:
                    roi = float(row['net_u']) / n
                    shrink = min(1.0, n / 150.0)
                    weights[source][mkt] = round(max(0.50, min(1.60, 1.0 + (roi * 2.5 * shrink))), 3)
    return weights

def compute_entity_residual_biases(sport: str, db_path=None) -> Dict[str, float]:
    sport_up = sport.strip().upper()
    biases = {}
    with get_connection(db_path) as conn:
        rows = conn.execute('SELECT home_team, away_team, home_score, away_score, proj_margin_home FROM games WHERE sport = ? AND graded = 1 AND proj_margin_home IS NOT NULL AND home_score IS NOT NULL AND away_score IS NOT NULL;', (sport_up,)).fetchall()
        accum = {}
        for r in rows:
            res = (float(r['home_score']) - float(r['away_score'])) - float(r['proj_margin_home'])
            accum.setdefault(r['home_team'], []).append(res)
            accum.setdefault(r['away_team'], []).append(-res)
        for ent, vals in accum.items():
            if len(vals) >= 8:
                biases[ent] = round((sum(vals) / len(vals)) * 0.35, 3)
    return biases

def _derive_home_win_prob(row) -> float:
    tp = row['true_prob']
    side = (row['top_side'] or '').strip().upper()
    if tp is not None:
        p = float(tp)
        away_up = row['away_team'].strip().upper() if row['away_team'] else ''
        return max(0.01, min(0.99, 1.0 - p)) if side in ('AWAY', away_up) else max(0.01, min(0.99, p))
    return 1.0 / (1.0 + math.exp(-float(row['proj_margin_home'] or 0.0) * 0.15))

def run_chronological_shadow_test(sport: str, db_path=None) -> Dict[str, Any]:
    sport_up = sport.strip().upper()
    with get_connection(db_path) as conn:
        rows = conn.execute('SELECT event_id, game_date, home_team, away_team, home_score, away_score, proj_margin_home, true_prob, top_side, clv_prob_diff, clv_cents FROM games WHERE sport = ? AND graded = 1 AND home_score IS NOT NULL AND away_score IS NOT NULL AND proj_margin_home IS NOT NULL ORDER BY game_date ASC;', (sport_up,)).fetchall()
    total_n = len(rows)
    if total_n < MIN_BASELINE_EVENTS:
        return {'ready': False, 'graded_count': total_n, 'needed': MIN_BASELINE_EVENTS - total_n}
    split_idx = int(total_n * 0.75)
    def build_matrix(subset):
        X, ym, yw, bp, clvs = [], [], [], [], []
        for r in subset:
            am = float(r['home_score']) - float(r['away_score'])
            if am == 0: continue
            hp = _derive_home_win_prob(r)
            X.append([float(r['proj_margin_home'] or 0.0), hp, float(r['clv_prob_diff'] or 0.0)])
            ym.append(am); yw.append(1 if am > 0 else 0); bp.append(hp)
            if r['clv_cents'] is not None: clvs.append(float(r['clv_cents']))
        return np.array(X), np.array(ym), np.array(yw), bp, (round(sum(clvs)/len(clvs), 3) if clvs else 0.0)
    X_tr, ym_tr, yw_tr, _, _ = build_matrix(rows[:split_idx])
    X_te, ym_te, yw_te, bp_te, avg_clv = build_matrix(rows[split_idx:])
    if len(X_tr) < 50 or len(X_te) < 20 or len(set(yw_tr)) < 2:
        return {'ready': False, 'graded_count': total_n, 'reason': 'Insufficient class diversity'}
    ridge = Ridge(alpha=5.0).fit(X_tr, ym_tr)
    clf = LogisticRegression(C=0.5, max_iter=500).fit(X_tr, yw_tr)
    sp = clf.predict_proba(X_te)[:, 1].tolist()
    bm = compute_brier_and_log_loss(bp_te, yw_te.tolist())
    sm = compute_brier_and_log_loss(sp, yw_te.tolist())
    gain = round(bm['brier_score'] - sm['brier_score'], 4)
    imp = sm['brier_score'] < bm['brier_score'] and sm['log_loss'] < bm['log_loss']
    return {'ready': True, 'graded_count': total_n, 'avg_clv_cents': avg_clv, 'baseline_metrics': bm, 'shadow_metrics': sm, 'shadow_test_gain': gain, 'improved': imp, 'proposed_ridge_weights': {'proj_margin_weight': round(float(ridge.coef_[0]), 4), 'home_prob_weight': round(float(ridge.coef_[1]), 4), 'clv_feedback_weight': round(float(ridge.coef_[2]), 4), 'intercept': round(float(ridge.intercept_), 4)}}

def run_sport_diagnostics(sport: str, force: bool = False, db_path=None) -> Dict[str, Any]:
    sport_up = sport.strip().upper()
    sr = run_chronological_shadow_test(sport_up, db_path=db_path)
    if not sr.get('ready'):
        return {'sport': sport_up, 'status': 'ACCUMULATING_DATA', 'graded_count': sr.get('graded_count', 0), 'needed': sr.get('needed', 0)}
    gc = sr['graded_count']
    with get_connection(db_path) as conn:
        lr = conn.execute('SELECT sample_size FROM diagnostics_log WHERE sport = ? ORDER BY diag_id DESC LIMIT 1;', (sport_up,)).fetchone()
        lc = int(lr['sample_size']) if lr else 0
        if not force and (gc - lc) < RETRAIN_CADENCE and lc > 0:
            return {'sport': sport_up, 'status': 'WAITING_FOR_CADENCE', 'graded_count': gc, 'next_retrain_at': lc + RETRAIN_CADENCE}
        payload = {'ridge_weights': sr['proposed_ridge_weights'], 'splits_source_weights': compute_splits_source_weights(sport_up, db_path=db_path), 'entity_residual_biases': compute_entity_residual_biases(sport_up, db_path=db_path), 'baseline_metrics': sr['baseline_metrics'], 'shadow_metrics': sr['shadow_metrics']}
        st = 'PENDING' if sr['improved'] else 'REJECTED_NO_GAIN'
        now = datetime.utcnow().isoformat()
        cur = conn.execute('INSERT INTO diagnostics_log (sport, run_ts, sample_size, brier_score, log_loss, avg_clv_cents, proposed_weights_json, shadow_test_gain, approval_status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);', (sport_up, now, gc, sr['shadow_metrics']['brier_score'], sr['shadow_metrics']['log_loss'], sr['avg_clv_cents'], json.dumps(payload), sr['shadow_test_gain'], st))
        did = cur.lastrowid
    return {'sport': sport_up, 'diag_id': did, 'approval_status': st, 'sample_size': gc, 'shadow_test_gain': sr['shadow_test_gain']}

def approve_diagnostic_proposal(diag_id: int, approve: bool = True, db_path=None) -> Dict[str, Any]:
    ns = 'APPROVED' if approve else 'DISMISSED'
    now = datetime.utcnow().isoformat()
    with get_connection(db_path) as conn:
        conn.execute('UPDATE diagnostics_log SET approval_status = ?, approved_at = ? WHERE diag_id = ?;', (ns, now, diag_id))
    return {'diag_id': diag_id, 'approval_status': ns, 'approved_at': now}

if __name__ == '__main__':
    print('=== DIAGNOSTICS.PY PHASE 3 SELF-TEST ===')
    print('Sample Calibration Metrics:', compute_brier_and_log_loss([0.65, 0.55, 0.72, 0.40, 0.60], [1, 0, 1, 0, 1]))
    print('NBA Diagnostics Check:', run_sport_diagnostics('NBA', force=True))
