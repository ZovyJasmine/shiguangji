"""画风补测：3D 卡通（现有 10 种里的空缺）、国风淡彩（水墨改造版）、新海诚（压背景版）。

第一轮发现的问题：
  ① 水墨/像素/黑白 脸不可辨 —— 多镜头里"同一个人"会崩
  ② 少女漫画自带碎花星星、水墨带印章 —— 这些装饰在 i2v 里会乱动
  ③ 新海诚的风格词盖掉了"纯色背景"，自己画了天空

本轮改法：把"人物占画面主体、正视镜头、脸清晰、背景必须纯色无花纹"写成硬约束，
看能不能压住风格词。3 张 × ¥0.2 = ¥0.6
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

# 硬约束：人物必须大、脸必须清、背景必须纯色无花纹
HARD = ("The character fills most of the frame, medium-full shot, face clearly visible "
        "and sharply detailed. Plain solid pale background with no pattern, no flowers, "
        "no stars, no seal, no decorative frame, no props around her. "
        "Single figure only, one character, no panels, no text, no border.")

TESTS = [
    ("3D卡通", "Pixar Disney style 3D animated character, soft rounded forms, "
               "subsurface skin shading, gentle warm rim light, big expressive eyes"),
    ("国风淡彩", "Chinese watercolor illustration, soft muted ink and pale wash palette, "
                 "delicate ink linework, xuan paper grain, quiet oriental mood"),
    ("新海诚", "Makoto Shinkai anime style, clean precise linework, luminous soft light "
               "on the character, subtle lens flare"),
]


def main():
    got = []
    for idx, (name, hint) in enumerate(TESTS, 1):
        prompt = f"{hint} Character reference of {WHO}. Standing straight facing the camera, full body. {HARD}"
        t0 = time.time()
        try:
            url = S.t2i_submit(prompt)
            p = OUT / f"style2_{idx}_{name}.png"
            Path(p).write_bytes((OUT / Path(url).name).read_bytes())
            got.append((name, p))
            print(f"[{idx}/{len(TESTS)}] {name:6s} OK {round(time.time()-t0,1)}s {p.stat().st_size//1024}KB", flush=True)
        except Exception as e:
            print(f"[{idx}/{len(TESTS)}] {name:6s} FAIL {str(e)[:140]}", flush=True)

    if not got:
        return
    args = [R.ffmpeg_exe(), "-y"]
    for _, p in got:
        args += ["-i", str(p)]
    parts = [f"[{i}:v]scale=360:640,setsar=1[v{i}]" for i in range(len(got))]
    parts.append("".join(f"[v{i}]" for i in range(len(got))) + f"hstack={len(got)}[o]")
    out = OUT / "style2_sheet.jpg"
    args += ["-filter_complex", ";".join(parts), "-map", "[o]", "-q:v", "3", str(out)]
    R._run(args)
    print("对比图:", out)
    print("顺序:", " / ".join(n for n, _ in got))


if __name__ == "__main__":
    main()
