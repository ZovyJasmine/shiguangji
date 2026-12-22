# -*- coding: utf-8 -*-
"""P0 探针第二步：验证「定妆图 → 参考图 → 新镜头」能不能锁住同一张脸。验证完即删。"""

# 脚本住在子目录里，但要 import backend 根的 server / jobq / db：
# 向上找到含 server.py 的那层塞进 sys.path，从任何目录运行都找得到。
import sys as _sys
from pathlib import Path as _Path
_root = _Path(__file__).resolve().parent
while not (_root / "server.py").exists() and _root != _root.parent:
    _root = _root.parent
_sys.path.insert(0, str(_root))
import requests
import server as S

H = {"Authorization": "Bearer " + S.API_KEY, "Content-Type": "application/json"}
URL = S.BASE + "/api/v1/services/aigc/multimodal-generation/generation"
FRAMES = S.MEDIA_DIR / "frames"
FRAMES.mkdir(parents=True, exist_ok=True)

STYLE = "Studio Ghibli hand-painted anime style, soft watercolor texture, warm natural colors."


def t2i(tag: str, prompt: str, ref: str = "") -> str:
    content = []
    if ref:
        content.append({"image": S.image_to_data_url(ref)})
    content.append({"text": prompt})
    body = {
        "model": "wan2.7-image",
        "input": {"messages": [{"role": "user", "content": content}]},
        "parameters": {"size": "720*1280", "n": 1, "watermark": False},
    }
    r = requests.post(URL, headers=H, json=body, timeout=300)
    if r.status_code != 200:
        print(f"[{tag}] FAIL HTTP {r.status_code}: {r.text[:300]}")
        return ""
    url = r.json()["output"]["choices"][0]["message"]["content"][0]["image"]
    out = FRAMES / f"probe_{tag}.png"
    out.write_bytes(requests.get(url, timeout=180).content)
    print(f"[{tag}] OK -> {out}  ({out.stat().st_size // 1024} KB)")
    return f"/media/frames/{out.name}"


# 1) 定妆图：正面全身，纯色背景，单个人物（不是三视图拼版）
base = t2i("sheet", (
    f"{STYLE} Character reference of a young woman: shoulder-length black hair, "
    "cream knit sweater, dark blue jeans, canvas tote bag. Standing straight, facing "
    "the camera, front view, full body, calm neutral expression, plain pale background. "
    "Clean line art, single figure only, no text, no panels."
))

# 2) 同一角色、换场景：把定妆图当参考图喂回去
if base:
    t2i("same_scene", (
        f"{STYLE} The same young woman as in the reference image. Keep her face, "
        "hairstyle and clothing exactly identical. She stands at the entrance of an "
        "old wooden house at dusk, one hand resting on the door, moss on the stone "
        "step, warm amber light spilling from inside. Medium shot, vertical composition. "
        "No text."
    ), ref=base)

# 3) 同一角色、换机位与动作：验证侧脸是否还稳
if base:
    t2i("side", (
        f"{STYLE} The same young woman as in the reference image. Keep her face, "
        "hairstyle and clothing exactly identical. She is walking away down a narrow "
        "village path, seen from behind at three-quarter angle, morning mist, "
        "bamboo fence on both sides. Full body, vertical composition. No text."
    ), ref=base)
