"""Screenshots and short clips of a page, using the installed Chrome.

A clip is built from still moments: only movements (pointer, scrolling, typing) are captured frame by frame, and a
pause repeats the last frame. So it always runs smoothly at 30 frames a second, however slow the computer is.
"""
import base64
import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

from websockets.sync.client import connect

CHROME = next((p for p in (os.environ.get("CHROME", ""), r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                           "/usr/bin/google-chrome", "/usr/bin/chromium") if p and Path(p).exists()), "chrome")
FPS = 30
OVERLAY = """
(() => { if (window.__cap) return;
  const cap = document.createElement('div'), dot = document.createElement('div');
  cap.style.cssText = `position:fixed;left:0;right:0;bottom:0;z-index:9999999;background:#14171F;color:#fff;font:600 min(4vw,3.4vh)/1.3 "Segoe UI",system-ui,sans-serif;
    padding:18px 26px 22px;min-height:min(10.4vw,9vh);display:flex;align-items:center;box-sizing:content-box`;
  dot.innerHTML = `<svg width="30" height="38" viewBox="0 0 24 30"><path d="M2 1v22l6-5 4 10 4-2-4-9h8z" fill="#14171F" stroke="#fff" stroke-width="1.8" stroke-linejoin="round"/></svg>`;
  dot.style.cssText = 'position:fixed;left:0;top:0;z-index:99999999;pointer-events:none;will-change:transform;transform:translate(82vw,72vh)';
  document.body.append(cap, dot); window.__cap = cap; window.__dot = dot; })()
"""


class Browser:
    def __init__(self, width=600, height=750, scale=1.8):
        self.size, self.dir = (width, height), tempfile.mkdtemp(prefix="recorder-")
        self.process = subprocess.Popen(
            [CHROME, "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={self.dir}", "--hide-scrollbars",
             "--no-first-run", "--disable-extensions", "--mute-audio", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        port_file = Path(self.dir, "DevToolsActivePort")
        for _ in range(100):
            if port_file.exists() and port_file.read_text().strip():
                break
            time.sleep(0.1)
        port = port_file.read_text().split()[0]
        tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json"))
        self.ws = connect(next(t for t in tabs if t["type"] == "page")["webSocketDebuggerUrl"], max_size=None)
        self.n, self.pointer = 0, (0.82 * width, 0.72 * height)
        self.cmd("Page.enable")
        self.resize(width, height, scale)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        try:
            self.cmd("Browser.close")
        except Exception:
            self.process.kill()
        try:
            self.process.wait(20)
        except subprocess.TimeoutExpired:       # a busy computer; the recording itself is already saved
            self.process.kill()
            self.process.wait()
        shutil.rmtree(self.dir, ignore_errors=True)

    def cmd(self, method, **params):
        self.n += 1
        self.ws.send(json.dumps({"id": self.n, "method": method, "params": params}))
        while True:
            m = json.loads(self.ws.recv(timeout=60))
            if m.get("id") == self.n:
                if "error" in m:
                    raise RuntimeError(f"{method}: {m['error']['message']}")
                return m["result"]

    def js(self, code):
        r = self.cmd("Runtime.evaluate", expression=code, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in r:
            raise RuntimeError(r["exceptionDetails"].get("exception", {}).get("description", code)[:400])
        return r["result"].get("value")

    def resize(self, width, height, scale):
        self.cmd("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=scale, mobile=False)

    def wait(self, code, seconds=60):
        """Until the JavaScript expression is true."""
        end = time.time() + seconds
        while time.time() < end:
            if self.js(f"!!({code})"):
                return
            time.sleep(0.1)
        raise TimeoutError(code)

    def settle(self):
        """Until Streamlit has stopped working and the page has stopped changing."""
        busy = """document.querySelector('[data-testid="stStatusWidget"], [data-testid="stSkeleton"], [data-stale="true"]')"""
        for _ in range(3):                      # Streamlit pauses between steps; three quiet moments in a row mean it's done
            self.wait(f"!{busy}", 60)
            time.sleep(0.15)

    def open(self, url, ready="document.querySelector('h1')"):
        self.cmd("Page.navigate", url=url)
        self.wait(ready)
        self.settle()

    def shot(self, kind="png", quality=None, full=False) -> bytes:
        extra = {"quality": quality} if quality else {}
        if full:
            extra["captureBeyondViewport"] = True
        return base64.b64decode(self.cmd("Page.captureScreenshot", format=kind, **extra)["data"])


class Clip:
    """Records one browser into an MP4. Times are in seconds."""

    def __init__(self, browser: Browser, path: Path, size="1080:1350"):
        import imageio_ffmpeg

        self.b, self.path, self.frames = browser, path, 0
        self.out = subprocess.Popen(
            [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "image2pipe", "-c:v", "mjpeg", "-r", str(FPS), "-i", "-",
             "-vf", f"scale={size}:flags=lanczos:in_range=pc:out_range=tv:in_color_matrix=bt601:out_color_matrix=bt709", "-c:v", "libx264", "-crf", "20", "-preset", "medium", "-pix_fmt", "yuv420p",
             "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
             "-movflags", "+faststart", str(path)], stdin=subprocess.PIPE)

    def __enter__(self):
        self.b.js(OVERLAY)
        return self

    def __exit__(self, *_):
        self.out.stdin.close()
        self.out.wait()

    def grab(self, repeat=1):
        image = self.b.shot("jpeg", 92)
        for _ in range(repeat):
            self.out.stdin.write(image)
        self.frames += repeat

    def hold(self, seconds):
        self.grab(max(1, round(seconds * FPS)))

    def say(self, text, seconds):
        self.b.js(OVERLAY)
        self.b.js(f"window.__cap.textContent = {json.dumps(text)}")
        self.hold(seconds)

    def picture(self):
        """Keep this moment as the still picture of the clip, without the pointer."""
        shown = self.b.js("(() => {const s = window.__dot.style, d = s.display; s.display = 'none'; return d})()")
        self.path.with_suffix(".jpg").write_bytes(self.b.shot("jpeg", 90))
        self.b.js(f"window.__dot.style.display = {json.dumps(shown)}")

    def move(self, code, seconds=0.6):
        """Move the pointer to the middle of the element that the JavaScript expression returns."""
        x, y = self.b.js(f"(() => {{const r = ({code}).getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]}})()")
        (x0, y0), n = self.b.pointer, max(2, round(seconds * FPS))
        for i in range(1, n + 1):
            t = 1 - (1 - i / n) ** 3
            self.b.js(f"window.__dot.style.transform = 'translate({x0 + (x - x0) * t}px,{y0 + (y - y0) * t}px)'")
            self.grab()
        self.b.pointer = (x, y)

    def click(self, code, settle=True):
        self.move(code)
        x, y = self.b.pointer
        for kind in ("mousePressed", "mouseReleased"):
            self.b.cmd("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", clickCount=1)
        if settle:
            time.sleep(0.3)
            self.b.settle()

    def scroll(self, code, seconds=0.9, margin=20):
        """Scroll until the element is near the top of the window."""
        box = """(document.querySelector('[data-testid="stMain"]') || document.scrollingElement)"""
        start, end = self.b.js(f"(() => {{const m = {box}; return [m.scrollTop, Math.min(m.scrollTop + ({code}).getBoundingClientRect().top - {margin}, m.scrollHeight - m.clientHeight)]}})()")
        n = round(seconds * FPS)
        for i in range(1, n + 1):
            t = i / n
            t = t * t * (3 - 2 * t)
            self.b.js(f"{box}.scrollTop = {start + (end - start) * t}")
            self.grab()

    @property
    def seconds(self):
        return self.frames / FPS
