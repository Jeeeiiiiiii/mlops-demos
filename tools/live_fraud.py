"""Make the payments and the model for the live fraud page (docs/fraud/data.js), with the fraud project's own code.

    ../fraud-detection-mlops/.venv/Scripts/python tools/live_fraud.py ../fraud-detection-mlops

Two things differ from the project's measured results, both on purpose:
- Frauds come from every country equally. The project's generator prefers six countries, and a public map shouldn't paint those red.
- A shop sells the same thing in its frauds as in its honest payments (the generator's --one-category-per-shop).
Three datasets were tried. The page plays the third, because its share of missed fraud is the closest to the average of the three.
"""
import base64
import json
import logging
import os
import subprocess
import sys
import tempfile
import warnings
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = Path(sys.argv[1]).resolve()
SEED, START = 3, datetime(2025, 1, 25, 8, tzinfo=timezone.utc)       # a Saturday morning, a few hours into the payments training never saw
sys.path[:0] = [str(REPO), str(REPO / "data"), str(REPO / "scenarios")]
os.environ["FEEDBACK_DB_PATH"] = str(Path(tempfile.gettempdir()) / "live-fraud-feedback.db")
os.environ["LOG_LEVEL"] = "ERROR"
warnings.filterwarnings("ignore")

import fraud_patterns  # noqa: E402
import generate_transactions as generator  # noqa: E402
import healthy_but_wrong as scenario  # noqa: E402
import numpy as np  # noqa: E402
from data.stage0_features import compute_features  # noqa: E402
from serving import predict  # noqa: E402

logging.disable(logging.CRITICAL)
fraud_patterns.COUNTRIES[:] = generator.COUNTRIES
fraud_patterns.HIGH_RISK_COUNTRIES[:] = generator.COUNTRIES
with tempfile.TemporaryDirectory() as tmp:
    df = compute_features(generator.generate_dataset(n_transactions=60_000, output_dir=tmp, seed=SEED, one_category_per_shop=True))
model, meta = scenario.fit(df)
new = scenario.newest(df)
new = new[new.timestamp >= START.isoformat()].reset_index(drop=True)
predict._cached_model = model
predict._REVIEW_THRESHOLD_EXPLICIT = False
predict._use_metadata(meta)
starts = json.loads((ROOT / "data/fraud/restarts.json").read_text(encoding="utf-8"))       # what hash() gave in 12 real Python starts
rows = new.to_dict("records")
fixed = np.vstack([predict._extract_features(r) for r in rows])
bug = fixed.copy()
for i, name in enumerate(predict.FEATURE_KEYS):
    if name in predict.CATEGORICAL_KEYS:
        bug[:, i] = [starts[0][str(r.get(name, "unknown"))] for r in rows]


def result(features) -> dict:
    allowed, fraud = predict._predict(features) < predict.REVIEW_THRESHOLD, new.is_fraud.values == 1
    return {"frauds": int(fraud.sum()), "missed": int((allowed & fraud).sum()), "lost": round(float(new.amount[allowed & fraud].sum()), 2),
            "honestStopped": int((~allowed & ~fraud).sum())}


def pack(values, kind: str) -> str:
    a = np.asarray(values)
    out = a.astype(kind)
    assert kind == "<f4" or (out == a).all(), kind
    return base64.b64encode(out.tobytes()).decode()


trees = json.loads(model.get_booster().save_raw("json"))["learner"]["gradient_booster"]["model"]["trees"]
feature, value, left, sizes = [], [], [], []
for t in trees:
    down = t["left_children"]
    assert all(r == a + 1 for a, r in zip(down, t["right_children"]) if a != -1), "the right child is always the next one"
    feature += [f if a != -1 else 255 for f, a in zip(t["split_indices"], down)]         # 255 marks a leaf, and then the value is its score
    value += t["split_conditions"]
    left += [max(a, 0) for a in down]
    sizes.append(len(down))
classes = {k: v for k, v in meta["label_encoders"].items() if k in ("merchant_category", "card_type", "device_type", "ip_country")}
place = {k: {v: i for i, v in enumerate(vs)} for k, vs in classes.items()}
kinds = ["none", *sorted(k for k in new.fraud_pattern.unique() if k != "none")]
code = {"shop": ("merchant_category", "merchant_category"), "card": ("card_type", "card_type"), "device": ("device_type", "device_type"),
        "used": ("ip_country", "ip_country"), "home": ("billing_country", "ip_country"), "to": ("shipping_country", "ip_country")}
columns = {k: pack([place[c][v] for v in new[col]], "u1") for k, (col, c) in code.items()}
columns |= {"time": pack([int(datetime.fromisoformat(t).timestamp()) for t in new.timestamp], "<u4"), "cents": pack((new.amount * 100).round(), "<u4"),
            "hour1": pack(new.velocity_1h, "u1"), "hour24": pack(new.velocity_24h, "u1"), "since": pack(new.time_since_last_txn, "<f4"),
            "usual": pack(new.avg_amount_30d, "<f4"), "ratio": pack(new.amount_vs_avg_ratio, "<f4"), "risk": pack(new.merchant_fraud_rate_30d, "<f4"),
            "user": pack(new.user_id.str.removeprefix("user_").astype(int), "<u4"), "kind": pack([kinds.index(k) for k in new.fraud_pattern], "u1")}
commit = subprocess.run(["git", "-C", str(REPO), "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
data = {"madeWith": f"fraud-detection-mlops {commit}, seed {SEED}", "count": len(new), "start": int(START.timestamp()), "review": predict.REVIEW_THRESHOLD,
        "block": predict.BLOCK_THRESHOLD, "usualForNew": meta["history_defaults"]["avg_amount_30d"], "classes": classes, "kinds": kinds,
        "result": {"fixed": result(fixed), "bug": result(bug)}, "starts": starts,
        "trees": {"sizes": sizes, "feature": pack(feature, "u1"), "value": pack(value, "<f4"), "left": pack(left, "u1")}, "columns": columns}
(ROOT / "docs/fraud").mkdir(parents=True, exist_ok=True)
(ROOT / "docs/fraud/data.js").write_text("// Written by tools/live_fraud.py: made-up payments and the trained model.\nconst FRAUD = " + json.dumps(data)
                                         + ";\nif (typeof module !== \"undefined\") module.exports = FRAUD;\n", encoding="utf-8", newline="\n")
keep = ROOT / "data/live-fraud"                                    # the same model as a file, for the test that compares the page with the service
keep.mkdir(parents=True, exist_ok=True)
model.save_model(keep / "model.json")
(keep / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
print(len(new), "payments;", data["result"], (ROOT / "docs/fraud/data.js").stat().st_size // 1000, "KB")
