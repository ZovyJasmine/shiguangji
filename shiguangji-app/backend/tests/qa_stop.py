# -*- coding: utf-8 -*-
"""
走查：「停止制作」按钮
======================
出片/重出要一两分钟到十几分钟，以前没有任何地方能停 —— 只能干等或者刷新页面等。
这个脚本守住四件事（全程拦截接口，不打真模型、不花钱、不动真任务）：

  1. 有任务在跑时，创作页出现「停止制作」；没有任务时不出现；
  2. 点它只发一次 DELETE /api/queue/job/<id>；
  3. 停完按钮收回去，「创 作」重新可点，状态栏说清「已取消 · 做好的段都留着」；
  4. 页面上的任务列表（悬浮胶囊）跟着变成「已取消」。

跑法：./.venv/Scripts/python.exe tests/qa_stop.py
"""

# 脚本住在子目录里，但要 import backend 根的 server / jobq / db：
# 向上找到含 server.py 的那层塞进 sys.path，从任何目录运行都找得到。
import sys as _sys
from pathlib import Path as _Path
_root = _Path(__file__).resolve().parent
while not (_root / "server.py").exists() and _root != _root.parent:
    _root = _root.parent
_sys.path.insert(0, str(_root))
import datetime as dt
import json

from tests.harness import BASE, ok, run

TODAY = dt.date.today().strftime("%Y-%m-%d")
NOW = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def make_job(status="running", stage="并发重出中 · 已完成 1/6", progress=1):
    shots = []
    for i in range(6):
        done = i == 0
        shots.append({
            "no": "%02d" % (i + 1), "kind": "comic", "desc": "第 %d 段" % (i + 1),
            "caption": "第%d段" % (i + 1), "prompt": "", "frame": "",
            "video": "/media/clips/qa%d.mp4" % i if done else "",
            "state": "ok" if done else "run",
            "stateText": "✓ 已重新出片" if done else "正在画这一格的第一秒…",
            "dirty": False,
        })
    return {
        "id": "qa-stop-1", "kind": "reseg", "status": status, "stage": stage,
        "total": 6, "progress": progress, "created_at": NOW, "attempts": 0,
        "payload": {"date": TODAY, "index": 0, "indexes": [0, 1, 2, 3, 4, 5],
                    "revised": 1, "style": "日系动画"},
        "shots": shots, "work": None,
    }


def case_stop_flow(p, ctx):
    stats = {"deletes": [], "gets": 0}
    state = {"canceled": False}

    def job_now():
        if state["canceled"]:
            return make_job(status="canceled", stage="已取消 · 已出的段都留着", progress=1)
        return make_job()

    def route_jobs(route):
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps({"ok": True, "jobs": [job_now()],
                                       "active": 1 if not state["canceled"] else 0}))

    def route_job(route):
        req = route.request
        if req.method == "DELETE":
            stats["deletes"].append(req.url)
            state["canceled"] = True
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps({"ok": True, "job": job_now()}))
            return
        stats["gets"] += 1
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps({"ok": True, "job": job_now()}))

    # 顺序要紧：先登记 /api/queue/job/<id> 再接 /api/queue/jobs
    ctx.route("**/api/queue/job/*", route_job)
    ctx.route("**/api/queue/jobs*", route_jobs)

    pg = ctx.new_page()
    pg.goto(BASE, wait_until="load")
    pg.wait_for_timeout(2200)

    print("\n[1] 没进创作页时：进度在右下角胶囊上")
    ok("胶囊出现且写着做片中",
       pg.locator("#qPillBtn").count() == 1 and "做片中" in pg.locator("#qPillBtn").inner_text(),
       pg.locator("#qPillBtn").inner_text() if pg.locator("#qPillBtn").count() else "无胶囊")

    print("\n[2] 进创作页：出现「停止制作」")
    pg.locator("#qPillBtn").click()
    pg.wait_for_timeout(1200)
    ok("已经切到创作页", pg.locator("#view-create:not(.hidden)").count() == 1)
    ok("「停止制作」可见", pg.locator("#btnStop:not(.hidden)").count() == 1,
       pg.eval_on_selector("#btnStop", "el => el.className") if pg.locator("#btnStop").count() else "无按钮")
    ok("按钮文案是「停止制作」", pg.locator("#btnStop").inner_text().strip() == "停止制作",
       pg.locator("#btnStop").inner_text())
    ok("「创 作」此时是禁用态（避免重复排队）", pg.locator("#btnMake").is_disabled())

    print("\n[3] 点停止：只发一次 DELETE，立刻收尾")
    pg.locator("#btnStop").click()
    pg.wait_for_timeout(1400)
    ok("只发了一次 DELETE", len(stats["deletes"]) == 1, stats["deletes"])
    ok("DELETE 打的是这条任务的地址",
       bool(stats["deletes"]) and stats["deletes"][0].endswith("/api/queue/job/qa-stop-1"),
       stats["deletes"][:1])
    ok("状态栏说「已取消」",
       "已取消" in pg.locator("#createStatus").inner_text(),
       pg.locator("#createStatus").inner_text())
    ok("「停止制作」收回去了",
       pg.locator("#btnStop.hidden").count() == 1,
       pg.eval_on_selector("#btnStop", "el => el.className"))
    ok("「创 作」重新可点", not pg.locator("#btnMake").is_disabled(),
       pg.locator("#btnMake").is_disabled())

    print("\n[4] 离开创作页：不再是「做片中」，改说已取消")
    pg.locator("nav a[data-view='home']").click()
    pg.wait_for_timeout(900)
    ok("胶囊变成「已取消」",
       pg.locator("#qPillBtn").count() == 1 and "已取消" in pg.locator("#qPillBtn").inner_text(),
       pg.locator("#qPillBtn").inner_text() if pg.locator("#qPillBtn").count() else "无胶囊")
    ok("创作页里停止按钮仍是隐藏的",
       pg.locator("#btnStop.hidden").count() == 1)

    shots = _root.parent / ".shots"
    shots.mkdir(parents=True, exist_ok=True)
    pg.screenshot(path=str(shots / "stop-button-1440.png"))
    pg.close()


CASES = {"stop_flow": case_stop_flow}

if __name__ == "__main__":
    raise SystemExit(run(CASES, viewport=(1440, 900)))
