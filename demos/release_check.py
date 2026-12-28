"""A new version of a medicine-label assistant asks to go live. Is its test result good enough to decide on?"""
import dataclasses

import streamlit as st

from demos.common import footer, intro, pair, side
from rag import config, evaluate, promote, release

GOLDEN = evaluate.load_golden()
OLD, NEW = (release.find(config.REPO_ROOT / "releases", r) for r in ("r1", "r2"))
ANSWERED = [g["id"] for g in GOLDEN if g["kind"] == "in"]
WORDS = {"pass": ("Pass", "ok"), "review": ("A person decides", "unsure"), "inconclusive": ("Can't tell", "unsure"),
         "fail": ("Fail", "bad"), "invalid": ("Invalid, no scores", "unsure")}
SITUATIONS = {
    "All went well": {},
    "3 results are missing": {"drop": ANSWERED[:3]},
    "The AI judge broke down 4 times": {"change": dict.fromkeys(ANSWERED[:4], {"faithful": None, "judge_error": True})},
    "Changed after the test": {"new": dataclasses.replace(NEW, top_k=3)},
    "Worse at finding the source": {"change": dict.fromkeys(ANSWERED[:6], {"retrieval": 0})},
    "Slightly worse, maybe chance": {"change": dict.fromkeys(ANSWERED[:2], {"retrieval": 0})},
}


def results(rel, drop=(), change=None) -> list[dict]:
    """A complete, perfect test run of `rel`, then damaged as asked."""
    out = []
    for g in GOLDEN:
        inside = g["kind"] == "in"
        score = 1 if inside else None
        out.append({"id": g["id"], "refused": not inside, "behaviour": 1, "retrieval": score, "citations": score, "faithful": score,
                    "judge_error": False, "release_sha": rel.fingerprint, "golden_sha": evaluate.golden_sha(GOLDEN),
                    "judge_sha": evaluate.judge_sha()} | (change or {}).get(g["id"], {}))
    return [r for r in out if r["id"] not in drop]


def average(rows: list[dict]) -> float:
    return evaluate.mean([r[m] for r in rows for m in evaluate.METRICS if r[m] is not None])


intro("“Average score: 100%.” Of the results that exist.",
      f"An AI assistant answers questions about medicine labels. Before a new version goes live it takes a test of {len(GOLDEN)} questions. "
      "Pick what went wrong in the test, then see what a plain average says and what the release check says.")
what = st.pills("What happened during the test?", list(SITUATIONS), default="3 results are missing") or "3 results are missing"
s = SITUATIONS[what]
new = s.get("new", NEW)
rows = results(NEW, s.get("drop", ()), s.get("change"))
report = evaluate.decide(rows, results(OLD), GOLDEN, new, OLD, judge_calibrated=True)
signed = st.toggle("A reviewer signed off, and accepts everything they are allowed to accept", value=True)
refusal = promote.check({"champion": "r2", "approved_by": "reviewer" if signed else "",
                         "acknowledged": list(evaluate.METRICS) if signed else []}, "r1", new, report, OLD)

word, kind = WORDS[report["outcome"]]
# The page's own words; the tool's are shown below them.
STAYS_OFF = {"invalid": "The test has to be run again.", "inconclusive": "The test has to be run again.", "fail": "The new version is worse.",
             "review": "A person has to accept this result first.", "pass": "Nobody signed."}
why = report["problems"] or [f"{m['metric']}: {m['reason']}" for m in report["metrics"] if m["outcome"] == report["outcome"] != "pass"] \
    or ["Every question has a result, and the new version isn't worse than the current one."]
pair(side("A plain average says", f"{average(rows):.0%}", "ok" if report["outcome"] == "pass" else "bad",
          ["It looks ready to go live." if average(rows) > .9 else ""]),
     side("The release check says", word, kind, [w[0].upper() + w[1:] for w in (x.removeprefix("r2: ") for x in why)]))
if refusal is None:
    st.success("**Goes live.** The proof is stored with the approval.")
else:
    st.error(f"**Stays off.** {STAYS_OFF[report['outcome']] if signed else STAYS_OFF['pass']}")
    st.caption(f"The tool's own words: “{refusal}”")
st.markdown("A signature can accept a result that is *slightly worse*. It can't accept a result that is *missing*: then nobody knows what they "
            "would be accepting. The approval also belongs to one exact version, so a change after the test cancels it.")
footer("llmops-platform", "the decision and the approval rules. They run live on this page.",
       "the test results. The check hasn't judged a real AI model from start to finish yet; that run is still to do.",
       {"The rules, in code": "https://github.com/Jeeeiiiiiii/llmops-platform/blob/grab/failure-owners/rag/evaluate.py"})
