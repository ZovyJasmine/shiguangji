# -*- coding: utf-8 -*-
"""
走查：批量重出是不是真的并发跑
================================
用户实测「重出第 1 段（1/6）已用 3:26」—— 6 段串行要十几分钟。这个脚本守住：

  1. 多段重出**并发**跑（墙钟时间接近「最慢的一段」，不是相加）；
  2. 并发上限认 SEG_CONCURRENCY（撞 429 时把它调小就真的会变慢/变稳）；
  3. 单段「重出这一段」仍是原来的文案「正在重出第 N 段」，没被并发文案顶掉；
  4. 一段失败不打断其他段，最后如实报是哪几段没出来；
  5. 每段开工前首帧清空（换了描述就该重画），但定妆图只备一次。

全部打桩：不调模型、不花钱、不碰真任务（job id 用 qa- 前缀，update 影响 0 行）。
"""

# 脚本住在子目录里，但要 import backend 根的 server / jobq / db：
# 向上找到含 server.py 的那层塞进 sys.path，从任何目录运行都找得到。
import sys as _sys
from pathlib import Path as _Path
_root = _Path(__file__).resolve().parent
while not (_root / "server.py").exists() and _root != _root.parent:
    _root = _root.parent
_sys.path.insert(0, str(_root))
import threading
import time

import jobq
import server as S
from app.domain import segments as seg   # wait_video 所在模块（S3 搬出）
from tests.harness import ok, report


# ---------------------------------------------------------------- 桩
def make_shots(n):
    return [{"no": "%02d" % (i + 1), "kind": "comic", "desc": "第%d段" % (i + 1),
             "caption": "", "frame": "/media/frames/old%d.png" % i, "video": ""}
            for i in range(n)]


def fake_ctx(job):
    """用真 Ctx（stage/patch_shot/tick_done 都走真逻辑），只把 db 读写挡掉。"""
    return jobq.Ctx(job)


_real_get_job = jobq.db.get_job
_real_update = jobq.db.update_job
STAGES = []


def quiet_db():
    jobq.db.get_job = lambda jid: {"id": jid, "status": "running"}
    jobq.db.update_job = lambda jid, **kw: STAGES.append(kw.get("stage")) if kw.get("stage") else None
    # Ctx 里的 db 是 jobq 里 import 的同一个模块对象，改一次两边都生效
    S.db.get_job = jobq.db.get_job
    S.db.update_job = jobq.db.update_job


def loud_db():
    jobq.db.get_job = _real_get_job
    jobq.db.update_job = _real_update
    S.db.get_job = _real_get_job
    S.db.update_job = _real_update


class Meter:
    """记录同时在跑的段数与峰值。"""

    def __init__(self):
        self.lock = threading.Lock()
        self.now = 0
        self.peak = 0
        self.order = []

    def enter(self, i):
        with self.lock:
            self.now += 1
            self.peak = max(self.peak, self.now)
            self.order.append(i)

    def leave(self):
        with self.lock:
            self.now -= 1


def fake_gen(meter, sleep=0.35, boom=()):
    def fn(payload, shots, i, ctx, n, sheets=None):
        meter.enter(i)
        try:
            time.sleep(sleep)
            if i in boom:
                raise jobq.SegError("模拟失败", "fatal")
            return "/media/films/new%d.mp4" % i
        finally:
            meter.leave()
    return fn


_real_gen = S._gen_segment


def run(n, want, sleep=0.35, boom=(), conc=6):
    STAGES.clear()
    S.SEG_CONCURRENCY = conc
    shots = make_shots(n)
    p = {"indexes": list(want), "style": "日系动画", "characters": []}
    job = {"id": "qa-reseg", "kind": "reseg", "payload": p, "shots": shots, "total": 0}
    ctx = fake_ctx(job)
    meter = Meter()
    S._gen_segment = fake_gen(meter, sleep, boom)
    t0 = time.time()
    err = None
    try:
        S.run_reseg(job, ctx)
    except jobq.SegError as e:
        err = e
    except jobq.JobCanceled:
        err = "canceled"
    finally:
        wall = time.time() - t0
        S._gen_segment = _real_gen
    return {"wall": wall, "peak": meter.peak, "shots": ctx.shots, "err": err,
            "stages": list(STAGES), "ctx": ctx}


quiet_db()
try:
    print("\n[1] 6 段一起重出：应该是并发，不是一段一段排队")
    r = run(6, range(6), sleep=0.4, conc=6)
    ok("墙钟≈最慢的一段（<1.5s，串行要 2.4s）", r["wall"] < 1.5, "%.2fs" % r["wall"])
    ok("峰值并发 ≥4", r["peak"] >= 4, r["peak"])
    ok("6 段都拿到了新片子",
       sum(1 for s in r["shots"] if str(s.get("video") or "").startswith("/media/films/new")) == 6,
       [s.get("video") for s in r["shots"]])
    ok("进度文案是「并发重出中」", any("并发重出中" in (x or "") for x in r["stages"]),
       r["stages"][:4])
    ok("开工前每段首帧都清空了（换了描述要重画）",
       all(s.get("frame") == "" for s in r["shots"]), [s.get("frame") for s in r["shots"]])

    print("\n[2] 并发上限认 SEG_CONCURRENCY（调小就真的变稳）")
    r = run(6, range(6), sleep=0.25, conc=2)
    ok("峰值不超过 2", r["peak"] <= 2, r["peak"])
    ok("墙钟≈3 批（0.75s 起，串行 1.5s）", 0.7 < r["wall"] < 1.45, "%.2fs" % r["wall"])

    print("\n[3] 单段「重出这一段」文案不变（既有交互不能被动）")
    r = run(3, [1], sleep=0.1, conc=6)
    ok("文案是「正在重出第 2 段」", any("正在重出第 2 段" in (x or "") for x in r["stages"]),
       r["stages"][:3])
    ok("单段不出现并发文案", not any("并发重出中" in (x or "") for x in r["stages"]), r["stages"][:3])
    ok("只有第 2 段换了片子",
       r["shots"][1].get("video") == "/media/films/new1.mp4" and not r["shots"][0].get("video")
       and not r["shots"][2].get("video"),
       [s.get("video") for s in r["shots"]])

    print("\n[4] 一段失败不打断其他段，最后如实报是哪几段")
    r = run(6, range(6), sleep=0.3, boom=(2,), conc=6)
    ok("报错点名第 3 段", isinstance(r["err"], jobq.SegError) and "第 3 段" in r["err"].msg,
       getattr(r["err"], "msg", r["err"]))
    ok("其余 5 段照样出完", sum(1 for s in r["shots"] if s.get("video")) == 5,
       [s.get("video") for s in r["shots"]])
    ok("失败那段状态标 fail",
       r["shots"][2].get("state") == "fail", r["shots"][2].get("state"))

    print("\n[5] 取消能打断并发（不是等全部跑完）")
    S.SEG_CONCURRENCY = 6
    shots = make_shots(6)
    job = {"id": "qa-reseg", "kind": "reseg",
           "payload": {"indexes": list(range(6)), "characters": []},
           "shots": shots, "total": 0}
    ctx = fake_ctx(job)
    meter = Meter()

    def slow_gen(payload, sh, i, c, n, sheets=None):
        """模拟真出片：每 0.1 秒看一眼「用户是不是点了停止」（真代码是 wait_video 的 guard）。"""
        meter.enter(i)
        try:
            for _ in range(20):
                c.check_cancel()
                time.sleep(0.1)
            return "/media/films/x%d.mp4" % i
        finally:
            meter.leave()

    S._gen_segment = slow_gen
    t0 = time.time()
    got_cancel = False

    def cancel_soon():
        time.sleep(0.35)
        ctx.canceled = True

    threading.Thread(target=cancel_soon, daemon=True).start()
    try:
        S.run_reseg(job, ctx)
    except jobq.JobCanceled:
        got_cancel = True
    finally:
        wall = time.time() - t0
        S._gen_segment = _real_gen
    ok("取消后 1 秒内就退出（不用等 2 秒的段跑完）", got_cancel and wall < 1.5, "%.2fs" % wall)

    print("\n[6] 停止制作能打断「等视频」本身（不然要等这一段最多 10 分钟）")
    _sleep = time.sleep
    n_calls = {"n": 0}

    class _R:
        status_code = 200

        def json(self):
            return {"output": {"task_status": "RUNNING"}}

    _get = seg.requests.get
    seg.requests.get = lambda *a, **kw: (_R(), n_calls.__setitem__("n", n_calls["n"] + 1))[0]
    time.sleep = lambda s: None                      # 别真等 5 秒
    try:
        def guard():
            if n_calls["n"] >= 2:
                raise jobq.JobCanceled()

        raised = ""
        t0 = time.time()
        try:
            S.wait_video("fake-task", guard=guard, timeout=600)
        except jobq.JobCanceled:
            raised = "canceled"
        except Exception as e:                       # 不该走到别处
            raised = repr(e)
        ok("等待中途被停止 → 抛 JobCanceled 而不是跑满 10 分钟",
           raised == "canceled", raised)
        ok("停止是在轮询循环里生效的（查了 2 次就停）", n_calls["n"] == 2, n_calls["n"])
    finally:
        time.sleep = _sleep
        seg.requests.get = _get
finally:
    loud_db()

raise SystemExit(report())
