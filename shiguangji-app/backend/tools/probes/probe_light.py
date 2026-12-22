"""验证「暖光日常」和「逆光青春」是不是真的两种画面。

同一张定妆图、同一句动作、同一句画风，只换光影包，各出一张首帧图。
这是给「取两个别名」这件事做的唯一检验：如果两张图差不出来，那这两个名字就是自嗨。
"""

# 脚本住在子目录里，但要 import backend 根的 server / jobq / db：
# 向上找到含 server.py 的那层塞进 sys.path，从任何目录运行都找得到。
import sys as _sys
from pathlib import Path as _Path
_root = _Path(__file__).resolve().parent
while not (_root / "server.py").exists() and _root != _root.parent:
    _root = _root.parent
_sys.path.insert(0, str(_root))
import render as R
import server as S
from pathlib import Path

SHEET = "/media/frames/probe_sheet.png"
WHO = ("the same young woman as the character reference, shoulder-length black hair, "
       "cream cable-knit sweater, dark jeans, canvas tote bag")
SHOT = "She pushes open the old wooden door and steps into the courtyard, medium shot from behind"

out_dir = S.MEDIA_DIR / "frames"
got = []
for light, reuse in (("暖光日常", "key_e609a992fc.png"), ("逆光青春", "")):
    dst = out_dir / f"light_{light}.jpg"
    # t2i_submit 已经把图收进媒体库了，返回的就是本地 /media 路径，不用再下载
    if not dst.exists():
        src = out_dir / reuse
        if not (reuse and src.exists()):
            base = (f"{S.REF_GUARD}{S.style_hint('日系动画')} {WHO}. {SHOT}. "
                    "Vertical 9:16 framing, one single moment, no text, no panels, no border.")
            prompt = S._with_light(base, "日系动画", light)
            rel = S.t2i_submit(prompt, ref=SHEET)
            src = S.MEDIA_DIR / rel.replace("/media/", "", 1)
        dst.write_bytes(src.read_bytes())
    print(f"{light}: {dst.name} {dst.stat().st_size // 1024} KB")
    got.append((light, dst))

args = [R.ffmpeg_exe(), "-y"]
for _, p in got:
    args += ["-i", str(p)]
parts = [f"[{i}:v]scale=520:924:force_original_aspect_ratio=increase,"
         f"crop=520:924,setsar=1[v{i}]" for i in range(len(got))]
parts.append("".join(f"[v{i}]" for i in range(len(got))) + f"hstack={len(got)}[o]")
dst = out_dir / "light_compare.jpg"
args += ["-filter_complex", ";".join(parts), "-map", "[o]", "-q:v", "3", str(dst)]
R._run(args)
print("对比图:", dst, dst.stat().st_size // 1024, "KB")
print("左=暖光日常  右=逆光青春")
