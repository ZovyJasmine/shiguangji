# -*- coding: utf-8 -*-
"""并发改造的离线验证：不调 API、不花钱。跑在临时库上，不碰真实数据。"""

# 脚本住在子目录里，但要 import backend 根的 server / jobq / db：
# 向上找到含 server.py 的那层塞进 sys.path，从任何目录运行都找得到。
import sys as _sys
from pathlib import Path as _Path
_root = _Path(__file__).resolve().parent
while not (_root / "server.py").exists() and _root != _root.parent:
    _root = _root.parent
_sys.path.insert(0, str(_root))
import tempfile
import threading
import time
from pathlib import Path

import db
from app.domain import segments as seg   # 逐段生成所在模块

TMP = Path(tempfile.mkdtemp(prefix="sgj_conc_"))
db.DATA_DIR = TMP
db.DB_PATH = TMP / "t.db"
try:
    del db._local.conn
except AttributeError:
    pass

import jobq
from tests.harness import ok as ck, report   # 记账与收尾走唯一骨架

jobq.DELAYS = [0, 0]          # 测试里不让重试真的等 13 秒


# ---------------------------------------------------------------- 1) SQLite 并发写
errs = []


def writer(i):
    try:
        for _ in range(5):
            db.update_job("j1", stage=f"w{i}")
    except Exception as e:
        errs.append(repr(e))


db.create_job("j1", "film", {"shots": [{"id": f"s{k}"} for k in range(8)]}, total=8)
ths = [threading.Thread(target=writer, args=(i,)) for i in range(8)]
[t.start() for t in ths]
[t.join() for t in ths]
ck("8 线程写库不报 locked", not errs, str(errs[:2]))
mode = db._local.conn.execute("PRAGMA journal_mode").fetchone()[0]
ck("WAL 已开启", str(mode).lower() == "wal", str(mode))

# ---------------------------------------------------------------- 2) 8 段并发提速
job = db.get_job("j1")
ctx = jobq.Ctx(job)
ctx.total = 8


def fn(i):
    time.sleep(0.3)
    ctx.patch_shot(i, frame=f"/media/frames/f{i}.png", video=f"/media/v{i}.mp4")
    return f"/media/v{i}.mp4"


t0 = time.time()
res = jobq.run_parallel(ctx, list(range(8)),
                        lambda i: jobq.attempt(ctx, i, lambda k: fn(i)), 4)
dt = time.time() - t0
ck("8 段全部成功", len(res) == 8, f"got {len(res)}")
ck("4 路并发确实变快", dt < 1.6, f"{dt:.2f}s（串行应约 2.4s）")
fresh = db.get_job("j1")["shots"]
ck("frame 与 video 都落库",
   all(fresh[i].get("frame") and fresh[i].get("video") for i in range(8)))
ck("进度写满", db.get_job("j1")["progress"] == 8, str(db.get_job("j1")["progress"]))
ck("ctx 与库一致", all(ctx.shots[i].get("video") for i in range(8)))

# ---------------------------------------------------------------- 3) 一段失败不打断其他
db.create_job("j2", "film", {"shots": [{"id": f"s{k}"} for k in range(6)]}, total=6)
ctx2 = jobq.Ctx(db.get_job("j2"))
ctx2.total = 6


def fn2(i):
    time.sleep(0.1)
    if i == 2:
        raise jobq.SegError("撞审核", "fatal")
    ctx2.patch_shot(i, video=f"v{i}")
    return f"v{i}"


res2 = jobq.run_parallel(ctx2, list(range(6)),
                         lambda i: jobq.attempt(ctx2, i, lambda k: fn2(i)), 3)
ck("失败段不打断其他段", len(res2) == 5, f"got {len(res2)}")
ck("失败段被记下", ctx2.failures == [2], str(ctx2.failures))
ck("已出片的段都留着",
   all(db.get_job("j2")["shots"][i].get("video") for i in range(6) if i != 2))
ck("失败段标了 fail", db.get_job("j2")["shots"][2].get("state") == "fail")

# ---------------------------------------------------------------- 4) 自动重试仍然有效
db.create_job("j3", "film", {"shots": [{"id": "s0"}]}, total=1)
ctx3 = jobq.Ctx(db.get_job("j3"))
ctx3.total = 1
calls = {"n": 0}


def fn3(i):
    calls["n"] += 1
    if calls["n"] < 3:
        raise jobq.SegError("限流", "retry")
    return "ok"


res3 = jobq.run_parallel(ctx3, [0],
                         lambda i: jobq.attempt(ctx3, i, lambda k: fn3(i)), 2)
ck("重试到第 3 次成功", res3.get(0) == "ok" and calls["n"] == 3, f"calls={calls['n']}")

# ---------------------------------------------------------------- 5) 取消能快速停下
db.create_job("j4", "film", {"shots": [{"id": f"s{k}"} for k in range(6)]}, total=6)
ctx4 = jobq.Ctx(db.get_job("j4"))
ctx4.total = 6
started = []


def fn4(i):
    started.append(i)
    ctx4.sleep(0.6)
    return f"v{i}"


threading.Thread(target=lambda: (time.sleep(0.25),
                                 db.update_job("j4", status="canceled")),
                 daemon=True).start()
try:
    jobq.run_parallel(ctx4, list(range(6)),
                      lambda i: jobq.attempt(ctx4, i, lambda k: fn4(i)), 3)
    ck("取消抛 JobCanceled", False, "没有抛")
except jobq.JobCanceled:
    ck("取消抛 JobCanceled", True)
ck("取消后没有全部跑完", len(started) <= 4, f"started={len(started)}")

# ---------------------------------------------------------------- 6) 首帧图复用
calls2 = {"t2i": 0, "i2v": 0}
seg.t2i_submit = lambda p, ref="", size="720*1280": (
    calls2.update(t2i=calls2["t2i"] + 1) or "/media/frames/x.png")
seg.i2v_submit = lambda img, p, sec, fid: (
    calls2.update(i2v=calls2["i2v"] + 1) or "task-1")
seg.wait_video = lambda tid, tick=None, timeout=600, **kw: "/media/clips/v.mp4"


class C:
    """最小替身：只保留 patch_shot 真正写回分镜的行为（原样 no-op 会掩盖 bug）。"""

    def __init__(self, shots):
        self.shots = shots

    def patch_shot(self, i, **k):
        self.shots[i].update(k)

    def stage(self, *a, **k):
        pass

    def check_cancel(self):      # 假 ctx 也要能应答「用户点没点停止」（V2-98）
        pass


shots = [{"kind": "comic", "prompt": "Studio Ghibli style. She walks in."}]
seg.gen_comic({"character": "a young woman, shoulder-length black hair",
              "style": "吉卜力"}, shots, 0, C(shots), 0, "/media/frames/sheet.png")
ck("没有首帧时先画一张", calls2["t2i"] == 1, str(calls2))
ck("首帧写回分镜", shots[0].get("frame") == "/media/frames/x.png")
ck("i2v 用的是这张首帧", calls2["i2v"] == 1)
calls2["t2i"] = 0
seg.gen_comic({"character": "a young woman", "style": "吉卜力"},
             shots, 0, C(shots), 0, "/media/frames/sheet.png")
ck("已画过的首帧不重画", calls2["t2i"] == 0, str(calls2))

raise SystemExit(report())
