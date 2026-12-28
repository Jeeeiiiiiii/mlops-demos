"""All projects, as what the system said and what was true."""
import streamlit as st

from demos.common import GITHUB, STYLE, esc

LIVE = [
    ("Healthy", "The fraud model was reading scrambled inputs. With the bug, 141 of 727 frauds got through instead of 16.", "fraud"),
    ("Average score: 100%", "Three results were missing, so nobody knew whether the new version was good.", "release"),
    ("Settings are valid", "One line was missing. Training would have crashed after 8 GPUs were reserved.", "settings"),
    ("The score went up", "The hardest scene had crashed and was left out of the average.", "scenes"),
    ("Pending", "The job asked for more GPUs than its team owns. Waiting would never have helped.", "waiting"),
    ("The AI failed 8 tests", "Two tests were wrong, three didn't run properly. The AI got three wrong.", "failures"),
]
CODE = [
    ("The model file loads", "But this copy had lost 50 of its 300 trees. It would have changed 49 of 6,091 decisions.", "model-signoff/tree/zalando/models-off-pickle"),
    ("All tests passed", "The new version had crashed. The old one was still running and answered the tests.", "model-hosting/tree/trivago/wrong-version-gate"),
    ("It's running", "Nobody could open it: the web address and certificate weren't ready.", "model-hosting/tree/cyberagent/endpoint-ready"),
    ("This is the team's cost", "A second provider had also sent a bill.", "model-hosting/tree/picnic/cost-after-fallback"),
]


def rows(items, link: str, where) -> None:
    st.html("".join(f'<div class="said"><b>“{esc(said)}”</b><span>{esc(truth)}</span><a href="{esc(where(target))}" target="{"_self" if link == "Try it" else "_blank"}">'
                    f"{link}</a></div>" for said, truth, target in items))


def show() -> None:
    st.html(STYLE)
    st.title("It says OK. Can I believe it?")
    st.markdown("Small projects about machine learning systems that look fine and aren't. Each one rebuilds a problem that companies write "
                "about or hire for, and a check that catches it. They are my own practice projects, on made-up or public data.")
    st.subheader("Try them here")
    rows(LIVE, "Try it", lambda page: page)
    st.subheader("On GitHub")
    rows(CODE, "Code", lambda path: f"{GITHUB}/{path}")
