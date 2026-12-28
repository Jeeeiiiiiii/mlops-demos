"""Open the web pages in docs/ in Chrome, use them like a visitor, and save pictures.   python tools/check_pages.py [DIR]

Fails when a page has an error, is wider than the screen, or when the live fraud page counts something else than the Python service did.
"""
import functools
import http.server
import json
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from recorder import Browser

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="pages-"))
OUT.mkdir(parents=True, exist_ok=True)
failed = []


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


def check(name: str, ok, seen="") -> None:
    print(("ok    " if ok else "FAIL  ") + name + (f": {seen}" if seen != "" else ""), flush=True)
    if not ok:
        failed.append(name)


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(ROOT / "docs")))
threading.Thread(target=server.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{server.server_port}/"


class Visitor(Browser):
    def __init__(self):
        super().__init__(1536, 730, 1)
        self.cmd("Page.addScriptToEvaluateOnNewDocument", source="window.problems=[];addEventListener('error',e=>problems.push(e.message||('missing '+(e.target.src||e.target.href))),true);"
                 "addEventListener('unhandledrejection',e=>problems.push(String(e.reason)))")

    def go(self, page: str, width: int, height: int) -> None:
        self.resize(width, height, 1)
        self.cmd("Page.navigate", url="about:blank")
        self.wait("location.href==='about:blank'")
        self.cmd("Page.navigate", url=base + page)
        self.wait("location.href!=='about:blank' && document.readyState==='complete'")
        self.js("document.fonts.ready.then(()=>0)")

    def picture(self, name: str) -> None:
        self.js("Promise.all(document.getAnimations().map(a=>a.finished.catch(()=>0))).then(()=>0)")      # new rows light up for a moment
        (OUT / f"{name}.png").write_bytes(self.shot())

    def press(self, code: str) -> None:
        """A real mouse click, which a browser treats differently from a click by a script."""
        x, y = self.js(f"(()=>{{const e={code};e.scrollIntoView({{block:'center'}});const r=e.getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]}})()")
        for kind in ("mousePressed", "mouseReleased"):
            self.cmd("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", clickCount=1)

    def tidy(self, name: str) -> None:
        check(name, self.js("problems.length===0 && document.documentElement.scrollWidth<=innerWidth"),
              self.js("JSON.stringify(problems)+' '+document.documentElement.scrollWidth+'/'+innerWidth"))


STILL = "fraud/index.html#still"                                   # stops the page's clock; step() moves it


def projects(b: Visitor) -> None:
    for label, w, h in (("wide", 1200, 1500), ("phone", 390, 2600)):
        b.go("", w, h)
        b.wait("[...document.images].every(i=>i.complete)")
        b.tidy(f"projects, {label}")
        b.picture(f"projects-{label}")
    for link in b.js("PROJECTS.filter(p=>p.live).map(p=>p.live).join()").split(","):
        check(f"live page {link}", b.js(f"fetch('{link}').then(r=>r.ok)"))
    b.resize(1200, 730, 1)
    for name in b.js("PROJECTS.map(p=>p.name).join()").split(","):
        b.js(f"location.hash='{name}'")
        b.wait("document.querySelector('dialog video')?.readyState>1", 15)
        check(f"video {name}", b.js("(()=>{const v=document.querySelector('dialog video');return box.open&&v.src.includes(location.hash.slice(1))&&v.videoWidth>0&&v.duration<=60})()"))
        b.picture(f"video-{name}")
    b.js("document.querySelector('.close').click()")
    b.wait("!box.open && location.hash===''", 5)
    check("closing a video", True)
    b.press("document.querySelectorAll('.thumb')[1]")
    b.wait("document.querySelector('dialog video')?.currentTime>.3", 10)
    check("clicking a picture plays its video", b.js("location.hash==='#'+PROJECTS[1].name"))
    b.js("document.querySelector('.close').click()")
    b.wait("!box.open", 5)
    b.press("document.querySelector('.card .live')")
    b.wait("document.title==='Fraud detection, live' && typeof run!=='undefined' && run?.checked>0", 10)
    check("Try it live opens the page, and it plays", True)


def whole_week(b: Visitor) -> None:
    for label in ("fixed", "bug"):
        b.go(STILL, 1536, 730)
        want = b.js(f"JSON.stringify((r=>[r.frauds,r.missed,r.lost,r.honestStopped])(FRAUD.result.{label}))")
        b.js(("setBug(true);" if label == "bug" else "") + "while(run.next<service.count)step(.5);")
        seen = b.js("JSON.stringify([run.frauds, run.missed, +run.lost.toFixed(2), run.honest])")
        check(f"fraud, whole week {label}", seen == want, seen)
        b.picture(f"fraud-week-{label}")


def sizes(b: Visitor) -> None:
    for label, w, h in (("wide", 1536, 730), ("big", 1920, 970), ("small", 1280, 640), ("tablet", 820, 1500), ("phone", 390, 2300)):
        b.go(STILL, w, h)
        b.js("for(let i=0;i<50;i++)step(.1);document.getElementById('bug').click();for(let i=0;i<89;i++)step(.1)")
        b.tidy(f"fraud, {label}")
        check(f"fraud, {label}, lists and totals agree", b.js("+document.querySelector('#missed h2 span').textContent===run.missed && +document.querySelector('#stopped h2 span').textContent===run.stopped+run.honest"))
        b.picture(f"fraud-{label}")


def inside(b: Visitor) -> None:
    b.go(STILL, 1536, 730)
    b.js("setBug(true);for(let i=0;i<90;i++)step(.1);document.querySelector('#missed .row').click()")
    check("looking inside a missed fraud", b.js("inside.isOpen && document.querySelector('.verdict').textContent.includes('Allowed')"), b.js("document.getElementById('inside-about').textContent"))
    b.picture("fraud-inside")
    for start, bug, fixed in (("Groceries", "Allowed", "Allowed"), ("Stolen card", "Allowed", "Blocked"), ("Card testing", "Blocked", "Blocked")):
        b.js(f"[...document.querySelectorAll('.starts button')].find(x=>x.textContent==='{start}').click()")
        seen = b.js("[...document.querySelectorAll('.verdict td')].map(x=>x.textContent).join()")
        check(f"example {start}", seen == f"{bug},{fixed}", seen)
    before = b.js("document.getElementById('inside-rows').textContent")
    b.js("document.getElementById('restart').click()")
    check("restarting changes the made-up numbers", b.js("document.getElementById('inside-rows').textContent") != before)
    for typed in ("", "-5", "1e99", "abc"):
        b.js(f"(()=>{{const i=document.getElementById('in-amount');i.value={json.dumps(typed)};i.dispatchEvent(new Event('input'))}})()")
        check(f"typing {typed!r} as the amount", b.js("!document.getElementById('inside-rows').textContent.includes('NaN') && problems.length===0"))
    b.resize(390, 844, 1)
    b.picture("fraud-inside-phone")
    b.go("fraud/index.html", 1536, 730)
    b.wait("run.checked>0", 10)
    b.js("document.getElementById('pause').click()")
    stopped = b.js("run.checked")
    time.sleep(.6)
    check("it plays by itself, and pauses", b.js("run.checked") == stopped, stopped)


def run(part) -> None:
    try:
        with Visitor() as b:
            part(b)
    except Exception as e:                                         # noqa: BLE001  (one part failing shouldn't hide the others)
        check(part.__name__, False, f"{type(e).__name__}: {e}")


with ThreadPoolExecutor(4) as pool:
    list(pool.map(run, (projects, whole_week, sizes, inside)))
print("pictures:", OUT)
sys.exit(1 if failed else 0)
