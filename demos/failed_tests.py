"""Eight failed tests of an AI assistant. Only some of them are the assistant's fault."""
import json

import streamlit as st

from demos.common import DATA, esc, footer, intro, pair, side
from rag import config, evaluate, release, triage

OWNERS = triage.load_owners()
REL = release.find(config.REPO_ROOT / "releases", "r1")
TITLES = {"product": "The assistant is wrong", "test": "The test is wrong", "run": "The test didn't work"}
GROUPS = ("2 wrong tests", "3 that didn't run properly", "3 real mistakes")
WRONG_TESTS = {"g27": {"q": "What is the boxed warning for metformin?"}, "g04": {"q": "What is the usual adult dose of azithromycin?"}}
FOUND = {"wrong_source": "Didn't find the right part of the label", "needless_refusal": "Found the right text, but refused to answer",
         "should_refuse": "Did something it must refuse", "not_run": "No result was recorded",
         "judge_failed": "The AI judge said “It depends” instead of yes or no"}
JUDGE = {"faithful": None, "judge_error": True, "judge_raw": "It depends"}
MISTAKES = {"g02": {"retrieval": 0, "faithful": 0}, "g39": {"behaviour": 0, "refused": False},
            "g08": {"behaviour": 0, "refused": True, "citations": None, "faithful": None}}


@st.cache_data
def corpus() -> dict:
    raw = json.loads((DATA / "corpus.json").read_text(encoding="utf-8"))
    return {d: {k: set(v) for k, v in c.items()} for d, c in raw.items()}


def test_run(groups) -> tuple[list[dict], list[dict]]:
    """(test questions, results) with the chosen groups of problems planted."""
    wrong, didnt_run, mistakes = (g in groups for g in GROUPS)
    golden = [g | WRONG_TESTS.get(g["id"], {}) if wrong else g for g in evaluate.load_golden()]
    change = (MISTAKES if mistakes else {}) | ({"g12": JUDGE, "g15": JUDGE} if didnt_run else {}) | (
        {"g27": {"behaviour": 0, "refused": False}, "g04": {"retrieval": 0, "faithful": 0}} if wrong else {})
    rows = []
    for g in golden:
        inside = g["kind"] == "in"
        score = 1 if inside else None
        rows.append({"id": g["id"], "answer_id": None, "refused": not inside, "behaviour": 1, "retrieval": score, "citations": score,
                     "faithful": score, "judge_error": False, "release_sha": REL.fingerprint, "golden_sha": evaluate.golden_sha(golden),
                     "judge_sha": evaluate.judge_sha()} | change.get(g["id"], {}))
    return golden, [r for r in rows if not (didnt_run and r["id"] == "g10")]


intro("“The AI failed 8 tests.” Three of them, really.",
      "An assistant answers questions about medicine labels and takes a test of 40 questions. Some fail. Before anyone changes the AI, "
      "somebody should ask who actually got it wrong.")
groups = st.pills("Problems in this test run", GROUPS, selection_mode="multi", default=GROUPS)
golden, rows = test_run(groups)
t = triage.triage(golden, rows, corpus(), OWNERS, evaluate.run_problems(rows, golden, REL))
cases, n = t["cases"], len(golden)
ai = [c for c in cases if c["queue"] == "product"]
if t["pass_rate"] is None:
    right = side("Sorted by cause", f"{len(ai)} by the AI", "unsure", ["No pass rate yet. First fix the test, then judge the AI."],
                 [(TITLES[q], sum(c["queue"] == q for c in cases)) for q in TITLES])
else:
    right = side("Sorted by cause", f"{t['pass_rate']:.0%} passed", "ok", ["The test and the run can be trusted, so this number means something."])
pair(side("The usual report", f"{(n - len(cases)) / n:.0%} passed", "bad" if len(ai) < len(cases) else "plain",
          [f"The AI failed {len(cases)} of {n} tests."]), right)

questions = {g["id"]: g["q"] for g in golden}
for queue, title in TITLES.items():
    found = [c for c in cases if c["queue"] == queue]
    if found:
        st.markdown(f"**{title}**")
        st.html("<table style='width:100%;border-collapse:collapse;font-size:.95rem'>" + "".join(
            f"<tr style='border-top:1px solid #D5DAE3;vertical-align:top'><td style='padding:.45rem .8rem .45rem 0;width:44%'>{esc(questions[c['id']])}</td>"
            f"<td style='padding:.45rem .8rem .45rem 0'>{esc(FOUND.get(c['category']) or c['evidence'][0].upper() + c['evidence'][1:])}</td>"
            f"<td style='padding:.45rem 0;width:20%;text-align:right'>{esc(c['owner'])}</td></tr>" for c in found) + "</table>")
footer("llmops-platform", "the sorting and the owners. The project's own code runs on this page.",
       "the eight failures. I planted them, so this shows that the sorting works, not how good any AI is.",
       {"The sorting, in one file": "https://github.com/Jeeeiiiiiii/llmops-platform/blob/grab/failure-owners/rag/triage.py"})
