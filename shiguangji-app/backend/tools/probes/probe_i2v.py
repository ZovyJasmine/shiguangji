# -*- coding: utf-8 -*-
"""P0 探针第四步：首帧图喂给 i2v，看动起来会不会变形、动作幅度够不够。约 ¥0.75。"""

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

FRAME = "/media/frames/probe_push.png"
PROMPT = (
    "She pushes the wooden door open and steps inside. Her hand turns the knob, the door "
    "swings inward, warm amber light spills across her sweater, she walks forward two slow "
    "steps into the hallway. Camera holds steady with slight parallax."
)

tid = S.i2v_submit(FRAME, PROMPT, 5, "continue")
print("task:", tid)
url = S.wait_video(tid, lambda sec: print("  waiting", sec, "s"))
print("video:", url)

src = S._local_media(url)
dur = R.probe_duration(src)
print("duration:", round(dur, 2))

for tag, ratio in (("f10", 0.10), ("f50", 0.50), ("f90", 0.90)):
    out = S.MEDIA_DIR / "frames" / f"probe_i2v_{tag}.jpg"
    R._run([R.ffmpeg_exe(), "-y", "-ss", f"{dur * ratio:.3f}", "-i", str(src),
            "-frames:v", "1", "-q:v", "2", str(out)])
    print(tag, "->", out.name)
