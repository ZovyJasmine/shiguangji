# -*- coding: utf-8 -*-
"""P0 探针第五步：换一个完全不同景别的镜头出片，验证「段与段之间画风是否对得上」。约 ¥0.75。"""

# 脚本住在子目录里，但要 import backend 根的 server / jobq / db：
# 向上找到含 server.py 的那层塞进 sys.path，从任何目录运行都找得到。
import sys as _sys
from pathlib import Path as _Path
_root = _Path(__file__).resolve().parent
while not (_root / "server.py").exists() and _root != _root.parent:
    _root = _root.parent
_sys.path.insert(0, str(_root))
import server as S
import render as R

FRAME = "/media/frames/probe_closeup.png"
PROMPT = (
    "She lowers her eyes to the photo album in her hands, a tear slides down her cheek, "
    "she blinks slowly and breathes shallowly. Camera pushes in very slowly. "
    "Background stays still, soft window light from the left."
)

tid = S.i2v_submit(FRAME, PROMPT, 5, "continue")
print("task:", tid)
url = S.wait_video(tid, lambda sec: print("  waiting", sec, "s"))
print("video:", url)

src = S._local_media(url)
dur = R.probe_duration(src)
print("duration:", round(dur, 2))
for tag, ratio in (("g10", 0.10), ("g90", 0.90)):
    out = S.MEDIA_DIR / "frames" / f"probe_i2v_{tag}.jpg"
    R._run([R.ffmpeg_exe(), "-y", "-ss", f"{dur * ratio:.3f}", "-i", str(src),
            "-frames:v", "1", "-q:v", "2", str(out)])
    print(tag, "->", out.name)
