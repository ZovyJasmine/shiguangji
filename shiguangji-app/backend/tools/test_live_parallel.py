# -*- coding: utf-8 -*-
"""6 路并发真跑：6 个连续镜头走完整链路（定妆图 → 首帧图 → 并发 i2v → 拼接）。
成本约 ¥5.9，用来验证限流与真实耗时。"""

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

CHAR = ("a young woman with shoulder-length black hair, cream knit sweater, "
        "dark blue jeans, canvas tote bag")

SHOTS = [
    ("她站在老屋门前", "She stands in front of an old wooden house at dusk, looking up at "
                 "the tiled roof, a canvas tote bag on her shoulder. Wide shot, camera "
                 "slowly pushes in."),
    ("推开那扇门", "She pushes the wooden door open with one hand and steps inside, warm "
               "amber light spilling across her sweater. Medium shot from behind."),
    ("走进堂屋", "She walks slowly through a dim ancestral hall, dust floating in a shaft "
             "of light, faded family portraits on the wall. Tracking shot following her."),
    ("桌上有个相册", "She stops in front of a dusty wooden table and reaches for a photo "
                 "album lying on it. Medium close-up from the side."),
    ("翻开第一页", "She opens the album and looks down at the pages, her fingers touching "
               "a faded photograph. Close-up on her hands and the album."),
    ("眼睛湿了", "She lifts her eyes from the album, tears welling up, a faint smile. "
             "Extreme close-up on her face, soft window light from the left."),
]

shots = []
for k, (cap, prompt) in enumerate(SHOTS, 1):
    shots.append({"id": f"k{k}", "kind": "comic", "dur": 5, "no": f"{k:02d}",
                  "caption": cap, "desc": cap, "prompt": prompt, "video": ""})

payload = {
    "style": "吉卜力", "mood": "治愈", "character": CHAR,
    "date": "2026-11-27", "date_label": "2026年11月27日",
    "duration": 30, "shots": shots,
}

for old in db.jobs_by_status("queued", "running"):
    db.update_job(old["id"], status="canceled", stage="测试前清理")
    print("cleared", old["id"])

job = jobq.enqueue("film", payload, total=len(shots))
jid = job["id"]
print("job:", jid, "| 并发度:", S.SEG_CONCURRENCY, "| 段数:", len(shots))
jobq.start()

t0 = time.time()
last = ""
while time.time() - t0 < 900:
    j = db.get_job(jid) or {}
    if j.get("stage") != last:
        last = j.get("stage")
        print(f"[{time.time() - t0:5.0f}s] {j.get('status')} | {last}")
    if j.get("status") in ("done", "failed", "canceled"):
        break
    time.sleep(3)

j = db.get_job(jid) or {}
used = round(time.time() - t0)
print("\n==== 结果 ====")
print("状态:", j.get("status"), "| 耗时:", used, "秒")
print("错误:", (j.get("error") or "")[:300])
print("作品:", j.get("work_id"), j.get("video_url"))
for i, s in enumerate(j.get("shots") or []):
    print(f"  {i + 1} {s.get('state'):5s} video={str(s.get('video'))[-28:]:30s} "
          f"frame={str(s.get('frame'))[-24:]}")
