"""One picture with a frame every few seconds of each clip, to check them. python tools/sheet.py DIR name ..."""
import subprocess
import sys
from pathlib import Path

import imageio_ffmpeg

folder = Path(sys.argv[1])
for name in sys.argv[2:] or [p.stem for p in sorted(folder.glob("*.mp4"))]:
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-i", str(folder / f"{name}.mp4"), "-vf",
                    "fps=1/2.4,scale=400:-1,tile=5x3:padding=8:color=0x888888", "-frames:v", "1", str(folder / f"{name}-sheet.png")], check=True)
