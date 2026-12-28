"""Ten recorded scenes, some of which fail to run: a plain average next to the project's report."""
import tempfile
from pathlib import Path

import streamlit as st

from demos.common import footer, intro, pair, side
from replay import run
from scenarios.missing_scene import make_inputs

SCENES = [f"scene-{i:02}" for i in range(10)]
NIGHT = "scene-09"


def name(scene: str) -> str:
    n = int(scene[-2:]) + 1
    return f"{n} night" if scene == NIGHT else f"{n} day"


def evaluate(model: str, gone: list[str], again: bool):
    """Run the project's evaluation in a temporary folder. (plain average, report, scenes scored the second time)"""
    with tempfile.TemporaryDirectory() as tmp:
        inputs, results = Path(tmp, "inputs"), Path(tmp, "results")
        make_inputs(inputs)
        manifest = run.make_manifest(inputs)
        saved = {s: (inputs / f"{s}.json").read_bytes() for s in gone}
        for s in gone:
            (inputs / f"{s}.json").unlink()
        run.evaluate(manifest, inputs, results, model)
        average = run.recall(run.state(manifest, results, model)[0].values())
        second = []
        if again:
            for s, data in saved.items():
                (inputs / f"{s}.json").write_bytes(data)
            second, _ = run.evaluate(manifest, inputs, results, model)
        return average, run.report(manifest, results, model), second


intro("The score went up. The hardest scene was missing.",
      "A driving model is tested on ten recorded scenes. If the night scene crashes and the average only counts what finished, the model "
      "looks better than it is.")
gone = st.multiselect("Scenes that crashed", SCENES, default=[NIGHT], format_func=name, max_selections=9)
again = st.toggle("Run the crashed scenes again", disabled=not gone) and bool(gone)
average, report, second = evaluate("a", gone, again)

cells = "".join(f'<div class="scene{" night" * (s == NIGHT)}{" gone" * (s in gone and not again)}">{int(s[-2:]) + 1}<br>'
                f'{"crashed" if s in gone and not again else "night" if s == NIGHT else "day"}</div>' for s in SCENES)
st.html(f'<div class="scenes">{cells}</div>')

full = evaluate("a", [], False)[1]["recall"]
wrong = bool(gone) and abs(average - full) > 0.005
left = side("A plain average says", "nothing" if average is None else f"{average:.0%} found", "bad" if wrong else "plain",
            [f"It counted {10 - len(gone)} of 10 scenes and doesn't mention it." if gone else "It counted all 10 scenes."])
if report["verdict"] == "VALID":
    right = side("This report says", f"{report['recall']:.0%} found", "ok",
                 [f"Valid: {report['counted']} of {report['expected']} scenes, each counted once.",
                  *([f"The second run only did {', '.join(name(s) for s in second)}."] if second else [])])
else:
    right = side("This report says", "Invalid, no score", "unsure",
                 [f"{report['counted']} of {report['expected']} scenes.", *[f"Scene {name(s)}: {why}" for s, why in report["problems"].items()]])
pair(left, right)
st.markdown("Before the test, a list says which scenes must be in it. A result only counts when it belongs to exactly that scene, that "
            "recording and that model. One gap, and there is **no score at all**, because people would quote it.")
footer("replay-evaluation", "the scoring and the report. They run in a temporary folder each time you change something.",
       "the scenes and the model. I built them so that the night scene is the hardest.",
       {"The project's own test": "https://github.com/Jeeeiiiiiii/replay-evaluation/blob/main/docs/results/missing-scene.md"})
