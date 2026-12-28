"""Full pictures of every page, to look at. python tools/screenshots.py http://localhost:8599 DIR"""
import sys
from pathlib import Path

from recorder import Browser

base, out = sys.argv[1], Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
with Browser() as b:
    for name in ("", "fraud", "release", "settings", "scenes", "waiting", "failures"):
        for label, width in (("wide", 900), ("phone", 390)):
            b.resize(width, 900, 1)
            b.open(f"{base}/{name}")
            height = b.js("""document.querySelector('[data-testid="stMain"]').scrollHeight""")
            b.resize(width, max(900, height + 70), 1)
            b.settle()
            (out / f"{name or 'home'}-{label}.png").write_bytes(b.shot())
            wide = b.js("""(() => {const m = document.querySelector('[data-testid="stMain"]'); return m.scrollWidth > m.clientWidth + 1})()""")
            print(f"{name or 'home'} {label}: {height}px{'  TOO WIDE' if wide else ''}")
