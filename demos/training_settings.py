"""One missing training setting: a check that passes it, and one that doesn't."""
import tomllib

import streamlit as st

from demos.common import VENDOR, footer, intro, pair, side
from preflight.config import Config, ConfigError, Data, Training, parse

GOOD = (VENDOR / "training-preflight/configs/fixed-prompt.toml").read_text(encoding="utf-8").split("\n", 1)[1]
EXAMPLES = {
    "One setting is missing": GOOD.replace('instruction = "Close the lid."\n', ""),
    "Five mistakes at once": GOOD.replace('instruction = "Close the lid."\n', "").replace("batch_size = 64", "batch_size = 30")
    .replace("learning_rate", "learing_rate").replace("warmup_steps = 20", "warmup_steps = 500"),
    "Everything is right": GOOD,
}


def section(raw: dict, name: str) -> dict:
    """The [name] part of the file, or nothing when somebody typed `name = 1` instead."""
    return raw[name] if isinstance(raw.get(name), dict) else {}


def simple_check(raw: dict) -> list[str]:
    """What many settings checks do: refuse names they don't know. Written for this page."""
    parts = [("", raw, Config), ("data.", section(raw, "data"), Data), ("training.", section(raw, "training"), Training)]
    return [f"{prefix}{k}: unknown field" for prefix, part, model in parts for k in part if k not in model.model_fields]


def training_reads(raw: dict) -> str | None:
    """The first setting the training code would look up and not find."""
    d, t = section(raw, "data"), section(raw, "training")
    needed = [("dataset", d), ("prompt_source", d), ("units", d), *[(k, t) for k in ("steps", "batch_size", "learning_rate", "gpus")]]
    if d.get("prompt_source") == "fixed":
        needed.append(("instruction", d))
    return next((k for k, where in needed if k not in where), None)


intro("“Settings are valid.” Then the training crashed.",
      "A robot learns to close a lid on 8 rented GPUs. One line is missing from its settings. A check that only looks for unknown names "
      "says everything is fine, and the crash comes after the GPUs were reserved.")
example = st.segmented_control("Start from", list(EXAMPLES), default="One setting is missing") or "One setting is missing"
text = st.text_area("The settings file. Change anything you like.", EXAMPLES[example], height=352, key=f"toml-{example}")

try:
    raw = tomllib.loads(text)
except ValueError as e:
    st.error(f"This isn't valid TOML: {e}")
    st.stop()

unknown = simple_check(raw)
crash = training_reads(raw)
if unknown:
    left = side("A simple check says", "Not valid", "ok", unknown + ["It stops here. The other mistakes show up one crash at a time."])
elif crash:
    left = side("A simple check says", "Valid", "bad", [f"8 GPUs reserved. Then: KeyError: '{crash}'"])
else:
    left = side("A simple check says", "Valid", "plain", ["8 GPUs reserved, training starts."])
try:
    cfg = parse(raw)
    right = side("This check says", "Valid", "ok", [f"{cfg.training.gpus} GPUs reserved (pretend), training starts."])
except ConfigError as e:
    n = len(e.problems)
    right = side("This check says", f"{n} problem{'s' * (n > 1)}", "ok", [*e.problems, "Nothing was reserved."])
pair(left, right)
st.markdown("The difference: the check and the training code share **one** typed definition. Training never sees the raw file, so it can't "
            "read a setting that the check forgot.")
footer("training-preflight", "the check on the right. Your text goes through the project's own code.",
       "the GPUs, the robot and the training. I also wrote the simple check on the left. In the public issue that gave me the idea, "
       "the crash came earlier: while the settings were loaded, before any GPU was used.",
       {"The public issue": "https://github.com/airoa-org/AIRoA-0/issues/4"})
