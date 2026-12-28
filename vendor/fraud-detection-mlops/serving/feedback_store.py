#!/usr/bin/env python3
"""
Feedback Store — Ground-Truth Join for the Fraud Scoring Service
================================================================
Closes the MLOps feedback loop: every prediction is persisted, and when the
real outcome of a transaction becomes known (a chargeback, a resolved dispute,
a manual-review decision) it is joined back to that prediction. From the joined
data we can compute the confusion matrix the model is actually achieving in
production — precision, recall, and crucially the FALSE POSITIVE RATE that the
false_positive_spike alert watches.

Why this exists
---------------
Before this, predictions were only written to the stdout audit log and never
joined to outcomes, so the false-positive rate the README advertised could not
actually be computed. This module is the missing join.

Storage
-------
SQLite, single table, one row per transaction. Chosen for zero-dependency
durability in local/dev; the same interface (record_prediction / record_outcome
/ compute_metrics) would back onto Postgres or BigQuery in production by
swapping this module. Connections are opened per-call (SQLite handles this
cleanly and it sidesteps cross-thread sharing under Uvicorn's threadpool).

"Positive" (model-flagged) definition
--------------------------------------
A prediction counts as POSITIVE if its action is not ALLOW (i.e. BLOCK or
REVIEW — the model raised a flag). This keeps REVIEW outcomes in the confusion
matrix instead of discarding them. FP = flagged but legitimate; the exact case
the false-positive alert cares about.
"""

from __future__ import annotations

import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any

FEEDBACK_DB_PATH = os.getenv("FEEDBACK_DB_PATH", "/app/data/feedback.db")

# One open connection per database file, used by one thread at a time.
_connections: dict[str, sqlite3.Connection] = {}
_lock = threading.Lock()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def is_flagged(action: str) -> bool:
    """A prediction is 'positive' (model raised a flag) when it is not ALLOW."""
    return action.upper() != "ALLOW"


@contextmanager
def _connect(path: str | None = None):
    """The open connection for this database; commits on success, rolls back on an error.

    It stays open on purpose. Opening the file for every payment took 8 ms, and up to 51 ms (measured on a
    Windows laptop); a write on an open connection takes 0.1 ms. synchronous=NORMAL with WAL also skips one
    fsync per commit, at the cost of the last few rows if the operating system crashes.
    """
    db = path or FEEDBACK_DB_PATH
    with _lock:
        conn = _connections.get(db)
        if conn is None:
            conn = sqlite3.connect(db, timeout=5.0, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA synchronous=NORMAL")
            _connections[db] = conn
        with conn:
            yield conn


def close() -> None:
    """Close every connection, so the last writes are in the file and the file can be moved or deleted."""
    with _lock:
        while _connections:
            _connections.popitem()[1].close()


def init_db(path: str | None = None) -> None:
    """Create the predictions table if it does not exist."""
    db = path or FEEDBACK_DB_PATH
    os.makedirs(os.path.dirname(db) or ".", exist_ok=True)
    with _connect(db) as conn:
        # WAL lets readers (metrics) and the writer proceed concurrently and,
        # with synchronous=NORMAL, makes commits cheap. Set once; it persists.
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS predictions (
                transaction_id TEXT PRIMARY KEY,
                user_id        TEXT,
                amount         REAL,
                fraud_score    REAL,
                action         TEXT,
                model_version  TEXT,
                scored_at      TEXT,
                is_fraud       INTEGER,   -- NULL until outcome is known
                outcome_at     TEXT       -- NULL until outcome is known
            )
            """
        )
        # Index to make the "labelled rows" scan in compute_metrics cheap.
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_predictions_is_fraud "
            "ON predictions(is_fraud)"
        )


def record_prediction(
    transaction_id: str,
    user_id: str,
    amount: float,
    fraud_score: float,
    action: str,
    model_version: str,
    path: str | None = None,
) -> None:
    """
    Persist a prediction. First write wins for a given transaction_id, so a
    re-score never clobbers an outcome that has already been recorded.
    Best-effort by contract: the caller wraps this so scoring never fails if
    the store is briefly unavailable.
    """
    with _connect(path) as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO predictions
                (transaction_id, user_id, amount, fraud_score, action,
                 model_version, scored_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                transaction_id, user_id, float(amount), float(fraud_score),
                action, model_version, _now_iso(),
            ),
        )


def record_outcome(
    transaction_id: str,
    is_fraud: bool,
    path: str | None = None,
) -> dict[str, Any] | None:
    """
    Attach a ground-truth outcome to a previously-scored transaction.

    Returns the joined prediction row (as a dict incl. action & fraud_score) so
    the caller can update Prometheus counters, or None if the transaction_id was
    never scored (unknown → caller should 404).
    """
    with _connect(path) as conn:
        row = conn.execute(
            "SELECT * FROM predictions WHERE transaction_id = ?",
            (transaction_id,),
        ).fetchone()
        if row is None:
            return None
        conn.execute(
            "UPDATE predictions SET is_fraud = ?, outcome_at = ? "
            "WHERE transaction_id = ?",
            (1 if is_fraud else 0, _now_iso(), transaction_id),
        )
        result = dict(row)
        result["is_fraud"] = 1 if is_fraud else 0
        return result


def compute_metrics(path: str | None = None) -> dict[str, Any]:
    """
    Compute the production confusion matrix from all labelled predictions.

    positive = flagged (action != ALLOW); actual positive = is_fraud == 1.

      TP: flagged     & fraud        FP: flagged     & legit
      FN: allowed     & fraud        TN: allowed     & legit

    Returns counts plus precision, recall, false_discovery_rate, false_positive_rate,
    false_negative_rate and accuracy. Rates are None when their denominator is
    zero (not yet enough feedback), never a divide-by-zero.
    """
    with _connect(path) as conn:
        total_predictions = conn.execute(
            "SELECT COUNT(*) FROM predictions"
        ).fetchone()[0]
        rows = conn.execute(
            "SELECT action, is_fraud FROM predictions WHERE is_fraud IS NOT NULL"
        ).fetchall()

    tp = fp = fn = tn = 0
    for r in rows:
        flagged = is_flagged(r["action"])
        fraud = r["is_fraud"] == 1
        if flagged and fraud:
            tp += 1
        elif flagged and not fraud:
            fp += 1
        elif not flagged and fraud:
            fn += 1
        else:
            tn += 1

    def _safe(num: int, den: int) -> float | None:
        return round(num / den, 4) if den else None

    return {
        "total_predictions": total_predictions,
        "labelled": len(rows),
        "confusion_matrix": {
            "true_positives": tp,
            "false_positives": fp,
            "false_negatives": fn,
            "true_negatives": tn,
        },
        "precision": _safe(tp, tp + fp),
        "recall": _safe(tp, tp + fn),
        # Share of flags that were wrong, 1 - precision. This is what the alert watches.
        "false_discovery_rate": _safe(fp, fp + tp),
        # Share of honest payments that were flagged. A different, much smaller number.
        "false_positive_rate": _safe(fp, fp + tn),
        "false_negative_rate": _safe(fn, fn + tp),
        "accuracy": _safe(tp + tn, tp + fp + fn + tn),
    }
