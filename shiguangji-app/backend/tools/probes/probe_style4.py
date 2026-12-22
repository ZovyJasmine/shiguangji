"""第 5 个名额的补测：绘本手绘 vs 美漫硬朗（强化版）。

背景：现有 10 种里，治愈淡彩（≈普通日式）、美漫（实测偏写实日式）、少女漫画（自带贴纸）
在 i2v 阶段都不成立。第 5 个位置需要一个新的、且与已选 4 个区分明显的画风。

两个候选：
  A 绘本手绘（彩铅/儿童绘本）—— 最贴合"日记本"这个产品本体
  B 美漫硬朗（heavy ink + halftone + 高对比）—— 补"燃/运动"这个情绪缺口

2 段完整链路 × (¥0.2 + ¥0.75) ≈ ¥2.3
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

TESTS = [
    ("绘本手绘", "children's picture book illustration, colored pencil and soft gouache texture, "
                 "visible paper grain, warm gentle storybook palette, simple clean shapes"),
    ("美漫硬朗", "American comic book art, heavy black ink outlines, halftone dot shading, "
                 "high contrast dramatic lighting, bold graphic shapes"),
]


def run(name, hint):
    t0 = time.time()
    # 先出这一画风的定妆图（不带参考，作为根）
    sheet = S.t2i_submit(
        f"{hint} Character reference of {WHO}. Standing straight facing the camera, full body. "
        "The character fills most of the frame, face clearly visible and sharply detailed. "
        "Plain solid pale background with no pattern, no stars, no seal, no decorative frame. "
        "Single figure only, one character, no panels, no text, no border.")
    sheet_p = OUT / f"style4_sheet_{name}.png"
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
    with ThreadPoolExecutor(max_workers=2) as ex:
        res = list(ex.map(lambda t: run(*t), TESTS))

    files = []
    for name, sheet_p, frame, clip in res:
        dur = R.probe_duration(str(S._local_media(clip)))
        picks = [sheet_p, S._local_media(frame)]
        for at in (0.05, max(0.1, dur - 0.15)):
            p = OUT / f"style4_{name}_{int(at*10)}.jpg"
            R._run([R.ffmpeg_exe(), "-y", "-ss", f"{at:.3f}", "-i", str(S._local_media(clip)),
                    "-frames:v", "1", "-q:v", "2", str(p)])
            picks.append(p)
        files.append((name, picks))

    args = [R.ffmpeg_exe(), "-y"]
    flat = [p for _, ps in files for p in ps]
    for p in flat:
        args += ["-i", str(p)]
    parts = [f"[{i}:v]scale=270:480,setsar=1[v{i}]" for i in range(len(flat))]
    for r, (name, ps) in enumerate(files):
        parts.append("".join(f"[v{r*4+c}]" for c in range(4)) + f"hstack=4[r{r}]")
    parts.append("".join(f"[r{i}]" for i in range(len(files))) + f"vstack={len(files)}[o]")
    out = OUT / "style4_sheet.jpg"
    args += ["-filter_complex", ";".join(parts), "-map", "[o]", "-q:v", "3", str(out)]
    R._run(args)
    print("\n对比图:", out, "\n每行: 定妆图 / 首帧 / 视频开头 / 视频结尾")
    print("行顺序:", " / ".join(n for n, _ in files))


if __name__ == "__main__":
    main()
