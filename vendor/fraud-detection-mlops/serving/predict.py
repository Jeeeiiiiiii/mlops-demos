#!/usr/bin/env python3
"""
Fraud Scoring Service
=====================
FastAPI microservice that scores enriched transactions for fraud probability.

Endpoints
---------
- POST /score           Score a single enriched transaction.
- POST /score/batch     Score up to 200 transactions in a single request.
- GET  /health          Liveness: the process is up.
- GET  /ready           Readiness: 503 until a model and its encoders are loaded.
- GET  /metrics         Prometheus metrics (text format).

The service loads the XGBoost model from MLflow on startup and caches it
in memory.  Warm-up predictions are executed during startup to ensure
the first real request meets the < 50 ms SLA.

Decision logic:
  - fraud_score >= BLOCK_THRESHOLD  -> action = "BLOCK"
  - fraud_score >= REVIEW_THRESHOLD -> action = "REVIEW"
  - otherwise                       -> action = "ALLOW"

All predictions are logged as structured JSON for the audit trail.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any

import numpy as np
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Response
from fastapi.responses import PlainTextResponse
from prometheus_client import (
    CollectorRegistry,
    Counter,
    Histogram,
    generate_latest,
)
from pydantic import BaseModel, Field

# Feedback store: persists predictions and joins them to ground-truth outcomes
# so we can compute the real production false-positive rate (Tier-2 #5).
try:
    from serving import feedback_store
except ImportError:  # when predict.py is imported as a top-level module (tests)
    import feedback_store

# ---------------------------------------------------------------------------
# Structured JSON logging
# ---------------------------------------------------------------------------

class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info and record.exc_info[0] is not None:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry)


_handler = logging.StreamHandler(sys.stdout)
_handler.setFormatter(_JsonFormatter())
logging.root.handlers = [_handler]
logging.root.setLevel(os.getenv("LOG_LEVEL", "INFO").upper())

logger = logging.getLogger("scoring_service")

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

MLFLOW_TRACKING_URI = os.getenv("MLFLOW_TRACKING_URI", "http://localhost:5000")
MODEL_NAME = os.getenv("MODEL_NAME", "fraud-detection-xgb")
MODEL_VERSION = os.getenv("MODEL_VERSION", "latest")
# Local wiring tests only: answer with random low scores when there is no model. Off by default, because
# "200 OK" with a made-up score looks exactly like a working fraud check.
ALLOW_STUB_MODEL = os.getenv("ALLOW_STUB_MODEL", "false").lower() == "true"
MODEL_RETRY_SECONDS = float(os.getenv("MODEL_RETRY_SECONDS", "30"))

REVIEW_THRESHOLD = float(os.getenv("REVIEW_THRESHOLD", "0.7"))
BLOCK_THRESHOLD = float(os.getenv("BLOCK_THRESHOLD", "0.9"))
# Whether the operator pinned REVIEW_THRESHOLD explicitly. If not, we adopt the
# model's trained optimal_threshold once it's loaded (see lifespan), so the
# statistically-optimal boundary the training job found is actually used instead
# of a generic 0.7 default. An explicit env value always wins (business override).
_REVIEW_THRESHOLD_EXPLICIT = "REVIEW_THRESHOLD" in os.environ
SERVICE_PORT = int(os.getenv("SERVICE_PORT", "8080"))


def _resolve_review_threshold(
    explicit: bool, model_threshold: float, configured: float, block: float
) -> float:
    """Decide the effective REVIEW threshold.

    Use the model's trained optimal_threshold when the operator did NOT pin
    REVIEW_THRESHOLD via env and that threshold is sane (in (0, BLOCK) so REVIEW
    never crosses BLOCK). Otherwise keep the configured value. Pure function so
    the policy is unit-testable without standing up the service.
    """
    if not explicit and 0.0 < model_threshold < block:
        return model_threshold
    return configured
MAX_BATCH_SIZE = int(os.getenv("MAX_BATCH_SIZE", "200"))

# Enrichment service orchestration (optional). When set, the /predict path
# fetches history features (velocity, 30d aggregates, merchant fraud rate) from
# the enrichment service before scoring. Left empty -> /predict uses neutral
# cold-start defaults, exactly as before. Kept opt-in so the scorer still works
# stand-alone and never blocks on a missing dependency.
ENRICHMENT_SERVICE_URL = os.getenv("ENRICHMENT_SERVICE_URL", "").rstrip("/")
# Hard cap so a slow/hung enrichment service can never break the scoring SLA;
# on timeout we fall back to cold-start defaults.
ENRICHMENT_TIMEOUT = float(os.getenv("ENRICHMENT_TIMEOUT", "0.5"))

# ---------------------------------------------------------------------------
# Prometheus metrics
# ---------------------------------------------------------------------------

REGISTRY = CollectorRegistry()

SCORING_LATENCY = Histogram(
    "scoring_latency_seconds",
    "Latency of fraud score computation (seconds).",
    buckets=[0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5],
    registry=REGISTRY,
)

FRAUD_SCORE_DIST = Histogram(
    "fraud_score",
    "Distribution of fraud scores returned by the model.",
    buckets=[0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0],
    registry=REGISTRY,
)

BLOCK_RATE = Counter(
    "block_rate",
    "Number of transactions blocked.",
    registry=REGISTRY,
)

REVIEW_RATE = Counter(
    "review_rate",
    "Number of transactions sent for review.",
    registry=REGISTRY,
)

ALLOW_RATE = Counter(
    "allow_rate",
    "Number of transactions allowed.",
    registry=REGISTRY,
)

SCORING_REQUESTS = Counter(
    "scoring_requests_total",
    "Total scoring requests.",
    labelnames=["endpoint", "status"],
    registry=REGISTRY,
)

SCORING_ERRORS = Counter(
    "scoring_errors_total",
    "Total scoring errors.",
    labelnames=["error_type"],
    registry=REGISTRY,
)

# --- Feedback-loop counters (incremented when a ground-truth outcome arrives) ---
# The false_positive_spike alert consumes fraud_false_positives_total and
# fraud_true_positives_total. positive = model flagged (action != ALLOW).
FALSE_POSITIVES = Counter(
    "fraud_false_positives_total",
    "Transactions the model flagged (BLOCK/REVIEW) that were actually legit.",
    registry=REGISTRY,
)
TRUE_POSITIVES = Counter(
    "fraud_true_positives_total",
    "Transactions the model flagged (BLOCK/REVIEW) that were actually fraud.",
    registry=REGISTRY,
)
FALSE_NEGATIVES = Counter(
    "fraud_false_negatives_total",
    "Transactions the model allowed that were actually fraud.",
    registry=REGISTRY,
)
TRUE_NEGATIVES = Counter(
    "fraud_true_negatives_total",
    "Transactions the model allowed that were actually legit.",
    registry=REGISTRY,
)
FEEDBACK_RECEIVED = Counter(
    "fraud_feedback_total",
    "Ground-truth outcomes received via /feedback.",
    labelnames=["outcome"],
    registry=REGISTRY,
)

# ---------------------------------------------------------------------------
# Model loading & caching
# ---------------------------------------------------------------------------

_cached_model = None
_cached_feature_names: list[str] | None = None
_cached_threshold: float = 0.5
# Maps categorical column -> ordered class list (LabelEncoder.classes_) saved by
# training. Used to encode categoricals the SAME way training did (no skew).
_label_encoders: dict[str, list[str]] = {}


def _load_model():
    """
    Load the XGBoost model from the MLflow Model Registry, together with the encoders and feature
    list training saved. All or nothing: a model without its encoders would answer every request
    with a confident score on scrambled inputs, so it is not served (see /ready).
    """
    global _cached_model
    try:
        import mlflow
        import mlflow.xgboost

        mlflow.set_tracking_uri(MLFLOW_TRACKING_URI)

        if MODEL_VERSION == "latest":
            model_uri = f"models:/{MODEL_NAME}/latest"
        else:
            model_uri = f"models:/{MODEL_NAME}/{MODEL_VERSION}"

        logger.info("Loading model from %s", model_uri)
        model = mlflow.xgboost.load_model(model_uri)
        model.set_params(n_jobs=1)      # one payment at a time: starting several threads takes longer than the work

        client = mlflow.MlflowClient()
        if MODEL_VERSION == "latest":
            # get_latest_versions is deprecated (tied to registry stages, being removed).
            versions = client.search_model_versions(f"name='{MODEL_NAME}'")
            run_id = max(versions, key=lambda mv: int(mv.version)).run_id
        else:
            run_id = client.get_model_version(MODEL_NAME, MODEL_VERSION).run_id

        meta_dir = mlflow.artifacts.download_artifacts(run_id=run_id, artifact_path="model_meta")
        meta_file = next(f for f in os.listdir(meta_dir) if f.endswith(".json"))
        with open(os.path.join(meta_dir, meta_file)) as fh:
            _use_metadata(json.load(fh))
        _cached_model = model
        logger.info("Model loaded with %d encoders. Threshold: %.2f", len(_label_encoders), _cached_threshold)

    except Exception as exc:
        logger.error("No usable model, refusing to score. Error: %s", exc)
        _cached_model = None


def _use_metadata(meta: dict[str, Any]) -> None:
    """Adopt what training saved next to the model, or raise if it doesn't match this service."""
    global _cached_feature_names, _cached_threshold, _cold_start, REVIEW_THRESHOLD
    if meta["feature_names"] != FEATURE_KEYS:
        raise ValueError("the model was trained on different features than this service sends")
    missing = [c for c in CATEGORICAL_KEYS if not meta["label_encoders"].get(c)]
    if missing:
        raise ValueError(f"no saved encoder for {', '.join(missing)}")
    _label_encoders.clear()
    _label_encoders.update(meta["label_encoders"])
    _cached_feature_names = meta["feature_names"]
    _cached_threshold = float(meta["optimal_threshold"])
    # Done here, with the encoders, so a model that is loaded later than startup brings its threshold too.
    REVIEW_THRESHOLD = _resolve_review_threshold(
        _REVIEW_THRESHOLD_EXPLICIT, _cached_threshold, REVIEW_THRESHOLD, BLOCK_THRESHOLD
    )
    _cold_start = {**HISTORY_DEFAULTS, **meta.get("history_defaults", {})}      # absent in models trained before this existed


async def _retry_loading() -> None:
    """MLflow may be down, or have no model yet, when this service starts. Keep trying instead of staying at 503."""
    while _cached_model is None and not ALLOW_STUB_MODEL:
        await asyncio.sleep(MODEL_RETRY_SECONDS)
        await asyncio.to_thread(_load_model)


def require_model() -> None:
    """Refuse to answer without a model, instead of answering with something that looks like a score."""
    if _cached_model is None and not ALLOW_STUB_MODEL:
        raise HTTPException(status_code=503, detail="no usable model is loaded")


def _warm_up_model():
    """
    Run a dummy prediction to force XGBoost to JIT-compile tree structures.
    This ensures the first real request meets the < 50 ms SLA.
    """
    if _cached_model is None:
        return
    try:
        n_features = _cached_model.n_features_in_
        dummy = np.zeros((1, n_features), dtype=np.float32)
        _cached_model.predict_proba(dummy)
        logger.info("Model warm-up complete (%d features)", n_features)
    except Exception as exc:
        logger.warning("Warm-up prediction failed: %s", exc)


def _predict(features: np.ndarray) -> np.ndarray:
    """
    Run model prediction. Returns fraud probabilities.
    """
    if _cached_model is not None:
        return _cached_model.predict_proba(features)[:, 1]
    if ALLOW_STUB_MODEL:
        return np.random.uniform(0.0, 0.3, size=features.shape[0])
    raise RuntimeError("no usable model is loaded")


# ---------------------------------------------------------------------------
# Feature vector extraction
# ---------------------------------------------------------------------------

# Feature ordering MUST match training's get_feature_columns()
# (CATEGORICAL + NUMERIC + HISTORY). The history block is computed offline by
# data/stage0_features.py and supplied live by the enrichment service. If this
# list drifts from training, the model is fed a mistranslated vector — the exact
# training-serving skew we guard against. tests/test_serving_feature_alignment.py
# asserts this equals train.get_feature_columns().
HISTORY_KEYS = [
    "velocity_1h", "velocity_24h", "time_since_last_txn",
    "avg_amount_30d", "amount_vs_avg_ratio", "merchant_fraud_rate_30d",
]

# "No history" as the model saw it in training. Stage 0 gives a new customer the median amount as their
# average, a number only training knows, so the model's own metadata overrides these (see _use_metadata).
# amount_vs_avg_ratio is worked out from the average below.
HISTORY_DEFAULTS: dict[str, float] = {
    "velocity_1h": 1.0, "velocity_24h": 1.0, "time_since_last_txn": -1.0,
    "avg_amount_30d": 0.0, "amount_vs_avg_ratio": 1.0,
    "merchant_fraud_rate_30d": 0.0,
}
_cold_start: dict[str, float] = dict(HISTORY_DEFAULTS)

CATEGORICAL_KEYS = [
    "merchant_category", "card_type", "device_type",
    "ip_country", "billing_country", "shipping_country",
    # IEEE-CIS fields (see data/ieee_cis.py); "unknown" when a caller omits them.
    "card_network", "email_domain", "billing_region",
]

FEATURE_KEYS = CATEGORICAL_KEYS + [
    "amount", "transaction_hour", "transaction_day_of_week",
    "billing_shipping_match", "ip_billing_match", "ip_shipping_match",
    "amount_log",
] + HISTORY_KEYS

# The enrichment service emits some history features under DIFFERENT names /
# windows than the model consumes. Map model feature -> enrichment field so the
# values line up. (velocity_1h <- velocity_1hr: same 1h window; velocity_24h <-
# transaction_count_24h: both 24h counts.) A mismatch here would be silent
# feature skew, so this map is the single translation point.
ENRICHMENT_TO_HISTORY = {
    "velocity_1h": "velocity_1hr",
    "velocity_24h": "transaction_count_24h",
    "time_since_last_txn": "time_since_last_txn",
    "avg_amount_30d": "avg_amount_30d",
    "amount_vs_avg_ratio": "amount_vs_avg_ratio",
    "merchant_fraud_rate_30d": "merchant_fraud_rate_30d",
}


async def _enrich_via_service(raw_txn: dict[str, Any]) -> dict[str, float]:
    """Fetch history features from the enrichment service for one raw txn.

    Returns a dict keyed by the model's HISTORY_KEYS (already name-translated).
    Best-effort: on any failure (disabled, unreachable, timeout, bad payload)
    returns {} so the caller transparently falls back to cold-start defaults.
    The scorer must never break because enrichment is down.
    """
    if not ENRICHMENT_SERVICE_URL:
        return {}

    # amount must be > 0 for the enrichment schema; skip if we can't satisfy it.
    if float(raw_txn.get("amount", 0.0)) <= 0:
        return {}

    payload = {
        "transaction_id": raw_txn.get("transaction_id", "unknown"),
        "user_id": raw_txn.get("user_id", "") or "unknown",
        "amount": float(raw_txn["amount"]),
        "merchant_id": raw_txn.get("merchant_id", "") or "unknown",
        "merchant_category": raw_txn.get("merchant_category", "unknown"),
        "card_type": raw_txn.get("card_type", "unknown"),
        "device_type": raw_txn.get("device_type", "unknown"),
        "ip_country": raw_txn.get("ip_country", "US"),
        "billing_country": raw_txn.get("billing_country", "US"),
        "shipping_country": raw_txn.get("shipping_country", "US"),
        "timestamp": raw_txn.get("timestamp", ""),
    }

    try:
        import httpx

        async with httpx.AsyncClient(timeout=ENRICHMENT_TIMEOUT) as client:
            resp = await client.post(
                f"{ENRICHMENT_SERVICE_URL}/enrich", json=payload
            )
            resp.raise_for_status()
            enriched = resp.json()
    except Exception as exc:
        # Degrade gracefully: log once, fall back to cold-start defaults.
        logger.warning("Enrichment lookup failed, using cold-start defaults: %s", exc)
        return {}

    # Translate enrichment field names -> model history keys.
    history: dict[str, float] = {}
    for model_key, src_key in ENRICHMENT_TO_HISTORY.items():
        if src_key in enriched and enriched[src_key] is not None:
            history[model_key] = float(enriched[src_key])
    return history

def _encode_categorical(col: str, value: str) -> int:
    """Encode a categorical value the SAME way training did.

    Uses the LabelEncoder classes saved by training (looked up per column).
    Unseen values map to len(classes_), matching training's convention
    (train.py engineer_features). There is no fallback on purpose: this used to
    be `hash(value) % 10000`, which kept every health check green while the model
    read scrambled inputs.
    """
    classes = _label_encoders.get(col)
    if not classes:
        if ALLOW_STUB_MODEL:
            return 0
        raise RuntimeError(f"no encoder loaded for {col}")
    try:
        return classes.index(value)
    except ValueError:
        return len(classes)


def _extract_features(txn: dict[str, Any]) -> np.ndarray:
    """Convert an enriched transaction dict to a numeric feature vector."""
    categoricals = CATEGORICAL_KEYS

    features = []
    for key in FEATURE_KEYS:
        if key in categoricals:
            features.append(float(_encode_categorical(key, str(txn.get(key, "unknown")))))
        elif key == "amount_log":
            features.append(float(np.log1p(txn.get("amount", 0.0))))
        elif key == "transaction_hour":
            ts_str = txn.get("timestamp", "")
            try:
                dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                features.append(float(dt.hour))
            except (ValueError, AttributeError):
                features.append(12.0)
        elif key == "transaction_day_of_week":
            ts_str = txn.get("timestamp", "")
            try:
                dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                features.append(float(dt.weekday()))
            except (ValueError, AttributeError):
                features.append(3.0)
        elif key == "billing_shipping_match":      # worked out here, like the other two: callers forget to send it
            features.append(float(txn.get("billing_country", "") == txn.get("shipping_country", "")))
        elif key == "ip_billing_match":
            features.append(float(txn.get("ip_country", "") == txn.get("billing_country", "")))
        elif key == "ip_shipping_match":
            features.append(float(txn.get("ip_country", "") == txn.get("shipping_country", "")))
        elif key == "amount_vs_avg_ratio" and txn.get(key) is None:
            # Same formula as Stage 0, also for a new customer.
            average = txn.get("avg_amount_30d") or _cold_start["avg_amount_30d"]
            features.append(round(float(txn.get("amount", 0.0)) / average, 4) if average else 1.0)
        elif key in HISTORY_DEFAULTS:
            value = txn.get(key)
            features.append(float(_cold_start[key] if value is None else value))
        else:
            features.append(float(txn.get(key, 0.0)))

    return np.array(features, dtype=np.float32)


# ---------------------------------------------------------------------------
# Request / response schemas
# ---------------------------------------------------------------------------

class ScoringRequest(BaseModel):
    """Enriched transaction payload from the enrichment service."""
    transaction_id: str
    user_id: str
    amount: float
    currency: str = "USD"
    merchant_id: str = ""
    merchant_category: str = "unknown"
    card_type: str = "unknown"
    device_type: str = "unknown"
    ip_country: str = "US"
    billing_country: str = "US"
    shipping_country: str = "US"
    card_network: str = "unknown"
    email_domain: str = "unknown"
    billing_region: str = "unknown"
    timestamp: str = ""

    # Enriched features (optional -- the model can work without them)
    velocity_10min: int = 0
    velocity_1hr: int = 0
    # Training-aligned velocity windows the model actually consumes (see
    # HISTORY_KEYS). Supplied by the enrichment service / Feast online store.
    # None = not known; the service then uses what training used for "no history".
    velocity_1h: int | None = None
    velocity_24h: int | None = None
    time_since_last_txn: float | None = None
    avg_amount_30d: float | None = None
    max_amount_30d: float = 0.0
    transaction_count_24h: int = 0
    unique_merchants_7d: int = 0
    unique_countries_7d: int = 0
    merchant_fraud_rate_30d: float | None = None
    merchant_avg_amount: float = 0.0
    merchant_category_risk_score: float = 0.0
    amount_vs_avg_ratio: float | None = None
    is_high_risk_category: int = 0
    is_odd_hour: int = 0


class ScoringResponse(BaseModel):
    """Fraud scoring result."""
    transaction_id: str
    fraud_score: float = Field(..., ge=0.0, le=1.0, description="Fraud probability [0,1].")
    action: str = Field(..., description="BLOCK, REVIEW, or ALLOW.")
    confidence: float = Field(..., ge=0.0, le=1.0, description="Model confidence.")
    threshold_used: float = Field(..., description="Decision threshold applied.")
    model_version: str = Field(..., description="Model version used for scoring.")
    scored_at: str = Field(..., description="ISO-8601 timestamp of scoring.")


# ---------------------------------------------------------------------------
# Application lifecycle
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Load and warm up model before accepting requests."""
    logger.info("Scoring service starting -- loading model")
    _load_model()
    _warm_up_model()

    try:
        feedback_store.init_db()
        logger.info("Feedback store ready at %s", feedback_store.FEEDBACK_DB_PATH)
    except Exception as exc:
        logger.warning("Feedback store init failed (feedback disabled): %s", exc)
    logger.info(
        "Ready. Thresholds: REVIEW >= %.2f, BLOCK >= %.2f",
        REVIEW_THRESHOLD, BLOCK_THRESHOLD,
    )
    retry = asyncio.create_task(_retry_loading())
    yield
    retry.cancel()
    feedback_store.close()
    logger.info("Scoring service shutting down")


app = FastAPI(
    title="Fraud Detection Scoring Service",
    version="1.0.0",
    lifespan=lifespan,
)


# ---------------------------------------------------------------------------
# Scoring logic
# ---------------------------------------------------------------------------

def _score_single(txn_dict: dict[str, Any]) -> ScoringResponse:
    """Score a single transaction and return the response."""
    features = _extract_features(txn_dict).reshape(1, -1)
    fraud_score = float(_predict(features)[0])

    # Determine action
    if fraud_score >= BLOCK_THRESHOLD:
        action = "BLOCK"
        BLOCK_RATE.inc()
    elif fraud_score >= REVIEW_THRESHOLD:
        action = "REVIEW"
        REVIEW_RATE.inc()
    else:
        action = "ALLOW"
        ALLOW_RATE.inc()

    # Confidence: how far the score is from the nearest threshold boundary
    if action == "BLOCK":
        confidence = min(1.0, (fraud_score - BLOCK_THRESHOLD) / (1.0 - BLOCK_THRESHOLD + 1e-9) * 0.5 + 0.5)
    elif action == "REVIEW":
        confidence = 0.5 + (fraud_score - REVIEW_THRESHOLD) / (BLOCK_THRESHOLD - REVIEW_THRESHOLD + 1e-9) * 0.3
    else:
        confidence = 1.0 - fraud_score

    confidence = round(max(0.0, min(1.0, confidence)), 4)

    FRAUD_SCORE_DIST.observe(fraud_score)

    response = ScoringResponse(
        transaction_id=txn_dict.get("transaction_id", "unknown"),
        fraud_score=round(fraud_score, 6),
        action=action,
        confidence=confidence,
        threshold_used=BLOCK_THRESHOLD if action == "BLOCK" else REVIEW_THRESHOLD,
        model_version=MODEL_VERSION if _cached_model is not None else "stub",
        scored_at=datetime.now(timezone.utc).isoformat(),
    )

    # Audit trail: log every prediction as structured JSON
    logger.info(
        json.dumps({
            "event": "prediction",
            "transaction_id": response.transaction_id,
            "user_id": txn_dict.get("user_id", ""),
            "amount": txn_dict.get("amount", 0),
            "fraud_score": response.fraud_score,
            "action": response.action,
            "confidence": response.confidence,
            "model_version": response.model_version,
        })
    )

    return response


def _persist_prediction(txn_dict: dict[str, Any], response: ScoringResponse) -> None:
    """Write a prediction to the feedback store, after the response has been sent.
    Best-effort: a store hiccup must never surface to the caller."""
    try:
        feedback_store.record_prediction(
            transaction_id=response.transaction_id,
            user_id=str(txn_dict.get("user_id", "")),
            amount=float(txn_dict.get("amount", 0) or 0),
            fraud_score=response.fraud_score,
            action=response.action,
            model_version=response.model_version,
        )
    except Exception as exc:
        logger.warning("Failed to persist prediction for feedback: %s", exc)


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@app.post("/score", response_model=ScoringResponse, dependencies=[Depends(require_model)])
async def score_transaction(
    request: ScoringRequest, background: BackgroundTasks
) -> ScoringResponse:
    """Score a single enriched transaction for fraud."""
    start = time.monotonic()
    try:
        txn_dict = request.model_dump()
        result = _score_single(txn_dict)
        # Persist AFTER the response is sent (threadpool) so the SQLite write is
        # off the hot path — see _persist_prediction.
        background.add_task(_persist_prediction, txn_dict, result)
        SCORING_REQUESTS.labels(endpoint="/score", status="success").inc()
        return result
    except Exception as exc:
        SCORING_ERRORS.labels(error_type="scoring_failure").inc()
        SCORING_REQUESTS.labels(endpoint="/score", status="error").inc()
        logger.exception("Scoring failed for txn=%s", request.transaction_id)
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    finally:
        SCORING_LATENCY.observe(time.monotonic() - start)


@app.post("/score/batch", response_model=list[ScoringResponse], dependencies=[Depends(require_model)])
async def score_batch(requests: list[ScoringRequest]) -> list[ScoringResponse]:
    """
    Score a batch of enriched transactions.

    For optimal throughput, the model runs vectorised inference on the
    entire batch rather than scoring one-by-one.

    NOTE: batch scoring intentionally does NOT write to the feedback store.
    This is the high-throughput bulk / replay path (also used by the drift job
    to score samples for prediction-PSI); persisting here would flood the
    feedback log with transactions that will never receive a real outcome.
    Production feedback is captured on the per-transaction /score and /predict
    paths, which are the live ingress.
    """
    if len(requests) > MAX_BATCH_SIZE:
        raise HTTPException(
            status_code=400,
            detail=f"Batch size {len(requests)} exceeds maximum {MAX_BATCH_SIZE}.",
        )

    start = time.monotonic()
    try:
        # Build feature matrix for vectorised inference
        txn_dicts = [r.model_dump() for r in requests]
        feature_matrix = np.vstack([
            _extract_features(t) for t in txn_dicts
        ])

        fraud_scores = _predict(feature_matrix)

        results = []
        for txn_dict, score in zip(txn_dicts, fraud_scores):
            score_f = float(score)

            if score_f >= BLOCK_THRESHOLD:
                action = "BLOCK"
                BLOCK_RATE.inc()
            elif score_f >= REVIEW_THRESHOLD:
                action = "REVIEW"
                REVIEW_RATE.inc()
            else:
                action = "ALLOW"
                ALLOW_RATE.inc()

            if action == "BLOCK":
                confidence = min(1.0, (score_f - BLOCK_THRESHOLD) / (1.0 - BLOCK_THRESHOLD + 1e-9) * 0.5 + 0.5)
            elif action == "REVIEW":
                confidence = 0.5 + (score_f - REVIEW_THRESHOLD) / (BLOCK_THRESHOLD - REVIEW_THRESHOLD + 1e-9) * 0.3
            else:
                confidence = 1.0 - score_f
            confidence = round(max(0.0, min(1.0, confidence)), 4)

            FRAUD_SCORE_DIST.observe(score_f)

            results.append(ScoringResponse(
                transaction_id=txn_dict.get("transaction_id", "unknown"),
                fraud_score=round(score_f, 6),
                action=action,
                confidence=confidence,
                threshold_used=BLOCK_THRESHOLD if action == "BLOCK" else REVIEW_THRESHOLD,
                model_version=MODEL_VERSION if _cached_model is not None else "stub",
                scored_at=datetime.now(timezone.utc).isoformat(),
            ))

            # Audit trail
            logger.info(json.dumps({
                "event": "prediction",
                "transaction_id": txn_dict.get("transaction_id", ""),
                "fraud_score": round(score_f, 6),
                "action": action,
            }))

        SCORING_REQUESTS.labels(endpoint="/score/batch", status="success").inc()
        return results

    except Exception as exc:
        SCORING_ERRORS.labels(error_type="batch_scoring_failure").inc()
        SCORING_REQUESTS.labels(endpoint="/score/batch", status="error").inc()
        logger.exception("Batch scoring failed")
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    finally:
        SCORING_LATENCY.observe(time.monotonic() - start)


# ---------------------------------------------------------------------------
# Compatibility endpoint for payment-service integration
# ---------------------------------------------------------------------------
# The payment-service calls POST /predict with a simplified payload.
# This wraps the internal scoring logic and returns the format it expects.
# ---------------------------------------------------------------------------

class PredictRequest(BaseModel):
    """Simplified request from payment-service."""
    amount: float
    merchant_category: str = "unknown"
    customer_id: str = ""
    ip_address: str = "unknown"
    billing_country: str = "US"
    shipping_country: str = "US"
    device_id: str = "unknown"
    card_type: str = "unknown"
    card_network: str = "unknown"
    email_domain: str = "unknown"
    billing_region: str = "unknown"


@app.post("/predict", dependencies=[Depends(require_model)])
async def predict_for_payment_service(
    request: PredictRequest, background: BackgroundTasks
) -> dict[str, Any]:
    """
    Simplified scoring endpoint for the payment-service.

    Accepts the payment-service payload format and returns:
      {"decision": "ALLOW|REVIEW|BLOCK", "score": 0.xx, "risk_factors": [...], "model_version": "..."}
    """
    start = time.monotonic()
    try:
        txn_dict = {
            "transaction_id": f"pay_{int(time.time() * 1000)}",
            "user_id": request.customer_id,
            "amount": request.amount,
            "merchant_category": request.merchant_category,
            "card_type": request.card_type,
            "card_network": request.card_network,
            "email_domain": request.email_domain,
            "billing_region": request.billing_region,
            "device_type": "desktop" if request.device_id == "unknown" else "mobile",
            "ip_country": request.billing_country,
            "billing_country": request.billing_country,
            "shipping_country": request.shipping_country,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

        # Orchestration: pull history features (velocity, 30d aggregates,
        # merchant fraud rate) from the enrichment service. No-op + cold-start
        # defaults if ENRICHMENT_SERVICE_URL is unset or the service is down.
        history = await _enrich_via_service(txn_dict)
        if history:
            txn_dict.update(history)

        result = _score_single(txn_dict)
        background.add_task(_persist_prediction, txn_dict, result)

        # Derive risk factors from transaction features
        risk_factors = []
        if request.amount > 5000:
            risk_factors.append("high_amount")
        elif request.amount > 1000:
            risk_factors.append("elevated_amount")
        if request.billing_country != request.shipping_country:
            risk_factors.append("geo_mismatch")
        if request.device_id == "unknown":
            risk_factors.append("unknown_device")
        if request.merchant_category in ("gambling", "crypto", "gift_cards"):
            risk_factors.append("high_risk_category")

        SCORING_REQUESTS.labels(endpoint="/predict", status="success").inc()

        return {
            "decision": result.action,
            "score": result.fraud_score,
            "risk_factors": risk_factors,
            "model_version": result.model_version,
        }

    except Exception as exc:
        SCORING_ERRORS.labels(error_type="predict_failure").inc()
        SCORING_REQUESTS.labels(endpoint="/predict", status="error").inc()
        logger.exception("Predict failed")
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    finally:
        SCORING_LATENCY.observe(time.monotonic() - start)


# ---------------------------------------------------------------------------
# Feedback loop: record ground-truth outcomes and report production metrics
# ---------------------------------------------------------------------------

class FeedbackRequest(BaseModel):
    """Ground-truth outcome for a previously-scored transaction."""
    transaction_id: str = Field(..., description="ID returned by a prior /score.")
    is_fraud: bool = Field(..., description="True if the transaction was truly fraud.")


@app.post("/feedback")
async def record_feedback(request: FeedbackRequest) -> dict[str, Any]:
    """
    Attach a real outcome (fraud / not fraud) to a scored transaction and update
    the confusion-matrix counters. Outcomes typically arrive hours-to-days later
    from chargebacks, disputes, or manual review.
    """
    joined = feedback_store.record_outcome(request.transaction_id, request.is_fraud)
    if joined is None:
        raise HTTPException(
            status_code=404,
            detail=f"Unknown transaction_id '{request.transaction_id}' (never scored).",
        )

    flagged = feedback_store.is_flagged(joined["action"])
    fraud = request.is_fraud
    if flagged and fraud:
        TRUE_POSITIVES.inc()
        outcome = "true_positive"
    elif flagged and not fraud:
        FALSE_POSITIVES.inc()
        outcome = "false_positive"
    elif not flagged and fraud:
        FALSE_NEGATIVES.inc()
        outcome = "false_negative"
    else:
        TRUE_NEGATIVES.inc()
        outcome = "true_negative"
    FEEDBACK_RECEIVED.labels(outcome=outcome).inc()

    logger.info(json.dumps({
        "event": "feedback",
        "transaction_id": request.transaction_id,
        "action": joined["action"],
        "is_fraud": int(fraud),
        "outcome": outcome,
    }))

    return {
        "transaction_id": request.transaction_id,
        "action": joined["action"],
        "is_fraud": fraud,
        "outcome": outcome,
    }


@app.get("/feedback/metrics")
async def feedback_metrics() -> dict[str, Any]:
    """
    Production confusion matrix computed from all labelled predictions:
    precision, recall, and the false-positive rate the alerts watch.
    """
    return feedback_store.compute_metrics()


@app.get("/ready", dependencies=[Depends(require_model)])
async def ready() -> dict[str, Any]:
    """Readiness probe: 503 keeps traffic away until a model and its encoders are loaded."""
    return {"ready": True, "stub": _cached_model is None}


@app.get("/health")
async def health() -> dict[str, Any]:
    """Liveness probe: the process is up. It says nothing about the answers; use /ready for traffic."""
    model_loaded = _cached_model is not None
    return {
        "status": "healthy" if model_loaded else "degraded",
        "service": "scoring",
        "version": "1.0.0",
        "model_loaded": model_loaded,
        "model_name": MODEL_NAME,
        "model_version": MODEL_VERSION,
        "review_threshold": REVIEW_THRESHOLD,
        "block_threshold": BLOCK_THRESHOLD,
    }


@app.get("/metrics")
async def metrics() -> Response:
    """Prometheus metrics endpoint."""
    data = generate_latest(REGISTRY)
    return PlainTextResponse(content=data.decode("utf-8"), media_type="text/plain")


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=SERVICE_PORT, log_level="info")
