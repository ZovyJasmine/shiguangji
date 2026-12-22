# -*- coding: utf-8 -*-
"""P0 探针第三步：参考图锁住人的同时压住了姿势，验证「只要角色设计、不要构图」能不能生效。"""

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
STYLE = "Studio Ghibli hand-painted anime style, soft watercolor texture, warm natural colors."
REF = "/media/frames/probe_sheet.png"

GUARD = ("The reference image defines ONLY this character's face, hairstyle and clothing. "
         "Do NOT copy its pose, camera angle, framing or background.")


def t2i(tag: str, prompt: str, ref: str = REF) -> None:
    content = [{"image": S.image_to_data_url(ref)}] if ref else []
    content.append({"text": prompt})
    body = {
        "model": "wan2.7-image",
        "input": {"messages": [{"role": "user", "content": content}]},
        "parameters": {"size": "720*1280", "n": 1, "watermark": False},
    }
    r = requests.post(URL, headers=H, json=body, timeout=300)
    if r.status_code != 200:
        print(f"[{tag}] FAIL {r.status_code}: {r.text[:300]}")
        return
    url = r.json()["output"]["choices"][0]["message"]["content"][0]["image"]
    out = FRAMES / f"probe_{tag}.png"
    out.write_bytes(requests.get(url, timeout=180).content)
    print(f"[{tag}] OK -> {out.name}")


t2i("push", (
    f"{STYLE} {GUARD} "
    "New shot: she is mid-step pushing the wooden door open with one hand, body turned "
    "three-quarter away from camera, coat sleeve catching the light. Low camera angle, "
    "medium shot from behind her shoulder, the warm interior visible through the gap. "
    "Different pose and angle from the reference. No text."
))

t2i("closeup", (
    f"{STYLE} {GUARD} "
    "New shot: extreme close-up of her face, eyes lowered toward a photo album in her hands, "
    "soft window light from the left, shallow depth of field, tears welling. "
    "Hanheld camera feel, only her face and shoulders in frame. No text."
))
