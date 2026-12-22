# -*- coding: utf-8 -*-
"""
走查：出片编排（app/domain/pipeline.py）
=======================================
S2 把 `run_film / run_reseg / run_stitch` 搬进 `domain/pipeline.py`，靠 `bind()` 把
「怎么画一段 / 怎么拼接 / 怎么排分镜」注进来（避免与 server 循环 import）。
这个脚本守住三件事，全部打桩、¥0：

  1. 整片出片：没有分镜时先排分镜 → 并发跑段 → 拼接 → 写回 work_id；
  2. 已有 video 的段标「沿用」并且**不再花一次钱**（不调 gen_segment）；
  3. 只要拼接时不碰模型；某段失败不打断其余段，最后点名报错。

依赖：server 已 import（它负责 bind）。跑法：./.venv/Scripts/python.exe tests/qa_pipeline.py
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
from app.domain import pipeline as P
from tests.harness import ok, report

_real = {k: getattr(P, k) for k in
         ("gen_segment", "stitch", "ensure_sheets", "cast_of", "characters_of",
          "sheet_ok", "storyboard_core", "concurrency")}
_real_db = (jobq.db.get_job, jobq.db.update_job)


def quiet_db():
    jobq.db.get_job = lambda jid: {"id": jid, "status": "running"}
    jobq.db.update_job = lambda jid, **kw: None
    S.db.get_job = jobq.db.get_job
    S.db.update_job = jobq.db.update_job


def loud_db():
    jobq.db.get_job, jobq.db.update_job = _real_db
    S.db.get_job, S.db.update_job = _real_db


def make_job(shots, payload=None):
    return {"id": "qa-film", "kind": "film", "total": 0,
            "payload": payload or {"style": "日系动画", "duration": 10, "blocks": []},
            "shots": list(shots or [])}


def setup(calls, gen_boom=(), gen_sleep=0.0):
    """装桩：计调用、可指定某段失败。"""
    def gen(p, shots, i, ctx, n, sheets=None):
        calls["gen"].append(i)
        if gen_sleep:
            time.sleep(gen_sleep)
        if i in gen_boom:
            raise jobq.SegError("模拟失败", "fatal")
        return "/media/clips/qa%d.mp4" % i

    def stitch(p, shots):
        calls["stitch"].append([s.get("video") for s in shots])
        return {"id": "w-qa-1", "videos": ["/media/films/qa.mp4"]}

    P.gen_segment = gen
    P.stitch = stitch
    P.ensure_sheets = lambda p, missing, ctx: {}
    P.cast_of = lambda p, s: []
    P.characters_of = lambda p: []
    P.sheet_ok = lambda x: False
    P.storyboard_core = lambda *a, **kw: {"shots": [{"no": "01", "kind": "comic", "desc": "a"},
                                                    {"no": "02", "kind": "comic", "desc": "b"}],
                                         "characters": [], "scenes": [], "world": "山里"}
    P.concurrency = lambda: 2


def restore():
    for k, v in _real.items():
        setattr(P, k, v)


quiet_db()
try:
    print("\n[1] 整片出片：先排分镜 → 并发跑段 → 拼接 → 写 work_id")
    calls = {"gen": [], "stitch": []}
    job = make_job([])
    ctx = jobq.Ctx(job)
    setup(calls)
    t0 = time.time()
    P.run_film(job, ctx)
    wall = time.time() - t0
    ok("没分镜时会先排（拿到 2 段）", ctx.total == 2, ctx.total)
    ok("两段都出片", sorted(calls["gen"]) == [0, 1], calls["gen"])
    ok("拼接被调用且带着两段片子",
       len(calls["stitch"]) == 1 and all(calls["stitch"][0]), calls["stitch"])
    ok("完成计数推到 2", ctx._done == 2, ctx._done)
    ok("墙钟是并发的量级（两段同时跑）", wall < 0.2, "%.3fs" % wall)

    print("\n[2] 已有片子的段：标「沿用」，不再花钱")
    calls = {"gen": [], "stitch": []}
    shots = [{"no": "01", "kind": "comic", "video": "/media/clips/old0.mp4"},
             {"no": "02", "kind": "comic", "video": ""}]
    job = make_job(shots)
    ctx = jobq.Ctx(job)
    setup(calls)
    P.run_film(job, ctx)
    ok("只跑没片的那一段", calls["gen"] == [1], calls["gen"])
    ok("沿用段标成 keep", ctx.shots[0].get("state") == "keep", ctx.shots[0].get("state"))
    ok("沿用段的片子没被换掉",
       ctx.shots[0].get("video") == "/media/clips/old0.mp4", ctx.shots[0].get("video"))

    print("\n[3] 某段失败：不打断其余段，最后点名")
    calls = {"gen": [], "stitch": []}
    job = make_job([{"no": "01", "kind": "comic"}, {"no": "02", "kind": "comic"},
                    {"no": "03", "kind": "comic"}])
    ctx = jobq.Ctx(job)
    setup(calls, gen_boom=(1,))
    err = None
    try:
        P.run_film(job, ctx)
    except jobq.SegError as e:
        err = e
    ok("报错点名第 2 段", err is not None and "第 2 段" in err.msg, getattr(err, "msg", err))
    ok("其余两段照样出片", sorted(calls["gen"]) == [0, 1, 2], calls["gen"])
    ok("失败的那段没被拼接（拼接没发生）", calls["stitch"] == [], calls["stitch"])

    print("\n[4] 只拼接：不碰模型，只拼")
    calls = {"gen": [], "stitch": []}
    shots = [{"no": "01", "kind": "comic", "video": "/media/clips/a.mp4"},
             {"no": "02", "kind": "comic", "video": "/media/clips/b.mp4"}]
    job = make_job(shots)
    job["kind"] = "stitch"
    ctx = jobq.Ctx(job)
    setup(calls)
    P.run_stitch(job, ctx)
    ok("拼接调了一次", len(calls["stitch"]) == 1, calls["stitch"])
    ok("没有生成任何一段", calls["gen"] == [], calls["gen"])

    print("\n[5] 重出编排：单段文案不变、多段并发（和出片同一份 _produce）")
    calls = {"gen": [], "stitch": []}
    shots = [{"no": "01", "kind": "comic", "video": "/media/clips/a.mp4", "frame": "/media/frames/x.png"},
             {"no": "02", "kind": "comic", "video": "/media/clips/b.mp4", "frame": "/media/frames/y.png"}]
    job = make_job(shots, {"style": "日系动画", "indexes": [0, 1], "revised": 2})
    job["kind"] = "reseg"
    ctx = jobq.Ctx(job)
    setup(calls, gen_sleep=0.2)
    t0 = time.time()
    P.run_reseg(job, ctx)
    wall = time.time() - t0
    ok("两段都重出", sorted(calls["gen"]) == [0, 1], calls["gen"])
    ok("并发（墙钟 < 0.35s，串行要 0.4s）", wall < 0.35, "%.3fs" % wall)
    ok("重出会重画首帧（frame 被清空后由桩补）",
       ctx.shots[0].get("state") == "ok", ctx.shots[0].get("state"))
    ok("重出后 dirty 清掉", ctx.shots[1].get("dirty") is False, ctx.shots[1].get("dirty"))
    print("\n[6] 视频段：只拼不生（已经有片，就不再调模型）")
    calls = {"gen": [], "stitch": []}
    shots = [{"no": "01", "kind": "comic", "video": ""},
             {"no": "02", "kind": "video", "src": "/media/video/u.mp4",
              "video": "/media/video/u.mp4", "dur": 6}]
    job = make_job(shots)
    ctx = jobq.Ctx(job)
    setup(calls)
    P.run_film(job, ctx)
    ok("视频段不生成（只跑漫画段）", calls["gen"] == [0], calls["gen"])
    ok("视频段标成沿用", ctx.shots[1].get("state") == "keep", ctx.shots[1].get("state"))
    ok("视频段的片子还是用户那段",
       ctx.shots[1].get("video") == "/media/video/u.mp4", ctx.shots[1].get("video"))
    ok("拼接按顺序带着两段（视频原样进）",
       bool(calls["stitch"]) and calls["stitch"][0] == ["/media/clips/qa0.mp4", "/media/video/u.mp4"],
       calls["stitch"])

    print("\n[7] 分镜里新出现的视频段：自己带 video=src，不白花一次生成")
    calls = {"gen": [], "stitch": []}
    job = make_job([])
    ctx = jobq.Ctx(job)
    setup(calls)
    P.storyboard_core = lambda *a, **kw: {
        "shots": [{"no": "01", "kind": "comic", "desc": "a"},
                  {"no": "02", "kind": "video", "src": "/media/video/u.mp4", "dur": 6}],
        "characters": [], "scenes": [], "world": ""}
    P.run_film(job, ctx)
    ok("视频段一进来就带片", ctx.shots[1].get("video") == "/media/video/u.mp4",
       ctx.shots[1].get("video"))
    ok("只为漫画段调生成", calls["gen"] == [0], calls["gen"])
    ok("视频段不标脏、不排队", ctx.shots[1].get("state") == "keep",
       ctx.shots[1].get("state"))

    print("\n[8] 日记里后加的视频：段表里没有也要按原位置补回去（V2-123）")
    calls = {"gen": [], "stitch": []}
    shots = [{"no": "01", "kind": "comic", "video": "/media/clips/a.mp4"},
             {"no": "02", "kind": "photo", "video": "/media/clips/b.mp4",
              "src": "/media/photos/x.jpg"}]
    payload = {"style": "日系动画", "blocks": [
        {"type": "video", "src": "/media/videos/u.mp4", "dur": 3.1, "name": "我拍的"},
        {"type": "text", "value": "第一段"},
        {"type": "img", "src": "/media/photos/x.jpg"},
        {"type": "text", "value": "第二段"}]}
    job = make_job(shots, payload)
    job["kind"] = "stitch"
    ctx = jobq.Ctx(job)
    setup(calls)
    P.run_stitch(job, ctx)
    kinds = [s.get("kind") for s in ctx.shots]
    ok("拼接前把视频段补回段表", kinds == ["video", "comic", "photo"], kinds)
    ok("补进来的视频用视频自己的时长", ctx.shots[0].get("dur") == 3.1, ctx.shots[0].get("dur"))
    ok("视频确实进了拼接",
       bool(calls["stitch"]) and calls["stitch"][0][0] == "/media/videos/u.mp4",
       calls["stitch"][0] if calls["stitch"] else None)
    ok("段号按新顺序重排", [s.get("no") for s in ctx.shots] == ["01", "02", "03"],
       [s.get("no") for s in ctx.shots])
    # 再跑一次不能重复补（幂等）
    before = len(ctx.shots)
    P.run_stitch(job, ctx)
    ok("重复拼接不会把同一段视频补两遍", len(ctx.shots) == before, len(ctx.shots))


finally:
    restore()
    loud_db()

raise SystemExit(report())
