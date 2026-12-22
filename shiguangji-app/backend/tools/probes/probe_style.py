"""画风普查：同一人物描述、同一姿势、只换画风前缀，10 种风格各出一张定妆图。

为什么要这么测：
  生图阶段是唯一能"干净"看到画风本身的环节（i2v 会按自己的训练分布重画一遍）。
  同一句人物描述把内容变量全压死，剩下的差异 100% 来自画风。

花费：10 张 × ¥0.2 = ¥2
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
from pathlib import Path

import server as S
import render as R

OUT = S.MEDIA_DIR / "frames"
WHO = ("a young woman in her late twenties, shoulder-length black hair, "
       "cream knit sweater, dark blue jeans, canvas tote bag")

STYLES = [
    ("新海诚", "Makoto Shinkai anime style, vivid saturated sky, dramatic light rays, lens flare"),
    ("吉卜力", "Studio Ghibli hand-painted anime style, soft watercolor texture, warm natural colors"),
    ("少女漫画", "Japanese shoujo manga style, soft pastel palette, screentone shading, "
                "sparkling eyes, delicate floral overlays, thin elegant linework"),
    ("国风水墨", "traditional Chinese ink wash painting style, generous negative space, rice paper texture"),
    ("大鱼海棠", "Chinese fantasy animation style like Big Fish & Begonia, rich red and blue, classical patterns"),
    ("蜡笔小新", "Crayon Shin-chan style simple bold outline cartoon, exaggerated expressions"),
    ("像素风", "8-bit pixel art retro game style"),
    ("美漫硬朗", "American comic style, strong shadows, bold ink outlines"),
    ("治愈淡彩", "healing pastel low-saturation illustration, soft light, lots of negative space"),
    ("黑白漫画", "black and white manga style, screentone shading, dramatic panels"),
]


def main():
    got = []
    for idx, (name, hint) in enumerate(STYLES, 1):
        prompt = (
            f"{hint} Character reference of {WHO}. Standing straight facing the camera, "
            "front view, full body, calm neutral expression, plain pale background. "
            "Single figure only, one character, no panels, no text, no border."
        )
        t0 = time.time()
        try:
            url = S.t2i_submit(prompt)
            p = OUT / Path(url).name
            got.append((name, p))
            print(f"[{idx}/{len(STYLES)}] {name:6s} OK {round(time.time()-t0,1)}s "
                  f"{p.stat().st_size//1024}KB", flush=True)
        except Exception as e:
            print(f"[{idx}/{len(STYLES)}] {name:6s} FAIL {str(e)[:140]}", flush=True)

    if not got:
        print("全部失败")
        return

    # 5 列 × 2 行 拼一张对比图
    cols = 5
    args = [R.ffmpeg_exe(), "-y"]
    for _, p in got:
        args += ["-i", str(p)]
    parts = [f"[{i}:v]scale=300:533,setsar=1[v{i}]" for i in range(len(got))]
    for r in range(2):
        idx = [r * cols + c for c in range(cols)]
        idx = [i for i in idx if i < len(got)]
        if not idx:
            continue
        parts.append("".join(f"[v{i}]" for i in idx) + f"hstack={len(idx)}[r{r}]")
    parts.append("[r0][r1]vstack=2[o]")

    out = OUT / "style_sheet_10.jpg"
    args += ["-filter_complex", ";".join(parts), "-map", "[o]", "-q:v", "3", str(out)]
    R._run(args)
    print("\n对比图:", out, out.stat().st_size // 1024, "KB")
    print("顺序:", " / ".join(n for n, _ in got))


if __name__ == "__main__":
    main()
