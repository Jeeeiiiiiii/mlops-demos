"""The same payment, read with the original encoding bug and without it."""
import json

import numpy as np
import streamlit as st

from demos.common import DATA, footer, intro, pair, side

SHOW = {"card_type": "Card", "merchant_category": "Shop type", "device_type": "Device", "billing_country": "Billing country"}
WORDS = {"ALLOW": ("Allowed", "bad", "ok"), "REVIEW": ("Sent to a person", "ok", "unsure"), "BLOCK": ("Blocked", "ok", "bad")}


@st.cache_resource
def load():
    """The scoring service's own code, with the model, encoders and threshold that training saved."""
    import xgboost as xgb

    from serving import predict

    model = xgb.XGBClassifier(n_jobs=1)
    model.load_model(DATA / "fraud/model.json")
    predict._cached_model = model
    predict._use_metadata(json.loads((DATA / "fraud/meta.json").read_text(encoding="utf-8")))
    return (predict, json.loads((DATA / "fraud/payments.json").read_text(encoding="utf-8")),
            json.loads((DATA / "fraud/restarts.json").read_text(encoding="utf-8")))


def score(payments: list[dict], made_up_codes: dict | None):
    """(what the model read, its scores). With `made_up_codes`, categories become hash(value) % 10000 as in the first version."""
    predict, _, _ = load()
    X = np.vstack([predict._extract_features(p) for p in payments])
    if made_up_codes:
        for i, name in enumerate(predict.FEATURE_KEYS):
            if name in predict.CATEGORICAL_KEYS:
                X[:, i] = [made_up_codes[str(p.get(name, "unknown"))] for p in payments]
    return X, predict._predict(X)


@st.cache_data
def scores(restart: int | None) -> np.ndarray:
    _, payments, restarts = load()
    return score(payments, None if restart is None else restarts[restart])[1]


def action(p: float) -> str:
    predict, _, _ = load()
    return "BLOCK" if p >= predict.BLOCK_THRESHOLD else "REVIEW" if p >= predict.REVIEW_THRESHOLD else "ALLOW"


predict, payments, restarts = load()
intro("The service said healthy. The fraud got through.",
      "Training turned the card type “visa” into the number 3. The live service didn't have that list, so it made up its own number. "
      "Nothing crashed, and every payment still got an answer.")

if "restart" not in st.session_state:
    st.session_state.restart = 0
restart = st.session_state.restart
fraud = np.array([p["is_fraud"] == 1 for p in payments])
bug, fixed = scores(restart), scores(None)
missed = [i for i in np.argsort(-fixed) if fraud[i] and action(bug[i]) == "ALLOW" and action(fixed[i]) == "BLOCK"]
missed.sort(key=lambda i: payments[i]["card_type"] != "visa")
honest = [i for i in range(len(payments)) if not fraud[i] and action(fixed[i]) == "ALLOW"]
caught = [i for i in range(len(payments)) if fraud[i] and action(bug[i]) != "ALLOW"]
options = missed[:4] + honest[:2] + caught[:2]


def label(i: int) -> str:
    p = payments[i]
    return f"{'Fraud' if fraud[i] else 'Honest'}: ${p['amount']:,.2f}, {p['merchant_category'].replace('_', ' ')}, {p['card_type']}, billed in {p['billing_country']}"


left, right = st.columns([3, 1], vertical_alignment="bottom")
chosen = left.selectbox("Pick a payment", options, format_func=label)
if right.button("Restart the service", width="stretch", help="Python gives text another hash at every start"):
    st.session_state.restart = (restart + 1) % len(restarts)
    st.rerun()

p = payments[chosen]


def half(who: str, codes: dict | None) -> str:
    X, s = score([p], codes)
    word, if_fraud, if_honest = WORDS[action(s[0])]
    kind = if_fraud if fraud[chosen] else if_honest
    read = [(f"{name}: {p[k].replace('_', ' ')}", f"{X[0, predict.FEATURE_KEYS.index(k)]:.0f}") for k, name in SHOW.items()]
    return side(who, word, kind, [f"Fraud score {s[0]:.2f}. Service status: healthy.", "What the model was given:"], read)


pair(half("With the bug", restarts[restart]), half("Fixed", None))
truth = "This payment **was fraud**." if fraud[chosen] else "This payment was **honest**."
st.markdown(f"{truth} Press *Restart the service* and look at the left column: the made-up numbers change, and nobody is told.")

st.subheader("All the fraud in this sample")
m_bug, m_fixed = (int(((s < predict.REVIEW_THRESHOLD) & fraud).sum()) for s in (bug, fixed))
pair(side("With the bug", f"{m_bug} of {fraud.sum()} missed", "bad", ["Status: healthy"]),
     side("Fixed", f"{m_fixed} of {fraud.sum()} missed", "ok", ["Status: healthy"]))
st.markdown("Over three datasets the bug let 141 of 727 frauds through, instead of 16. The share of allowed payments moved from 97.5% to "
            "98.2%, so a chart of it would barely show anything.")

footer("fraud-detection-mlops", "the scoring code, the trained XGBoost model, and the bug, exactly as it was in the first version.",
       "the payments. They are easier than real fraud, so these numbers show what the bug does, not how good the model is.",
       {"How it was measured": "https://github.com/Jeeeiiiiiii/fraud-detection-mlops/blob/demo/healthy-but-wrong/docs/results/healthy-but-wrong.md"})
