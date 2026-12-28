"""The ~30 second clips for the posts. They autoplay without sound, so every step has a caption.

    python tools/clips.py http://localhost:8599 OUT [name ...]

Clips of a page click through the running site. The two terminal clips show lines from a real run, saved in tools/outputs/
(shortened to fit); this script stops if a line it wants to show isn't in there.
"""
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from recorder import Browser, Clip

HERE = Path(__file__).resolve().parent
BASE = sys.argv[1]


def el(selector: str, text: str) -> str:
    return f"[...document.querySelectorAll({json.dumps(selector)})].find(e => e.textContent.trim().startsWith({json.dumps(text)}))"


def button(text):
    return el("button", text)


def mark(c: Clip, *codes, color="#FFF0B3"):
    """Highlight these elements, and nothing else."""
    c.b.js("document.querySelectorAll('[data-mark]').forEach(e => {e.style.background = ''; delete e.dataset.mark})")
    for code in codes:
        c.b.js(f"(() => {{const e = {code}; e.style.background = '{color}'; e.dataset.mark = 1}})()")


# LinkedIn is mostly read on phones: leave out the menu and the intro that the captions repeat, so everything else can be bigger.
CLOSER = """(() => {const s = document.createElement('style'); s.textContent = `[data-testid="stHeader"] {display: none !important;}
  .block-container {padding: 1.3rem 1.2rem 9rem !important;} [data-testid="stElementContainer"]:has(h1) + [data-testid="stElementContainer"] {display: none !important;}`;
  document.head.append(s)})()"""
LEFT, RIGHT = (f"document.querySelectorAll('.side .big')[{i}]" for i in (0, 1))
ROW = "document.querySelectorAll('.side')[{}].querySelector('tr')"


def fraud(c):
    c.say("This service checks card payments. Its status: healthy.", 3.2)
    mark(c, ROW.format(0))
    c.say("But the live service gives the model 6574 for “visa”. This fraud is allowed.", 4.6)
    mark(c, ROW.format(1))
    c.say("In training, “visa” was 3. With the right number, the same model blocks it.", 4.8)
    c.picture()
    c.b.js("window.__cap.textContent = 'Restart the service, and “visa” becomes another number.'")
    for _ in range(2):
        c.click(button("Restart"))
        mark(c, ROW.format(0))
        c.hold(1.8)
    c.say("No error. No alarm.", 2)
    mark(c)
    c.scroll(el("h3", "All the fraud"))
    c.say("48 of 271 frauds missed, instead of 3. Status: still healthy.", 4.6)
    c.say("A health check proves that a service answers. Not that it's right.", 4)


def release(c):
    c.say("A new version of an AI assistant took a test of 40 questions. Average: 100%.", 4.4)
    mark(c, LEFT)
    c.say("Three results are missing. The average doesn't mention it.", 4)
    mark(c, RIGHT)
    c.say("The release check gives no score. Even with a signature, it stays off.", 4.8)
    c.picture()
    c.click(button("The AI judge"))
    c.say("The AI judge broke down? Still 100%. But nobody can tell if it's good.", 4.4)
    c.click(button("Slightly worse"))
    c.say("A small drop is different: a person may accept that.", 4)
    c.click(button("All went well"))
    c.say("Complete, and not worse than before. Now it goes live.", 4)


def settings(c):
    c.say("A robot learns to close a lid, on 8 rented GPUs. One line is missing here.", 4.4)
    c.scroll(el("p", "The settings file"))
    mark(c, LEFT)
    c.say("A simple check says: valid. Then training crashes, after the GPUs were reserved.", 5)
    mark(c, RIGHT)
    c.say("This check names the missing setting. Nothing was reserved.", 4.6)
    c.picture()
    c.scroll("document.querySelector('h1')", 0.7)
    c.click(button("Five mistakes"))
    c.scroll("document.querySelector('.pair')", 0.9, margin=150)
    c.say("Five mistakes? It lists all five at once, not one crash at a time.", 5.6)
    c.scroll("document.querySelector('h1')", 0.7)
    c.click(button("Everything is right"))
    c.scroll(el("p", "The settings file"), 0.8)
    c.say("Only complete settings may use the GPUs.", 3.6)


def scenes(c):
    c.say("A driving model is tested on ten recorded scenes. It finds 80% of the objects.", 4.4)
    mark(c, "document.querySelector('.scene.gone')")
    c.say("But the only night scene crashed. The average left it out.", 4.6)
    mark(c, RIGHT)
    c.say("This report counts the scenes first. 9 of 10 means no score at all.", 4.8)
    c.picture()
    mark(c)
    c.click("document.querySelector('[data-testid=\"stCheckbox\"] label > div, [data-testid=\"stCheckbox\"] label')")
    mark(c, RIGHT)
    c.say("Run only that scene again, and the real score is 63%. Not 80%.", 5.4)
    c.say("When the hardest test goes missing, every model looks better.", 4.6)


def waiting(c):
    c.say("A GPU job doesn't start. All you see is: Pending. Should you wait?", 4.4)
    mark(c, RIGHT)
    c.say("Not this one. It asks for 4 GPUs, and the team owns 2.", 4.8)
    c.picture()
    for option, caption, seconds in (("The team's GPUs are all", "All GPUs in use? Then waiting does help. Same word: Pending.", 4.8),
                                     ("There is quota", "Quota left, but no free machine? That's for the platform team.", 5),
                                     ("The GPU machines are out", "Machines out for repair? You could wait forever.", 4.6)):
        mark(c)
        c.click("document.querySelector('[data-testid=\"stSelectbox\"] [role=\"combobox\"], [data-testid=\"stSelectbox\"] input')", settle=False)
        c.b.wait(el("[role=option]", option))
        c.click(el("[role=option]", option))
        mark(c, RIGHT)
        c.say(caption, seconds)


def failures(c):
    c.say("“80% passed. The AI failed 8 tests.” So we fix the AI?", 4.4)
    mark(c, RIGHT)
    c.say("Sorted by cause, only three of the eight are the AI's mistakes.", 4.6)
    c.picture()
    mark(c)
    c.scroll(el("p", "The assistant is wrong"))
    c.say("Two tests expected the wrong answer. Three never ran properly.", 4.6)
    c.say("Each failure goes to one owner. And until the test is fixed, there's no pass rate.", 5)
    c.scroll("document.querySelector('h1')", 0.8)
    c.click(button("2 wrong tests"))
    c.click(button("3 that didn't"))
    mark(c, RIGHT)
    c.say("Now the number means something.", 4.2)


def terminal(c, title, source, steps):
    """steps: (caption, command, [(text to show, kind, pattern that must be in the saved output)], seconds)"""
    saved = (HERE / "outputs" / source).read_text(encoding="utf-8")
    c.b.js(f"title({json.dumps(title)})")
    for caption, command, lines, seconds in steps:
        c.b.js(f"window.__cap.textContent = {json.dumps(caption)}")
        for i in range(2, len(command) + 2, 2):
            c.b.js(f"type({json.dumps(command[:i])})")
            c.grab()
        c.b.js("enter()")
        c.hold(0.35)
        for text, kind, pattern in lines:
            if not re.search(pattern, saved):
                raise SystemExit(f"{source} has no line like: {pattern}")
            c.b.js(f"line({json.dumps(text)}, {json.dumps(kind)})")
            c.hold(0.3)
        c.hold(seconds)


def pickle(c):
    terminal(c, "The model loads. Are its answers still the same?", "model-signoff-runtime-upgrade.txt", [
        ("A model was saved with Python 3.10. Now Python is upgraded.", "open model.pkl   # Python 3.12",
         [("TypeError: code() argument 13 must be str, not int", "bad", r"xgboost: the new environment can't open the pickle: `TypeError: code\(\) argument 13 must be str, not int`")], 3.6),
        ("Open it once more in the old Python, and save it in a format that isn't tied to Python.", "rescue model.pkl   # Python 3.10",
         [("saved as model.ubj + answers for 6,091 customers", "", r"rescued in the old environment: model\.ubj")], 3.6),
        ("Then ask the same questions in the new Python.", "verify   # Python 3.12, XGBoost 3.4",
         [("6,091 customers, 0 decisions changed", "good", r"xgboost: same answers after the upgrade: 6091 rows, largest change 0, 0 decisions changed; python 3\.10\.21 -> 3\.12\.10, xgboost 2\.0\.3 -> 3\.4")], 3.6),
        ("Why check, if it loads? This copy lost 50 of its 300 trees. It loads without any error.", "verify   # a damaged copy",
         [("REFUSED: 49 of 6,091 decisions differ", "bad", r"predictions changed: largest change 0\.0595 .*49 of 6091 decisions differ")], 5),
    ])
    c.say("“It loads” is not the same as “it works”.", 3)
    c.picture()


def wrong_version(c):
    terminal(c, "All tests passed. The new version had crashed.", "model-hosting-wrong-version.txt", [
        ("A new model version is released. It crashes at startup.", "start credit-model v3",
         [("RuntimeError: ... refusing to serve it", "bad", r"The candidate crashes at startup: RuntimeError: credit-default v3: gate result 'review' and not acknowledged: .*refusing to serve it")], 3.8),
        ("The old version is still running, and it answers the test.", "test the shared address",
         [("200 OK, right answers", "good", r"200 and the right answers, from v2")], 3.8),
        ("So the test passes, without ever touching the new version.", "which version answered?",
         [("v2", "bad", r"200 and the right answers, from v2 at commit-1")], 3.4),
        ("Now every answer says which version gave it, and the release check compares.", "assert_release --version 3",
         [("WRONG RELEASE: expected version 3, but 2 answered", "bad", r"WRONG RELEASE: .*expected version 3, but 2 answered")], 5),
    ])
    c.say("A green test is only worth something if it tested the right version.", 3.4)
    c.picture()


CLIPS = {"fraud": ("fraud", fraud), "release": ("release", release), "settings": ("settings", settings), "scenes": ("scenes", scenes),
         "waiting": ("waiting", waiting), "failures": ("failures", failures), "pickle": (None, pickle), "wrong-version": (None, wrong_version)}


def make(name: str, out: Path) -> str:
    page, script = CLIPS[name]
    with (Browser() if page else Browser(720, 900, 1.5)) as b:
        if page:
            b.open(f"{BASE}/{page}")
            b.js(CLOSER)
        else:
            b.open((HERE / "terminal.html").as_uri())
        with Clip(b, out / f"{name}.mp4") as c:
            if not page:
                b.js("window.__cap.style.background = '#fff'; window.__cap.style.color = '#14171F'; window.__dot.style.display = 'none'")
            script(c)
    return f"{name}: {c.seconds:.0f} s, {(out / f'{name}.mp4').stat().st_size / 1e6:.1f} MB"


if __name__ == "__main__":
    out = Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(2) as pool:             # each clip has its own browser; more would only slow the laptop down
        for line in pool.map(lambda n: make(n, out), sys.argv[3:] or CLIPS):
            print(line, flush=True)
