# -*- coding: utf-8 -*-
"""
走查：制作队列页
================
用户要「在页面上看到正在做的视频，能停止、能增删队列」。
这里守住五件事（全程拦截队列接口，不碰真任务、不花钱）：

  1. 导航有「制作队列」，进去是独立页，空队列有明确空态；
  2. 正在做 / 排队中分开显示，运行中的任务有进度、分段缩略图和「停止制作」；
  3. 点停止只发一次 DELETE，任务变成「已停止」并落到最近任务；
  4. 失败/停止的任务能「重试」重新排队，已结束任务能「移除记录」；
  5. 完成的任务能「看成片」，地址 #/queue 刷新后仍在队列页。

跑法：./.venv/Scripts/python.exe tests/qa_queue.py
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


def shot(i, state="ok", video=""):
    return {
        "no": "%02d" % (i + 1), "kind": "comic", "desc": "第 %d 段" % (i + 1),
        "caption": "第%d段" % (i + 1), "prompt": "", "frame": "",
        "video": video, "state": state,
        "stateText": "✓ 已出片" if state == "ok" else "正在画这一格的第一秒…",
        "dirty": False,
    }


def make_job(jid, status="running", kind="film", work_id="", error=""):
    if kind == "stitch":
        shots, total, progress = [], 0, (1 if status == "done" else 0)
    else:
        shots = [shot(i, "ok" if i < 2 else "run",
                      "/media/clips/qa%d.mp4" % i if i < 2 else "") for i in range(6)]
        total = 6
        progress = 2 if status in ("running", "done") else 0
    return {
        "id": jid, "kind": kind, "status": status,
        "stage": {"queued": "排队中", "running": "并发出片中 · 已完成 2/6",
                  "done": "好了", "failed": "第 3 段没出来",
                  "canceled": "已取消 · 已出的段都留着"}.get(status, ""),
        "total": total, "progress": progress, "attempts": 0,
        "payload": {"date": TODAY, "style": "日系动画", "index": 0, "indexes": [0]},
        "shots": shots, "work_id": work_id, "error": error,
        "created_at": NOW, "updated_at": NOW,
    }


def queue_routes(ctx, state, stats):
    """一套假队列：列表 + 单条 + 停止 + 重试 + 删记录，都在内存里改。"""

    def find(jid):
        return next((j for j in state["jobs"] if j["id"] == jid), None)

    def route_list(route):
        jobs = state["jobs"]
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps({"ok": True, "jobs": jobs,
                                       "active": len([j for j in jobs if j["status"] in ("queued", "running")])}))

    def route_one(route):
        req = route.request
        url = req.url
        jid = url.split("/api/queue/job/")[1].split("/")[0].split("?")[0]
        if req.method == "DELETE" and url.endswith("/record"):
            stats["records"].append(jid)
            j = find(jid)
            if j and j["status"] in ("queued", "running"):
                route.fulfill(status=409, content_type="application/json",
                              body=json.dumps({"ok": False, "detail": "这一条还在做，先停止再删记录"}))
                return
            state["jobs"] = [x for x in state["jobs"] if x["id"] != jid]
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps({"ok": True, "deleted": jid}))
            return
        if req.method == "DELETE":
            stats["stops"].append(jid)
            j = find(jid)
            if j:
                j["status"] = "canceled"
                j["stage"] = "已取消 · 已出的段都留着"
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps({"ok": True, "job": j}))
            return
        if req.method == "POST" and url.endswith("/retry"):
            stats["retries"].append(jid)
            j = find(jid)
            if j:
                j["status"] = "queued"
                j["stage"] = "已重新排队 · 只补没出来的段"
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps({"ok": True, "job": j}))
            return
        j = find(jid)
        route.fulfill(status=200 if j else 404, content_type="application/json",
                      body=json.dumps({"ok": bool(j), "job": j}))

    # 用 ** 兜住 /retry、/record 这类多一层路径；只用 job/* 匹配不到它们。
    ctx.route("**/api/queue/job/**", route_one)
    ctx.route("**/api/queue/jobs*", route_list)


def goto_queue(pg):
    pg.goto(BASE + "/#/queue", wait_until="load")
    pg.wait_for_timeout(2300)


def case_empty(p, ctx):
    state = {"jobs": []}
    stats = {"stops": [], "retries": [], "records": []}
    queue_routes(ctx, state, stats)
    pg = ctx.new_page()
    goto_queue(pg)

    ok("制作队列是独立视图", pg.locator("#view-queue:not(.hidden)").count() == 1)
    ok("导航「制作队列」高亮",
       pg.locator("nav a[data-view='queue'].active").count() == 1)
    ok("地址栏是 #/queue", pg.evaluate("location.hash") == "#/queue",
       pg.evaluate("location.hash"))
    ok("空队列有明确空态", "现在没有在做的片子" in pg.locator("#queueActive").inner_text(),
       pg.locator("#queueActive").inner_text()[:60])
    ok("空队列时导航角标隐藏", pg.locator("#queueBadge.hidden").count() == 1,
       pg.eval_on_selector("#queueBadge", "el => el.className"))

    pg.close()


def case_active_and_stop(p, ctx):
    state = {"jobs": [make_job("qa-run", "running"), make_job("qa-wait", "queued")]}
    stats = {"stops": [], "retries": [], "records": []}
    queue_routes(ctx, state, stats)
    pg = ctx.new_page()
    goto_queue(pg)

    ok("运行中 + 排队中各一张卡", pg.locator(".queue-card").count() == 2,
       pg.locator(".queue-card").count())
    ok("运行中的卡写着「正在制作」",
       "正在制作" in pg.locator(".queue-card").nth(0).inner_text(),
       pg.locator(".queue-card").nth(0).inner_text()[:80])
    ok("有分段缩略图（已出的段）",
       pg.locator(".queue-card").nth(0).locator(".queue-seg video").count() == 2,
       pg.locator(".queue-card").nth(0).locator(".queue-seg video").count())
    ok("有进度条和 2/6 段",
       "2/6" in pg.locator(".queue-card").nth(0).inner_text(),
       pg.locator(".queue-card").nth(0).inner_text()[:120])
    ok("导航角标显示 2", pg.locator("#queueBadge").inner_text() == "2",
       pg.locator("#queueBadge").inner_text())

    pg.locator(".queue-card").nth(0).locator("[data-qact='stop']").click()
    pg.wait_for_timeout(1400)

    ok("停止只发一次 DELETE", len(stats["stops"]) == 1, stats["stops"])
    ok("DELETE 打的是这一条", bool(stats["stops"]) and stats["stops"][0] == "qa-run",
       stats["stops"][:1])
    ok("运行中的卡从「正在做」消失，只剩排队那张",
       pg.locator(".queue-card").count() == 1,
       pg.locator(".queue-card").count())
    ok("停止的任务落到最近任务并标「已停止」",
       "已停止" in pg.locator("#queueHistory").inner_text(),
       pg.locator("#queueHistory").inner_text()[:100])
    ok("停止后有「重试」和「移除记录」",
       pg.locator("#queueHistory [data-qact='retry']").count() == 1
       and pg.locator("#queueHistory [data-qact='remove']").count() == 1)
    ok("角标跟着变成 1", pg.locator("#queueBadge").inner_text() == "1",
       pg.locator("#queueBadge").inner_text())

    shots = _root.parent / ".shots"
    shots.mkdir(parents=True, exist_ok=True)
    pg.screenshot(path=str(shots / "queue-page-1440.png"))
    pg.set_viewport_size({"width": 430, "height": 920})
    pg.wait_for_timeout(500)
    pg.screenshot(path=str(shots / "queue-page-430.png"))
    pg.close()


def case_history_actions(p, ctx):
    state = {"jobs": [
        make_job("qa-done", "done", work_id="w-qa-done"),
        make_job("qa-fail", "failed", error="内容审核没通过"),
        make_job("qa-cancel", "canceled"),
    ]}
    stats = {"stops": [], "retries": [], "records": []}
    queue_routes(ctx, state, stats)
    pg = ctx.new_page()
    goto_queue(pg)

    ok("最近任务三条都在", pg.locator(".queue-hcard").count() == 3,
       pg.locator(".queue-hcard").count())
    ok("完成的任务有「看成片」",
       pg.locator("#queueHistory [data-qact='open']").count() == 1)
    ok("失败的任务有「重试」",
       pg.locator("#queueHistory .queue-hcard[data-id='qa-fail'] [data-qact='retry']").count() == 1,
       pg.locator("#queueHistory .queue-hcard[data-id='qa-fail']").inner_text()[:80])
    ok("每条已结束任务都能「移除记录」",
       pg.locator("#queueHistory [data-qact='remove']").count() == 3,
       pg.locator("#queueHistory [data-qact='remove']").count())

    # 先移除已停止记录：确认后 DELETE /record
    pg.locator("#queueHistory .queue-hcard[data-id='qa-cancel'] [data-qact='remove']").click()
    pg.wait_for_timeout(300)
    ok("移除前有确认框", pg.locator("#enAskMask").count() == 1)
    pg.locator("#enAskMask [data-act='ok']").click()
    pg.wait_for_timeout(1200)
    ok("移除记录只发一次 DELETE /record", len(stats["records"]) == 1, stats["records"])
    ok("记录从最近任务消失", pg.locator(".queue-hcard").count() == 2,
       pg.locator(".queue-hcard").count())

    # 再重试失败任务：POST /retry，回到正在做
    pg.locator("#queueHistory .queue-hcard[data-id='qa-fail'] [data-qact='retry']").click()
    pg.wait_for_timeout(1300)
    ok("重试只发一次 POST /retry", len(stats["retries"]) == 1, stats["retries"])
    ok("重试后变成排队中", "排队中" in pg.locator("#queueActive").inner_text(),
       pg.locator("#queueActive").inner_text()[:80])

    # 看成片：这条不在本地作品列表 -> 回作品列表，不假装打开
    pg.locator("#queueHistory [data-qact='open']").first.click()
    pg.wait_for_timeout(700)
    ok("点「看成片」会落到我的作品页", pg.locator("#view-works:not(.hidden)").count() == 1,
       pg.locator("#view-works").get_attribute("class"))

    pg.close()


CASES = {
    "empty": case_empty,
    "active_stop": case_active_and_stop,
    "history_actions": case_history_actions,
}

if __name__ == "__main__":
    raise SystemExit(run(CASES, viewport=(1440, 1000)))
