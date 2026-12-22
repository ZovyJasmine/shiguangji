"""画风 i2v 保留度测试：三种差异最大的画风，走完整链路看视频阶段还剩多少。

为什么要单独测这一环：
  P0 已证明「吉卜力水彩」进 i2v 会被抹成通用日式数字动画 —— 生图守得住的画风，
  视频模型会按自己的训练分布重画一遍。所以「模型支持什么画风」的真正答案要在 i2v 之后看。

每格链路：定妆图（已有）→ 首帧图（带 REF_GUARD）→ i2v 5 秒 → 抽 首/中/末 三帧对比
成本：3 × (¥0.2 首帧 + ¥0.75 视频) ≈ ¥2.85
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

# 与 probe_style2 保持一致，才能直接复用那一轮的定妆图
TESTS = [
    ("3D卡通", "Pixar Disney style 3D animated character, soft rounded forms, "
               "subsurface skin shading, gentle warm rim light, big expressive eyes",
     OUT / "style2_1_3D卡通.png"),
    ("国风淡彩", "Chinese watercolor illustration, soft muted ink and pale wash palette, "
                 "delicate inkline, xuan paper grain, quiet oriental mood",
     OUT / "style2_2_国风淡彩.png"),
    ("新海诚", "Makoto Shinkai anime style, clean precise linework, luminous soft light "
               "on the character, subtle lens flare",
     OUT / "style2_3_新海诚.png"),
]

# 同一个"日记镜头"：推门进院子。动作写明确，避免模型只做呼吸。
SHOT = ("She pushes open the wooden door of an old house and steps into the courtyard, "
        "mid shot from a three-quarter angle, late afternoon light, moss on the stone step. "
        "Vertical 9:16 framing, one single moment, no text, no panels, no border.")


def run(name, hint, sheet):
    t0 = time.time()
    frame = S.t2i_submit(f"{S.REF_GUARD}{hint} {WHO}, {SHOT}",
                         ref=f"/media/frames/{Path(sheet).name}")
    t1 = time.time()
    tid = S.i2v_submit(frame, f"{hint} {SHOT}", 5, "continue")
    clip = S.wait_video(tid)
    t2 = time.time()
    print(f"[{name}] 首帧 {round(t1-t0,1)}s · 视频 {round(t2-t1,1)}s · clip={clip}", flush=True)
    return name, hint, frame, clip


def main():
    with ThreadPoolExecutor(max_workers=3) as ex:
        results = list(ex.map(lambda t: run(*t), TESTS))

    # 每格抽 首/中/末 三帧，3 风格 × 3 时刻 = 3 行 × 3 列
    files, order = [], []
    for name, hint, frame, clip in results:
        dur = R.probe_duration(str(S._local_media(clip)))
        picks = []
        for at in (0.05, dur / 2, max(0.1, dur - 0.15)):
            src = S._local_media(clip)
            p = OUT / f"keep_{name}_{int(at*10)}.jpg"
            R._run([R.ffmpeg_exe(), "-y", "-ss", f"{at:.3f}", "-i", str(src),
                    "-frames:v", "1", "-q:v", "2", str(p)])
            picks.append(p)
        files += picks
        order.append(f"{name}(首/中/末)")

    args = [R.ffmpeg_exe(), "-y"]
    for f in files:
        args += ["-i", str(f)]
    parts = [f"[{i}:v]scale=300:533,setsar=1[v{i}]" for i in range(9)]
    for r in range(3):
        parts.append("".join(f"[v{r*3+c}]" for c in range(3)) + f"hstack=3[r{r}]")
    parts.append("[r0][r1][r2]vstack=3[o]")
    out = OUT / "style_keep_sheet.jpg"
    args += ["-filter_complex", ";".join(parts), "-map", "[o]", "-q:v", "3", str(out)]
    R._run(args)
    print("\n对比图:", out)
    print("行顺序:", " / ".join(order))
    for name, _, _, clip in results:
        print(" clip:", name, clip)


if __name__ == "__main__":
    main()
