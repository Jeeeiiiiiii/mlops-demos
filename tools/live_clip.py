"""Record a 30-second video of the live fraud page: docs/videos/fraud.mp4, and its cover.   python tools/live_clip.py [OUT_DIR] [--tall]

The page's own clock is stopped, and every picture moves it a thirtieth of a second. So the video runs smoothly on a slow computer too.
Two browsers play the same story, and each records one half of it. --tall makes an upright video for a post, which is mostly read on phones.
"""
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import imageio_ffmpeg

from recorder import FPS, Browser, Clip

ROOT = Path(__file__).resolve().parent.parent
TALL = "--tall" in sys.argv
OUT = Path(next((a for a in sys.argv[1:] if a != "--tall"), ROOT / "docs/videos"))
SIZE, VIDEO = ((864, 1080), "1080:1350") if TALL else ((1536, 864), "1920:1080")
PAGE = (ROOT / "docs/fraud/index.html").as_uri() + "#still"
HALF = 14 * FPS
TICK = f"""(() => {{ if (!inside.isOpen) step(1 / {FPS});
  for (const a of document.getAnimations()) {{ a.pause(); const t = (a.currentTime ?? 0) + {1000 / FPS}; if (t >= a.effect.getComputedTiming().endTime) a.finish(); else a.currentTime = t; }} }})()"""
# The caption and the pointer go in a popover, so they stay visible above the page's own panel. The page gets the room above the caption.
LAYER = """(() => { const s = document.createElement('style'), d = document.createElement('div'); d.id = 'layer'; d.popover = 'manual';
  __cap.style.minHeight = '44px'; __cap.style.fontFamily = '"Atkinson Hyperlegible Next"'; __cap.textContent = 'x'; d.append(__cap, __dot);
  s.textContent = `#layer {position:fixed; inset:0; width:100vw; height:100vh; margin:0; padding:0; border:0; background:none; overflow:hidden; pointer-events:none}`;
  document.body.append(s, d); d.showPopover();
  s.textContent += `SCREEN {height:calc(100vh - ${__cap.offsetHeight}px) !important; min-height:0 !important} dialog {bottom:auto !important} EXTRA` })()"""
LAYER = LAYER.replace("SCREEN", "dialog" if TALL else ".screen, dialog").replace("EXTRA", "header p, nav, #state {display:none !important} .map {height:350px !important}" if TALL else "")
if TALL:
    LAYER = LAYER.replace("'44px'", "'90px'")                      # room for two lines, so the bar doesn't change its height


class Live(Clip):
    second, seen = False, 0

    def grab(self, repeat=1):
        for _ in range(repeat):
            self.b.js(TICK)
            if (self.seen >= HALF) == self.second:
                super().grab()
            self.seen += 1

    def press(self, code):
        self.click(code, settle=False)
        self.b.js("layer.hidePopover(); layer.showPopover()")


def ready(b: Browser) -> None:
    b.cmd("Page.navigate", url="about:blank")
    b.cmd("Page.navigate", url=PAGE)
    b.wait("document.readyState === 'complete' && window.step")
    b.js("document.fonts.ready.then(() => 0)")
    b.js("Math.random = () => 0")                                 # the same made-up numbers in every recording


def story(c: Live) -> None:
    b = c.b
    b.js(LAYER)
    c.say("This service checks card payments for fraud. Its health check says healthy.", 4.2)
    b.js("__cap.textContent = 'Now I bring back a bug it once had.'")
    c.press("document.getElementById('bug')")
    c.hold(2)
    c.say("Stolen cards get through. The health check still says healthy.", 8.2)
    b.js("__cap.textContent = 'Let me open one of them.'")
    c.press("document.querySelector('#missed .row')")
    c.hold(1)
    word, bug, fixed = b.js("[document.getElementById('in-card').value, ...[...document.getElementById('in-card').closest('tr').querySelectorAll('td')].map(x => x.textContent)]")
    c.move("document.getElementById('in-card').closest('tr').querySelector('td')")
    c.say(f"In training, “{word}” was number {fixed}. The live service made up {bug}. No error, no alarm.", 5.6)
    b.js("__cap.textContent = 'Now I fix it.'")
    c.press("document.querySelector('#inside .close')")
    c.press("document.getElementById('bug')")
    c.say("Same model, right numbers. Fraud is stopped again.", 5)


def record(path: Path, second: bool) -> str:
    with Browser(*SIZE, 1.25) as b:
        ready(b)
        with Live(b, path, VIDEO) as c:
            c.second = second
            story(c)
        seen = b.js("JSON.stringify([run.frauds, run.missed, +run.lost.toFixed(2)])")
        if second:
            b.resize(*SIZE, 1)
            ready(b)
            b.js("for (let i = 0; i < 50; i++) step(.1); setBug(true); for (let i = 0; i < 89; i++) step(.1); document.getAnimations().forEach(a => a.finish())")
            (OUT / "fraud.jpg").write_bytes(b.shot("jpeg", 84))
    return seen


OUT.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(2) as pool:
    parts = [Path(tmp, "1.mp4"), Path(tmp, "2.mp4")]
    ends = list(pool.map(record, parts, (False, True)))
    assert ends[0] == ends[1], ends                               # both halves really played the same story
    Path(tmp, "list.txt").write_text("".join(f"file '{p.as_posix()}'\n" for p in parts))
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(Path(tmp, "list.txt")),
                    "-c", "copy", "-movflags", "+faststart", str(OUT / "fraud.mp4")], check=True)
print("frauds, missed, lost:", ends[0], OUT / "fraud.mp4")
