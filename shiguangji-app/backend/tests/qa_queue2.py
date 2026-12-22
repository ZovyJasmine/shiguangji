# -*- coding: utf-8 -*-
"""
走查：队列与创作页的三处「对不上」
==================================
2026-12-03 用户报的三个 bug，这里是它们的守门人（全程打桩，0 元、不调模型）：

  1. 有一条任务在做时，重新写日记想再做一条，打开创作页却是上一条的制作界面
     —— 别的日子的任务只该出现在胶囊/队列里，不许锁住这一页。
  2. 「重出片段」做完没有作品，队列里只有「移除记录」，回不到创作页
     —— 现在得有「去创作页」，而且回去要落在「改这一版」，不能是「创 作」。
  3. 幻灯片不进队列，队列里看不到它
     —— 现在和「动起来」同一条队列，卡片上标清是哪一种片子。

跑法：./.venv/Scripts/python.exe tests/qa_queue2.py
"""

import sys as _sys
from pathlib import Path as _Path

_root = _Path(__file__).resolve().parent
while not (_root / "server.py").exists() and _root != _root.parent:
    _root = _root.parent
_sys.path.insert(0, str(_root))

import datetime as dt
import json

from tests.harness import BASE, ok, run, past_day

TODAY = dt.date.today().strftime("%Y-%m-%d")
YESTERDAY = past_day(1)
NOW = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

# 今天这篇日记：两段文字 + 一张照片（AI 模式要看得到照片）
PHOTO = "/media/photos/qa_today.jpg"
BLOCKS = [
    {"type": "text", "value": "今天重新写了一遍日记，想做一条新的片子。"},
    {"type": "img", "src": PHOTO, "name": "窗边"},
    {"type": "text", "value": "顺便看看上一条还在跑的时候，这一页会不会被它占住。"},
]
# 出片载荷里带的 blocks（与日记同形，指纹才对得上：img 的 name 也参与指纹）
JOB_BLOCKS = [{"type": b["type"], "value": b.get("value", ""),
               "src": b.get("src", ""), "name": b.get("name", "")} for b in BLOCKS]


def shot(i, video=""):
    return {
        "no": "%02d" % (i + 1), "kind": "comic", "desc": "第 %d 段" % (i + 1),
        "caption": "第%d段" % (i + 1), "prompt": "", "frame": "",
        "video": video, "state": "ok" if video else "run",
        "stateText": "✓ 已出片" if video else "正在画这一格的第一秒…",
        "dirty": False,
    }


def job(jid, *, kind="film", status="running", date=TODAY, work_id="",
        blocks=None, style="日系动画", from_id="", ver=1, total=None, progress=0,
        stage="", shots=None):
    if kind == "slide":
        shots = []
        total = total if total is not None else 7
    elif shots is None:
        shots = [shot(i, "/media/clips/qa%d.mp4" % i if i < 2 else "") for i in range(6)]
        total = total if total is not None else 6
        progress = progress or 2
    return {
        "id": jid, "kind": kind, "status": status,
        "stage": stage or {
            "queued": "排队中", "running": "并发出片中 · 已完成 2/6",
            "done": "好了", "failed": "第 3 段没出来",
            "canceled": "已取消 · 已出的段都留着"}.get(status, ""),
        "total": total, "progress": progress, "attempts": 0,
        "payload": {
            "date": date, "style": style, "light": "", "duration": 15,
            "index": 0, "indexes": [0], "from": from_id, "ver": ver,
            "blocks": JOB_BLOCKS if blocks is None else blocks,
        },
        "shots": shots, "work_id": work_id, "video_url": "", "error": "",
        "created_at": NOW, "updated_at": NOW,
    }


def stub_all(ctx, jobs, works=None):
    """一套最小后端：日记、作品、队列。所有写操作只记不发。"""
    state = {"jobs": list(jobs), "works": list(works or []),
             "stops": [], "retries": [], "records": [], "enqueues": []}

    def reply(route, body, status=200):
        route.fulfill(status=status, content_type="application/json",
                      body=json.dumps(body, ensure_ascii=False))

    def handle(route):
        u, m = route.request.url, route.request.method
        if "/api/data" in u:
            return reply(route, {"ok": True,
                                 "diaries": {TODAY: {"blocks": BLOCKS, "mood": "平静"}},
                                 "works": state["works"],
                                 "stats": {"diaries": 1, "works": len(state["works"])}})
        if "/api/queue/jobs" in u:
            live = [j for j in state["jobs"] if j["status"] in ("queued", "running")]
            return reply(route, {"ok": True, "jobs": state["jobs"], "active": len(live)})
        if "/api/queue/job/" in u:
            jid = u.split("/api/queue/job/")[1].split("/")[0].split("?")[0]
            j = next((x for x in state["jobs"] if x["id"] == jid), None)
            if m == "DELETE" and u.endswith("/record"):
                state["records"].append(jid)
                state["jobs"] = [x for x in state["jobs"] if x["id"] != jid]
                return reply(route, {"ok": True, "deleted": jid})
            if m == "DELETE":
                state["stops"].append(jid)
                if j:
                    j["status"] = "canceled"
                    j["stage"] = ("已取消 · 没存进作品，重新点一次「创 作」就行"
                                  if j["kind"] == "slide" else "已取消 · 已出的段都留着")
                return reply(route, {"ok": True, "job": j})
            if m == "POST" and u.endswith("/retry"):
                state["retries"].append(jid)
                if j:
                    j["status"] = "queued"
                return reply(route, {"ok": True, "job": j})
            return reply(route, {"ok": bool(j), "job": j}, 200 if j else 404)
        if "/api/queue/enqueue" in u:
            body = json.loads(route.request.post_data or "{}")
            state["enqueues"].append(body)
            new = job("qa-new", kind=body.get("kind") or "film", status="queued",
                      date=body.get("date") or TODAY, progress=0, stage="排队中")
            state["jobs"].append(new)
            return reply(route, {"ok": True, "reused": False, "job": new})
        if "/api/diary/" in u or "/api/works" in u:
            return reply(route, {"ok": True})
        if "/api/check" in u:
            # 页面启动自检：这里给假结果，绝不真探模型
            return reply(route, {"chat": "ok", "video": "auth-ok"})
        if "/api/health" in u:
            return reply(route, {"ok": True, "key_ready": True})
        return reply(route, {"ok": True})

    ctx.route("**/api/**", handle)
    return state


def goto(pg, path="/"):
    pg.goto(BASE + path, wait_until="load")
    pg.wait_for_timeout(2400)


# ---------------------------------------------------------------- 用例
def case_other_day_not_locked(p, ctx):
    """有任务在做（昨天的），今天重新写日记 → 创作页必须是一张干净的页。"""
    stub_all(ctx, [job("qa-yesterday", status="running", date=YESTERDAY)])
    pg = ctx.new_page()
    goto(pg)

    # 先切成「让照片动起来」：用户报的就是这个模式（模式选择在首页）
    pg.locator("#modeRow .mode[data-mode='ai']").click()
    pg.wait_for_timeout(400)
    pg.locator("#btnCreate").click()          # 进入创作（今天这篇有字，能进）
    pg.wait_for_timeout(800)
    ok("进得去创作页", pg.locator("#view-create:not(.hidden)").count() == 1)
    ok("是「动起来」那一版创作页",
       pg.locator("#shotList:not(.hidden)").count() == 1,
       pg.locator("#shotList").get_attribute("class"))

    ok("创作按钮没被别的日子的任务锁住",
       "创 作" in pg.locator("#btnMake").inner_text(),
       pg.locator("#btnMake").inner_text())
    ok("创作按钮是可点的", not pg.locator("#btnMake").is_disabled())
    ok("这一页不显示「停止制作」（那停的是别人的任务）",
       pg.locator("#btnStop.hidden").count() == 1,
       pg.eval_on_selector("#btnStop", "el => el.className"))
    st = pg.locator("#createStatus").inner_text()
    ok("状态栏不是上一条任务的进度", "并发出片中" not in st and "做片中" not in st, st)
    ok("昨天那条仍在队列里（导航角标还在）",
       pg.locator("#worksBadge:not(.hidden)").count() == 1,
       pg.eval_on_selector("#worksBadge", "el => el.className"))

    pg.close()


def case_same_day_keeps_progress(p, ctx):
    """同一天、日记没改：接上进度并锁住按钮 —— 原来定好的交互，不能被改坏。"""
    stub_all(ctx, [job("qa-today", status="running", date=TODAY)])
    pg = ctx.new_page()
    goto(pg)

    pg.locator("#modeRow .mode[data-mode='ai']").click()
    pg.wait_for_timeout(400)
    pg.locator("#btnCreate").click()
    pg.wait_for_timeout(2200)

    ok("同一天的任务：按钮变成「做片中」",
       "做片中" in pg.locator("#btnMake").inner_text(),
       pg.locator("#btnMake").inner_text())
    ok("同一天的任务：按钮锁着", pg.locator("#btnMake").is_disabled())
    ok("同一天的任务：这一页有「停止制作」",
       pg.locator("#btnStop:not(.hidden)").count() == 1)
    ok("分镜卡片来自这条任务（6 段）",
       pg.locator("#shotList .shot").count() == 6,
       pg.locator("#shotList .shot").count())

    pg.close()


def case_reseg_back_to_create(p, ctx):
    """重出片段做完：队列里要有「去创作页」，回去落在「改这一版」。"""
    works = [{"id": "w-qa", "date": TODAY, "mode": "ai", "dur": 30, "shots": 2,
              "videos": ["/media/films/qa.mp4"], "ver": 1,
              "segs": [shot(0, "/media/clips/qa0.mp4"), shot(1, "/media/clips/qa1.mp4")],
              "snapDiary": [], "snapPhotos": []}]
    reseg = job("qa-reseg", kind="reseg", status="done", work_id="",
                from_id="w-qa", ver=2,
                shots=[shot(i, "/media/clips/qa%d.mp4" % i) for i in range(2)],
                total=2, progress=2, stage="好了")
    stub_all(ctx, [reseg], works)
    pg = ctx.new_page()
    goto(pg, "/#/queue")

    card = pg.locator("#queueHistory .queue-hcard[data-id='qa-reseg']")
    ok("重出任务在最近任务里", card.count() == 1)
    ok("重出任务做完后有「去创作页」",
       card.locator("[data-qact='create']").count() == 1,
       card.inner_text()[:100].replace("\n", " | "))
    ok("重出任务不该有「看成片」（它没出作品）",
       card.locator("[data-qact='open']").count() == 0)

    card.locator("[data-qact='create']").click()
    pg.wait_for_timeout(1800)

    ok("点「去创作页」回到了创作页",
       pg.locator("#view-create:not(.hidden)").count() == 1,
       pg.locator("#view-create").get_attribute("class"))
    ok("分镜卡片接上了这条任务的 2 段",
       pg.locator("#shotList .shot").count() == 2,
       pg.locator("#shotList .shot").count())
    btn = pg.locator("#btnMake").inner_text()
    ok("按钮是「拼成新的」，不是「创 作」（否则一点就整条重排扣费）",
       "拼成新的" in btn, btn)
    ok("编辑条说明正在改第 2 版",
       "第 2 版" in pg.locator("#editBarText").inner_text(),
       pg.locator("#editBarText").inner_text())

    pg.close()


def case_slide_in_queue(p, ctx):
    """幻灯片和动起来在同一条队列里，卡片上标清是哪一种。"""
    state = stub_all(ctx, [
        job("qa-film", status="running", date=TODAY, stage="并发出片中 · 已完成 2/6"),
        job("qa-slide", kind="slide", status="running", date=TODAY,
            total=7, progress=3, stage="正在合成幻灯片 · 第 4/7 屏"),
    ])
    pg = ctx.new_page()
    goto(pg, "/#/queue")

    ok("两条任务都在队列里", pg.locator(".queue-card").count() == 2,
       pg.locator(".queue-card").count())
    kinds = pg.locator(".queue-card .queue-type").all_inner_texts()
    ok("卡片标出了成片方式（动起来 / 幻灯片）",
       sorted(kinds) == sorted(["动起来", "幻灯片"]), kinds)
    sub = pg.locator("#queueSub").inner_text()
    ok("抬头写清各做了几条", "动起来 1" in sub and "幻灯片 1" in sub, sub)

    slide = pg.locator(".queue-card[data-id='qa-slide']")
    ok("幻灯片卡片按「屏」报进度", "3/7" in slide.inner_text() and "屏" in slide.inner_text(),
       slide.inner_text()[:120].replace("\n", " | "))
    ok("幻灯片卡片没有分段缩略图", slide.locator(".queue-seg").count() == 0)
    ok("幻灯片也能停止", slide.locator("[data-qact='stop']").count() == 1)

    pg.screenshot(path=str(_root.parent / ".shots" / "queue-mixed-1440.png"))
    pg.set_viewport_size({"width": 430, "height": 920})
    pg.wait_for_timeout(400)
    pg.screenshot(path=str(_root.parent / ".shots" / "queue-mixed-430.png"))

    slide.locator("[data-qact='stop']").click()
    pg.wait_for_timeout(1400)
    ok("停止幻灯片只发一次 DELETE", len(state["stops"]) == 1, state["stops"])
    ok("停止后落到最近任务并标「已停止」",
       "已停止" in pg.locator("#queueHistory").inner_text(),
       pg.locator("#queueHistory").inner_text()[:100].replace("\n", " | "))

    pg.close()


def case_slide_enqueue(p, ctx):
    """幻灯片点「创 作」：走的是队列（kind=slide），不是页面里干等。"""
    state = stub_all(ctx, [])
    pg = ctx.new_page()
    goto(pg)

    pg.locator("#btnCreate").click()          # 默认就是幻灯片模式
    pg.wait_for_timeout(600)
    ok("默认在幻灯片模式",
       pg.locator("#modeRow .mode[data-mode='slide'].on").count() == 1)

    pg.locator("#btnMake").click()
    pg.wait_for_timeout(1200)

    ok("入队了一次", len(state["enqueues"]) == 1, state["enqueues"])
    body = state["enqueues"][0] if state["enqueues"] else {}
    ok("任务类型是 slide（和动起来同一条队列）", body.get("kind") == "slide",
       body.get("kind"))
    ok("带上了这一天的日记块", bool(body.get("blocks")), len(body.get("blocks") or []))
    ok("带上日期，队列卡片才标得出是哪一天", body.get("date") == TODAY, body.get("date"))
    ok("按钮变成「合成中」", "合成中" in pg.locator("#btnMake").inner_text(),
       pg.locator("#btnMake").inner_text())
    ok("幻灯片也有了「停止制作」",
       pg.locator("#btnStop:not(.hidden)").count() == 1,
       pg.eval_on_selector("#btnStop", "el => el.className"))

    pg.close()


CASES = {
    "other_day": case_other_day_not_locked,
    "same_day": case_same_day_keeps_progress,
    "reseg_back": case_reseg_back_to_create,
    "slide_queue": case_slide_in_queue,
    "slide_enqueue": case_slide_enqueue,
}

if __name__ == "__main__":
    raise SystemExit(run(CASES, viewport=(1440, 1000)))
