# -*- coding: utf-8 -*-
"""临时探针：确认生图模型的调用方式。验证完即删，不进项目。"""

# 脚本住在子目录里，但要 import backend 根的 server / jobq / db：
# 向上找到含 server.py 的那层塞进 sys.path，从任何目录运行都找得到。
import sys as _sys
from pathlib import Path as _Path
_root = _Path(__file__).resolve().parent
while not (_root / "server.py").exists() and _root != _root.parent:
    _root = _root.parent
_sys.path.insert(0, str(_root))
import sys
import requests
import server as S

KEY = S.API_KEY
H = {"Authorization": "Bearer " + KEY, "Content-Type": "application/json"}
PROMPT = (
    "Studio Ghibli hand-painted anime style. Character sheet of a young woman, "
    "shoulder-length black hair, cream knit sweater, dark jeans, front view, full body, "
    "plain soft background, no text."
)


def show(tag, r):
    print(f"\n--- {tag}  HTTP {r.status_code}")
    print(r.text[:1000])


# A. multimodal-generation 同步（wan2.7 / qwen-image 这类统一生成编辑模型常用）
body_a = {
    "model": "wan2.7-image",
    "input": {"messages": [{"role": "user", "content": [{"text": PROMPT}]}]},
    "parameters": {"size": "720*1280", "n": 1, "watermark": False},
}
try:
    r = requests.post(S.BASE + "/api/v1/services/aigc/multimodal-generation/generation",
                      headers=H, json=body_a, timeout=180)
    show("A multimodal-generation", r)
    if r.status_code == 200:
        sys.exit(0)
except Exception as e:
    print("A ERR", str(e)[:200])

# B. text2image 异步（wanx 系列老接口）
body_b = {
    "model": "wan2.7-image",
    "input": {"prompt": PROMPT},
    "parameters": {"size": "720*1280", "n": 1},
}
try:
    r = requests.post(S.BASE + "/api/v1/services/aigc/text2image/image-synthesis",
                      headers={**H, "X-DashScope-Async": "enable"},
                      json=body_b, timeout=120)
    show("B text2image async", r)
except Exception as e:
    print("B ERR", str(e)[:200])
