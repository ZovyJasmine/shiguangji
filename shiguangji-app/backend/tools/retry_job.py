# -*- coding: utf-8 -*-
"""补跑失败的那一段（只补第 4 段，已出的 5 段不重做），然后拼接。"""

# 脚本住在子目录里，但要 import backend 根的 server / jobq / db：
# 向上找到含 server.py 的那层塞进 sys.path，从任何目录运行都找得到。
import sys as _sys
from pathlib import Path as _Path
_root = _Path(__file__).resolve().parent
while not (_root / "server.py").exists() and _root != _root.parent:
    _root = _root.parent
_sys.path.insert(0, str(_root))
import time

import db
import jobq
import server as S

JID = _sys.argv[1] if len(_sys.argv) > 1 else ""
if not JID:
    raise SystemExit("用法：python tools/retry_job.py <job_id>")

# BGM 走真实解析（4 首曲库按 key 取），不猜路径
bgm = S._bgm_file("soft")
print("BGM:", bgm, "存在:", bool(bgm and bgm.is_file()))

print(jobq.retry(JID))
jobq.start()

t0 = time.time()
last = ""
while time.time() - t0 < 600:
    j = db.get_job(JID) or {}
    if j.get("stage") != last:
        last = j.get("stage")
        print(f"[{time.time() - t0:5.0f}s] {j.get('status')} | {last}")
    if j.get("status") in ("done", "failed", "canceled"):
        break
    time.sleep(3)

j = db.get_job(JID) or {}
print("\n==== 结果 ====")
print("状态:", j.get("status"), "| 耗时:", round(time.time() - t0), "秒")
print("错误:", (j.get("error") or "")[:200])
print("作品:", j.get("work_id"), j.get("video_url"))
for i, s in enumerate(j.get("shots") or []):
    print(f"  {i + 1} {s.get('state'):5s} {str(s.get('video'))[-26:]}")
