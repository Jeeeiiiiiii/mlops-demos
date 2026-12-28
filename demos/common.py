"""What every page shares: where the copied project code lives, and the "it said / in fact" comparison."""
import html
import json
import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
VENDOR = ROOT / "vendor"
GITHUB = "https://github.com/Jeeeiiiiiii"
for repo in sorted(VENDOR.iterdir()):
    if repo.is_dir() and str(repo) not in sys.path:
        sys.path.insert(0, str(repo))

STYLE = """
<style>
.block-container {max-width: 860px; padding-top: 3.2rem;}
h1 {font-size: 2.1rem !important; line-height: 1.18 !important; letter-spacing: -0.015em; text-wrap: balance;}
.pair {display: grid; grid-template-columns: 1fr 1fr; border: 1px solid #D5DAE3; border-radius: 6px; overflow: hidden; margin: .4rem 0 1rem;}
.side {padding: 1rem 1.15rem 1.1rem; min-width: 0;}
.side + .side {border-left: 1px solid #D5DAE3;}
.who {font-size: .92rem; color: #505868; margin: 0 0 .5rem;}
.big {font-size: 1.85rem; line-height: 1.12; font-weight: 650; letter-spacing: -0.015em; margin: 0 0 .5rem; overflow-wrap: anywhere;}
.ok {color: #11703A;} .bad {color: #B3261E;} .unsure {color: #8A5300;} .plain {color: #14171F;}
.side p.line {margin: .15rem 0 0; font-size: 1rem; line-height: 1.45; overflow-wrap: anywhere;}
.side table {width: 100%; border-collapse: collapse; margin-top: .6rem; font-size: .95rem;}
.side td {padding: .28rem 0; border-top: 1px solid #E6E9EF;} .side td + td {text-align: right; font-variant-numeric: tabular-nums;}
.scenes {display: grid; grid-template-columns: repeat(10, 1fr); gap: 5px; margin: .2rem 0 1rem;}
.scene {border-radius: 5px; padding: .45rem 0; text-align: center; font-size: .9rem; border: 1px solid #D5DAE3; line-height: 1.25;}
.scene.gone {border: 1px dashed #B3261E; color: #B3261E;} .scene.night {background: #14171F; color: #fff;} .scene.night.gone {background: #fff; color: #B3261E;}
.said {display: grid; grid-template-columns: 11.5rem 1fr 5.5rem; gap: 1.2rem; padding: .85rem 0; border-top: 1px solid #D5DAE3; align-items: baseline;}
.said b {font-size: 1.12rem; color: #11703A; font-weight: 650;} .said span {line-height: 1.45;} .said a {color: #1D4ED8; text-align: right;}
[data-testid="stTextArea"] textarea {font-family: "Source Code Pro", Consolas, monospace; font-size: .9rem; line-height: 1.5;}
@media (max-width: 560px) {.pair, .said {grid-template-columns: 1fr;} .said {gap: .2rem;} .said a {text-align: left;} .side + .side {border-left: 0; border-top: 1px solid #D5DAE3;}
  .big {font-size: 1.55rem;} .scenes {grid-template-columns: repeat(5, 1fr);}}
</style>
"""


def esc(x) -> str:
    return html.escape(str(x))


def side(who: str, big: str, kind: str, lines=(), rows=()) -> str:
    """One half of a comparison. Everything is escaped: some of it is typed by the visitor."""
    table = "".join(f"<tr><td>{esc(a)}</td><td>{esc(b)}</td></tr>" for a, b in rows)
    return (f'<div class="side"><p class="who">{esc(who)}</p><p class="big {kind}">{esc(big)}</p>'
            + "".join(f'<p class="line">{esc(x)}</p>' for x in lines) + (f"<table>{table}</table>" if rows else "") + "</div>")


def pair(left: str, right: str) -> None:
    st.html(f'<div class="pair">{left}{right}</div>')


def intro(title: str, text: str) -> None:
    st.html(STYLE)
    st.title(title)
    st.markdown(text)


def sources() -> dict:
    return json.loads((VENDOR / "SOURCES.json").read_text(encoding="utf-8"))


def footer(repo: str, real: str, made_up: str, links: dict[str, str]) -> None:
    """What the visitor may and may not conclude, and where the code is."""
    s = sources()[repo]
    st.divider()
    st.markdown(f"**What is real:** {real}\n\n**What is made up:** {made_up}")
    st.markdown(" · ".join([f"[Code on GitHub]({GITHUB}/{repo}/tree/{s['branch']})", *[f"[{k}]({v})" for k, v in links.items()]]))
