"""第 4、5 个名额：4 个"柔和/当代/有质感"方向的候选，一次跑完整链路。

背景：已确认 3 个 = 日系动画 / 3D 卡通 / 绘本手绘。
被否：美漫硬朗（太硬）、国风淡彩（太寡淡）。
所以补的方向是"柔和 + 好看 + 与已有 3 个区分明显"。

候选：
  油画厚涂   —— 情绪浓、成人向、"回忆像油画"
  定格黏土   —— 手作感、温暖、辨识度极高
  胶片电影感 —— 日记=回忆，胶片颗粒天然贴合，也覆盖"想更像真实"的需求
  纸艺拼贴   —— 手作日记本质感，与"绘本手绘"区分在"剪贴"而非"手绘"

每个候选走：定妆图 → 首帧（带 REF_GUARD）→ i2v 5 秒
4 段并发，成本 4 × (¥0.2×2 + ¥0.75) ≈ ¥4.6
"""

# 脚本住在子目录里，但要 import backend 根的 server / jobq / db：
# 向上找到含 server.py 的那层塞进 sys.path，从任何目录运行都找得到。
import sys as _sys
from pathlib import Path as _Path
_root = _Path(__file__).resolve().parent
while not (_root / "server.py").exists() and _root != _root.parent:
    _root = _root.parent
_sys.path.insert(0, str(_root))
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import server as S
import render as R

OUT = S.MEDIA_DIR / "frames"
WHO = ("a young woman in her late twenties, shoulder-length black hair, "
       "cream knit sweater, dark blue jeans, canvas tote bag")
SHOT = ("She pushes open the wooden door of an old house and steps into the courtyard, "
        "mid shot from a three-quarter angle, late afternoon light, moss on the stone step. "
        "Vertical 9:16 framing, one single moment, no text, no panels, no border.")

HARD = ("The character fills most of the frame, face clearly visible and sharply detailed. "
        "Plain solid pale background with no pattern, no stars, no seal, no decorative frame. "
        "Single figure only, one character, no panels, no text, no border.")

TESTS = [
    ("油画厚涂", "oil painting on canvas, thick expressive impasto brushwork, "
                 "warm luminous palette, soft edges, painterly light"),
    ("定格黏土", "stop-motion clay animation still, handmade plasticine texture, "
                 "soft studio lighting, tactile fingerprints, warm cozy tone"),
    ("胶片电影感", "cinematic 35mm film still, soft warm film grain, shallow depth of field, "
                   "gentle bokeh, natural window light, muted cinematic color grade"),
    ("纸艺拼贴", "paper cut-out collage illustration, layered textured paper shapes, "
                 "torn paper edges, soft handmade shadow, warm muted palette"),
]


def run(name, hint):
    t0 = time.time()
    sheet = S.t2i_submit(
        f"{hint} Character reference of {WHO}. Standing straight facing the camera, full body. {HARD}")
    sheet_p = OUT / f"style5_sheet_{name}.png"
    sheet_p.write_bytes((OUT / Path(sheet).name).read_bytes())
    t1 = time.time()
    frame = S.t2i_submit(f"{S.REF_GUARD}{hint} {WHO}, {SHOT}", ref=sheet)
    t2 = time.time()
    tid = S.i2v_submit(frame, f"{hint} {SHOT}", 5, "continue")
    clip = S.wait_video(tid)
    print(f"[{name}] 定妆 {round(t1-t0,1)}s · 首帧 {round(t2-t1,1)}s · 视频 {round(time.time()-t2,1)}s · {clip}",
          flush=True)
    return name, sheet_p, frame, clip


def main():
    with ThreadPoolExecutor(max_workers=4) as ex:
        res = list(ex.map(lambda t: run(*t), TESTS))

    rows = []
    for name, sheet_p, frame, clip in res:
        dur = R.probe_duration(str(S._local_media(clip)))
        picks = [sheet_p, S._local_media(frame)]
        for at in (0.05, max(0.1, dur - 0.15)):
            p = OUT / f"style5_{name}_{int(at*10)}.jpg"
            R._run([R.ffmpeg_exe(), "-y", "-ss", f"{at:.3f}", "-i", str(S._local_media(clip)),
                    "-frames:v", "1", "-q:v", "2", str(p)])
            picks.append(p)
        rows.append((name, picks))

    args = [R.ffmpeg_exe(), "-y"]
    flat = [p for _, ps in rows for p in ps]
    for p in flat:
        args += ["-i", str(p)]
    parts = [f"[{i}:v]scale=270:480,setsar=1[v{i}]" for i in range(len(flat))]
    for r in range(len(rows)):
        parts.append("".join(f"[v{r*4+c}]" for c in range(4)) + f"hstack=4[r{r}]")
    parts.append("".join(f"[r{i}]" for i in range(len(rows))) + f"vstack={len(rows)}[o]")
    out = OUT / "style5_sheet.jpg"
    args += ["-filter_complex", ";".join(parts), "-map", "[o]", "-q:v", "3", str(out)]
    R._run(args)
    print("\n对比图:", out, "\n每行: 定妆图 / 首帧 / 视频开头 / 视频结尾")
    print("行顺序:", " / ".join(n for n, _ in rows))


if __name__ == "__main__":
    main()
