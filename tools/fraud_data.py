"""Make data/fraud/ from the folder that `scenarios/healthy_but_wrong.py --export DIR` wrote in the fraud repo.

    python tools/fraud_data.py DIR

Adds what hash() gave each category in 12 separate Python starts, which is what "restart the service" shows.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "data/fraud"
KEEP = ("transaction_id", "amount", "timestamp", "merchant_category", "card_type", "device_type", "ip_country", "billing_country",
        "shipping_country", "velocity_1h", "velocity_24h", "time_since_last_txn", "avg_amount_30d", "amount_vs_avg_ratio",
        "merchant_fraud_rate_30d", "is_fraud", "fraud_pattern")

source = Path(sys.argv[1])
meta = json.loads((source / "meta.json").read_text(encoding="utf-8"))
payments = [{k: p[k] for k in KEEP if k in p} for p in json.loads((source / "payments.json").read_text(encoding="utf-8"))]
values = sorted({v for classes in meta["label_encoders"].values() for v in classes} | {"unknown"})
code = "import json,sys; print(json.dumps({v: hash(v) % 10000 for v in json.loads(sys.argv[1])}))"
starts = [json.loads(subprocess.run([sys.executable, "-c", code, json.dumps(values)], env={**os.environ, "PYTHONHASHSEED": str(n)},
                                    check=True, capture_output=True, text=True).stdout) for n in range(1, 13)]
(OUT / "model.json").write_bytes((source / "model.json").read_bytes())
(OUT / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
(OUT / "payments.json").write_text(json.dumps(payments), encoding="utf-8")
(OUT / "restarts.json").write_text(json.dumps(starts), encoding="utf-8")
print(len(payments), "payments,", sum(p["is_fraud"] for p in payments), "fraud; visa:", [s["visa"] for s in starts])
