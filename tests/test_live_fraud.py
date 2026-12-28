"""The live fraud page scores in JavaScript. It has to give the same answers as the project's Python service, for every payment."""
import base64
import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pytest

import demos.common  # noqa: F401  (puts the copied project code on the path)

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "docs/fraud"
node = shutil.which("node")
pytestmark = pytest.mark.skipif(not node, reason="needs Node.js")


def javascript(code: str):
    out = subprocess.run([node, "-e", f"const F=require('./data.js'),s=require('./model.js').load(F);{code}"], cwd=PAGE, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@pytest.fixture(scope="module")
def service():
    """The scoring service's own code with this page's model, and the page's payments as the service would receive them."""
    import xgboost as xgb

    from serving import predict

    before = {k: getattr(predict, k) for k in ("_cached_model", "_label_encoders", "_cold_start", "REVIEW_THRESHOLD") if hasattr(predict, k)}
    model = xgb.XGBClassifier(n_jobs=2)
    model.load_model(ROOT / "data/live-fraud/model.json")
    predict._cached_model = model
    predict._use_metadata(json.loads((ROOT / "data/live-fraud/meta.json").read_text(encoding="utf-8")))
    data = json.loads((PAGE / "data.js").read_text(encoding="utf-8").split("const FRAUD = ", 1)[1].split(";\nif (typeof", 1)[0])
    kind = dict.fromkeys(("time", "cents", "user"), "<u4") | dict.fromkeys(("since", "usual", "ratio", "risk"), "<f4")
    c = {k: np.frombuffer(base64.b64decode(v), kind.get(k, "u1")) for k, v in data["columns"].items()}
    k = data["classes"]
    payments = [{"amount": int(c["cents"][i]) / 100, "timestamp": datetime.fromtimestamp(int(c["time"][i]), timezone.utc).isoformat(),
                 "merchant_category": k["merchant_category"][c["shop"][i]], "card_type": k["card_type"][c["card"][i]],
                 "device_type": k["device_type"][c["device"][i]], "ip_country": k["ip_country"][c["used"][i]],
                 "billing_country": k["ip_country"][c["home"][i]], "shipping_country": k["ip_country"][c["to"][i]],
                 "velocity_1h": float(c["hour1"][i]), "velocity_24h": float(c["hour24"][i]), "time_since_last_txn": float(c["since"][i]),
                 "avg_amount_30d": float(c["usual"][i]), "amount_vs_avg_ratio": float(c["ratio"][i]), "merchant_fraud_rate_30d": float(c["risk"][i])}
                for i in range(data["count"])]
    yield predict, data, payments, c["kind"] > 0
    for name, value in before.items():
        setattr(predict, name, value)


def test_every_score_is_the_same_as_the_python_service(service):
    predict, data, payments, fraud = service
    fixed = np.vstack([predict._extract_features(p) for p in payments])
    amount = np.array([p["amount"] for p in payments])
    page = javascript("const n=[...Array(s.count).keys()].map(s.payment);"
                      "console.log(JSON.stringify([null,F.starts[0],F.starts[7]].map(c=>n.map(p=>s.score(p,c)))))")
    for start, scores in zip((None, 0, 7), page):
        X = fixed.copy()
        if start is not None:
            for i, name in enumerate(predict.FEATURE_KEYS):
                if name in predict.CATEGORICAL_KEYS:
                    X[:, i] = [data["starts"][start][str(p.get(name, "unknown"))] for p in payments]
        python, scores = predict._predict(X), np.array(scores)
        assert np.abs(python - scores).max() < 1e-6
        for limit in (data["review"], data["block"]):
            assert ((python >= limit) == (scores >= limit)).all()
        allowed, said = scores < data["review"], data["result"]["fixed" if start is None else "bug"]
        assert said == {"frauds": int(fraud.sum()), "missed": int((allowed & fraud).sum()), "lost": round(float(amount[allowed & fraud].sum()), 2),
                        "honestStopped": int((~allowed & ~fraud).sum())}


def test_the_limits_are_the_services_own(service):
    predict, data, *_ = service
    assert (data["review"], data["block"]) == (predict.REVIEW_THRESHOLD, predict.BLOCK_THRESHOLD)


def test_every_country_has_a_lamp_on_land():
    missing = javascript("const M=require('./map.js');console.log(JSON.stringify(s.lists.used.filter(c=>!M.names[c]||!M.lamps[c].length"
                         "||M.lamps[c].some(i=>M.land[Math.floor(i/M.cols)][i%M.cols]!=='#'))))")
    assert missing == []
