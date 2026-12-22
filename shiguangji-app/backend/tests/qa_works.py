"""我的作品 / 播放页 / 分享 的用户视角走查（全部打桩，¥0）。

    ./.venv/Scripts/python.exe tests/qa_works.py             # 全部
    ./.venv/Scripts/python.exe tests/qa_works.py works_list  # 指定几组

约定（沿用 qa_home.py / qa_creation.py）：
- 所有 /api 都被 route 截住，`/api/data` 也自己给；PUT /api/works 只写进内存，
  **不会碰真库**。
- 片子用 media/clips 里体积最小的真实 mp4 喂给 `**/media/qa/**`，
  这样 <video> 真能解码，才测得出「片子打不开」和「正常播放」的区别。
- 等待一律 pg.wait_for_timeout：Playwright 同步 API 在 time.sleep 期间不派发事件（V2-66）。
- 断言看界面结果（文字 / 几何 / 实际发出的请求体），不看内部变量。
"""

# 脚本住在子目录里，但要 import backend 根的 server / jobq / db：
# 向上找到含 server.py 的那层塞进 sys.path，从任何目录运行都找得到。
import sys as _sys
from pathlib import Path as _Path
_root = _Path(__file__).resolve().parent
while not (_root / "server.py").exists() and _root != _root.parent:
    _root = _root.parent
_sys.path.insert(0, str(_root))
import json
import sys
import traceback
from datetime import date, timedelta
from pathlib import Path

from playwright.sync_api import sync_playwright

from tests.harness import BASE, COOKIE, ok, run   # 走查骨架：浏览器/cookie/记账/收尾


TODAY = date.today()
D1 = D2 = D3 = D5 = ""
WORKS = []
CLIP = b""
PNG = b""


def refresh_dates():
    """每组都按「此刻」重算日期，跨午夜不假失败（V2-49 同族）。"""
    global TODAY, D1, D2, D3, D5, WORKS
    t = date.today()
    TODAY = t
    D1 = (t - timedelta(days=1)).isoformat()      # 有字有照片 → 正常作品
    D2 = (t - timedelta(days=3)).isoformat()      # 有字有照片 → 旧版逐镜
    D3 = (t - timedelta(days=6)).isoformat()      # 没有日记 → 「原日记已删除」
    D5 = (t - timedelta(days=2)).isoformat()      # 幻灯片
    WORKS = build_works()


def day_num(k):
    return int(k.split("-")[2])


def seg(no, kind, name, desc, caption, src=""):
    s = {"no": no, "kind": kind, "name": name, "time": "08:00",
         "desc": desc, "caption": caption, "prompt": "p", "dur": 5,
         "cast": [], "scene": ""}
    if src:
        s["src"] = src
    return s


def build_works():
    segs = [
        seg("01", "comic", "出发", "清晨在路边小摊挑登山杖。", "清晨出发"),
        seg("02", "comic", "路上", "大巴行驶在山间公路上。", "车窗外全是山"),
        seg("03", "photo", "山顶", "", "", "/media/qa/p1.png"),
        # 用户自己拍的现场：成片里真的用到了（2026-12-02 起作品页要把它列出来）
        seg("04", "video", "缆车", "", "", "/media/qa/u1.mp4"),
    ]
    return [
        {   # 正常：AI 拼成 1 条，带快照与逐段明细
            "id": "w-ai-1", "day": day_num(D1), "date": D1, "mode": "ai",
            "style": "日系动画", "light": "暖光日常", "dur": 15, "mood": "开心",
            "at": "11月29日 21:10", "shots": 3, "ver": 2,
            "videos": ["/media/qa/clip1.mp4"], "segs": segs,
            "snapDiary": ["早上七点出门，天还没亮透。", "山顶的风很大，但很值得。"],
            "snapPhotos": [{"src": "/media/qa/p1.png", "name": "山顶合影"}],
        },
        {   # 老作品：没有逐段明细、3 条旧版逐镜、风格名已下线（吉卜力）
            "id": "w-ai-old", "day": day_num(D2), "date": D2, "mode": "ai",
            "style": "吉卜力", "dur": 15, "mood": "平静",
            "at": "11月26日 09:02", "shots": 3, "ver": 1,
            "videos": ["/media/qa/clip1.mp4", "/media/qa/clip2.mp4", "/media/qa/clip3.mp4"],
            "snapDiary": ["三天前下雨，在家煮了面。"],
            "snapPhotos": [{"src": "/media/qa/p1.png", "name": "窗外的雨"},
                           {"src": "/media/qa/p2.png", "name": "面"}],
        },
        {   # 幻灯片
            "id": "w-slide", "day": day_num(D5), "date": D5, "mode": "slide",
            "style": "", "dur": 9, "mood": "", "at": "11月28日 22:40",
            "shots": 6, "ver": 1, "videos": ["/media/qa/clip1.mp4"],
            "snapDiary": ["这一篇只在照片里。"], "snapPhotos": [],
            # 幻灯片没有段表：用到的视频存在 assets.clips（出片时写进去的那一份）
            "assets": {"clips": [{"kind": "video", "src": "/media/qa/vid_slide.mp4",
                                  "dur": 4, "name": "路上拍的"}]},
        },
        {   # 未出片 + 原日记已删除
            "id": "w-novideo", "day": day_num(D3), "date": D3, "mode": "ai",
            "style": "3D卡通", "dur": 0, "mood": "", "at": "11月24日 08:00",
            "shots": 3, "ver": 1, "videos": [],
            "snapDiary": ["出片失败那天写的字。"], "snapPhotos": [],
        },
    ]


def load_assets():
    global CLIP, PNG
    root = _root.parent        # _root = backend；上一层才是 media/ 所在的 app 根
    clips = sorted((root / "media" / "clips").glob("*.mp4"),
                   key=lambda p: p.stat().st_size)
    if clips:
        CLIP = clips[0].read_bytes()
    pngs = sorted((root / "media" / "sheets").glob("*.png"),
                  key=lambda p: p.stat().st_size)
    if pngs:
        PNG = pngs[0].read_bytes()


def md(k):
    d = date.fromisoformat(k)
    return "%d月%d日" % (d.month, d.day)


class Stub:
    """后端在内存里：PUT /api/works 之后 /api/data 也读得到（测「刷新还在」）。"""

    def __init__(self, works=None, stats=None, gc_fail=False):
        self.works = json.loads(json.dumps(WORKS if works is None else works))
        self.gc_fail = gc_fail
        self.stats = stats if stats is not None else {
            "ok": True, "total_mb": 120.5, "files": 9,
            "orphan_mb": 0, "orphans": 0, "reclaim_mb": 0, "trash_mb": 0}
        self.puts = []          # 每次 PUT 的 works 整表
        self.calls = []         # (method, path)
        self.gc_called = 0
        self.diaries_all = self.diaries()   # 日记也会被 PUT（测快照不被改写）
        self.deletes = []

    def handle(self, route):
        u, m = route.request.url, route.request.method
        path = u.split("8000")[-1].split("?")[0]
        self.calls.append((m, path))
        try:
            if "/api/health" in u or "/api/check" in u:
                return route.fulfill(status=200, content_type="application/json",
                                     body='{"ok":true,"key_ready":true,"chat":"ok","video":"ok"}')
            if "/api/data" in u:
                return route.fulfill(status=200, content_type="application/json", body=json.dumps({
                    "ok": True, "diaries": self.diaries_all, "works": self.works,
                    "stats": {"diaries": len(self.diaries_all), "works": len(self.works)}},
                    ensure_ascii=False))
            if m in ("PUT", "DELETE") and "/api/diary/" in u:
                day = u.split("/api/diary/")[1].split("?")[0]
                if m == "DELETE":
                    self.deletes.append(day)
                    self.diaries_all.pop(day, None)
                else:
                    body = json.loads(route.request.post_data or "{}")
                    self.puts.append((day, body))
                    if body.get("blocks") or body.get("mood"):
                        self.diaries_all[day] = body
                    else:
                        self.diaries_all.pop(day, None)
                return route.fulfill(status=200, content_type="application/json",
                                     body='{"ok":true}')
            if "/api/works" in u and m in ("PUT", "POST"):
                body = json.loads(route.request.post_data or "{}")
                self.puts.append(body.get("works") or [])
                self.works = body.get("works") or []
                return route.fulfill(status=200, content_type="application/json",
                                     body='{"ok":true}')
            if "/api/works" in u:
                return route.fulfill(status=200, content_type="application/json",
                                     body=json.dumps({"ok": True, "works": self.works},
                                                     ensure_ascii=False))
            if "/api/media/stats" in u:
                return route.fulfill(status=200, content_type="application/json",
                                     body=json.dumps(self.stats, ensure_ascii=False))
            if "/api/media/gc" in u:
                self.gc_called += 1
                if self.gc_fail:
                    return route.fulfill(status=500, content_type="application/json",
                                         body='{"ok":false,"error":"回收站不可写"}')
                # 收完就没有可回收的了：按钮该自己消失
                self.stats = dict(self.stats, reclaim_mb=0, total_mb=115.3)
                return route.fulfill(status=200, content_type="application/json",
                                     body='{"ok":true,"count":3,"freed_mb":5.2}')
            if "/api/queue" in u:
                return route.fulfill(status=200, content_type="application/json",
                                     body='{"ok":true,"jobs":[]}')
            return route.fulfill(status=200, content_type="application/json", body='{"ok":true}')
        except Exception:
            traceback.print_exc()
            return route.fulfill(status=200, content_type="application/json", body='{"ok":true}')

    def diaries(self):
        return {
            D1: {"blocks": [{"type": "text", "value": "早上七点出门，天还没亮透。"},
                            {"type": "audio", "id": "a1", "src": "/media/qa/a1.mp3",
                             "dur": 4.2, "name": "口述一段"}], "mood": "开心"},
            D2: {"blocks": [{"type": "text", "value": "三天前下雨，在家煮了面。"}], "mood": "平静"},
            D5: {"blocks": [{"type": "text", "value": "这一篇只在照片里。"}], "mood": ""},
        }


def serve_media(route):
    u = route.request.url
    if "bad" in u:
        return route.fulfill(status=404, content_type="text/plain", body="gone")
    if u.endswith(".mp4"):
        return route.fulfill(status=200, content_type="video/mp4", body=CLIP)
    return route.fulfill(status=200, content_type="image/png", body=PNG)


def open_page(ctx, stub, path=""):
    """path 只用来拼深链（如 "#/work/w-ai-1"）；默认就是打开首页。"""
    pg = ctx.new_page()
    errs = []

    def _err(e):
        errs.append(str(e))

    def _bad(r):
        if r.status >= 400:
            u = r.url
            if "/media/" in u or "favicon" in u:
                return                  # 桩里故意准备的坏地址，不算产品错误
            errs.append("HTTP %d %s" % (r.status, u.split("8000")[-1]))

    pg.on("pageerror", _err)
    pg.on("response", _bad)
    pg.route("**/media/qa/**", serve_media)
    pg.route("**/api/**", stub.handle)
    pg.goto(BASE + path, wait_until="load")
    pg.wait_for_timeout(1500)
    return pg, errs


def to_works(pg):
    pg.locator('.nav a[data-view="works"]').click()
    pg.wait_for_timeout(900)


def to_home(pg):
    pg.locator('.nav a[data-view="home"]').click()
    pg.wait_for_timeout(800)


def daycell(pg, k):
    """日历上某一天的格子。

    种子日期是「今天减 N 天」，月初跑的时候会落到上个月 —— 那时日历上根本没有
    这一格，用例就会干等 30 秒然后假红（V2-94 / 12-01 同一个月初坑）。
    这里先看当月，找不到就往前翻月，翻到为止。
    """
    cell = pg.locator('.day[data-key="%s"]' % k)
    for _ in range(3):
        if cell.count():
            return cell
        pg.locator("#calPrev").click()
        pg.wait_for_timeout(450)
    return cell


def edit_ce(pg, loc, text, tries=3):
    """往 contenteditable 里改字；改完先确认真的变了，否则等于没测。"""
    for _ in range(tries):
        loc.click()
        pg.wait_for_timeout(150)
        pg.keyboard.press("Control+a")
        pg.keyboard.press("Delete")
        pg.keyboard.type(text)
        pg.wait_for_timeout(250)
        if text[:6] in (loc.text_content() or ""):
            return True
        pg.wait_for_timeout(300)
    return False


def open_work(pg, wid):
    pg.locator('.w-card[data-id="%s"]' % wid).click()
    pg.wait_for_timeout(1000)


def back_to_list(pg):
    pg.locator("#workBack").click()
    pg.wait_for_timeout(800)


def open_share(pg):
    pg.locator("#workShare").click()
    pg.wait_for_timeout(350)


# ---------------------------------------------------------------- 用例

def case_works_empty(p, ctx):
    """L1 一条作品都没有：说清楚怎么才会有，不摆空网格。"""
    st = Stub(works=[])
    pg, errs = open_page(ctx, st)
    to_works(pg)
    ok("L1 计数是 0", pg.locator("#workCount").inner_text() == "0",
       pg.locator("#workCount").inner_text())
    ok("L1 空态有引导", "还没有作品" in pg.locator("#worksGrid").inner_text())
    ok("L1 没有卡片", pg.locator(".w-card").count() == 0)
    ok("L1 没有可回收时不摆「清理」", pg.locator("#mediaClean").is_hidden())
    ok("L1 媒体占用照实显示", "120.5 MB" in pg.locator("#mediaUse").inner_text(),
       pg.locator("#mediaUse").inner_text())
    ok("L1 无脚本错误", not errs, errs)


def case_works_list(p, ctx):
    """L2 列表：日期、风格、成片状态、版本、素材标签都得对得上。"""
    st = Stub()
    pg, errs = open_page(ctx, st)
    to_works(pg)
    ok("L2 四张卡", pg.locator(".w-card").count() == 4, pg.locator(".w-card").count())
    ok("L2 计数是 4", pg.locator("#workCount").inner_text() == "4")

    c1 = pg.locator('.w-card[data-id="w-ai-1"]')
    ok("L2 标题是日期+风格", (md(D1) + " · 日系动画") in c1.inner_text(), c1.inner_text()[:40])
    ok("L2 已成片徽章", "已成片" in c1.locator(".w-badge").inner_text())
    ok("L2 第 2 版", "第 2 版" in c1.inner_text())
    ok("L2 心情时长镜数", "开心 · 15 秒 · 3 镜" in c1.inner_text(), c1.inner_text()[:80])

    c2 = pg.locator('.w-card[data-id="w-ai-old"]')
    ok("L2 老风格名归一成日系动画", "日系动画" in c2.inner_text() and "吉卜力" not in c2.inner_text())
    ok("L2 旧版逐镜 3 段", "旧版逐镜 · 3 段" in c2.inner_text(), c2.inner_text()[:90])

    c3 = pg.locator('.w-card[data-id="w-slide"]')
    ok("L2 幻灯片标签", "幻灯片" in c3.inner_text())
    ok("L2 幻灯片没心情时写未标心情", "未标心情" in c3.inner_text(), c3.inner_text()[:80])

    c4 = pg.locator('.w-card[data-id="w-novideo"]')
    ok("L2 未出片徽章", "未出片" in c4.locator(".w-badge").inner_text())
    ok("L2 原日记已删除", "原日记已删除" in c4.inner_text(), c4.inner_text()[:90])
    ok("L2 无脚本错误", not errs, errs)


def case_work_page(p, ctx):
    """L3 播放页：片子、素材快照、元信息三块都得答得上来。"""
    st = Stub()
    pg, errs = open_page(ctx, st)
    to_works(pg)
    open_work(pg, "w-ai-1")

    ok("L3 进了播放页", not pg.locator("#view-work").is_hidden())
    ok("L3 标题", (md(D1) + " · 日系动画") == pg.locator("#workTitle").inner_text(),
       pg.locator("#workTitle").inner_text())
    ok("L3 副标题带生成时间", "11月29日 21:10" in pg.locator("#workSub").inner_text(),
       pg.locator("#workSub").inner_text())
    ok("L3 模式标签", pg.locator("#workMode").inner_text() == "AI 动起来")
    ok("L3 视频有源", (pg.locator("#workVideo").get_attribute("src") or "").endswith("clip1.mp4"),
       pg.locator("#workVideo").get_attribute("src"))
    ok("L3 没有「没留下片子」", pg.locator("#workNoVideo").is_hidden())

    ok("L3 日记快照 2 段", pg.locator("#workDiary p").count() == 2,
       pg.locator("#workDiary p").count())
    ok("L3 快照文字对", "山顶的风很大" in pg.locator("#workDiary").inner_text())
    ok("L3 照片 1 张", pg.locator("#workPhotos .wk-photo").count() == 1)
    ok("L3 照片名", "山顶合影" in pg.locator("#workPhotos").inner_text())

    meta = pg.locator("#workMeta").inner_text()
    for want in ("AI 逐镜生成", "日系动画", "15 秒", "开心", "2 段文字 · 1 张照片"):
        ok("L3 元信息有「%s」" % want, want in meta, meta.replace("\n", " / ")[:120])
    ok("L3 元信息素材行带视频与录音",
       "1 段视频" in meta and "1 段录音（不进成片）" in meta, meta.replace("\n", " / ")[:140])

    # 用到的视频 / 录音：视频是成片里真用到的（标时长），录音不参与成片（标出来）
    ok("L3 视频/录音都列出来了", pg.locator("#workMedia .wk-photo").count() == 2,
       pg.locator("#workMedia .wk-photo").count())
    media_txt = pg.locator("#workMedia").inner_text()
    ok("L3 视频标着它会拼进成片", "视频 · 5s" in media_txt, media_txt.replace("\n", " / ")[:80])
    ok("L3 录音标着不进成片", "不进成片" in media_txt, media_txt.replace("\n", " / ")[:80])
    ok("L3 快照说明", "快照" in pg.locator("#workNote").inner_text(),
       pg.locator("#workNote").inner_text())

    # 点照片看原图：素材不是只能看缩略图
    try:
        with pg.expect_popup(timeout=6000) as pop:
            pg.locator("#workPhotos .wk-photo").first.click()
        ok("L3 点照片开原图", "p1.png" in pop.value.url, pop.value.url)
        pop.value.close()
    except Exception as e:
        ok("L3 点照片开原图", False, str(e)[:90])

    # 多镜这条：3 个镜按钮，切镜换源
    back_to_list(pg)
    open_work(pg, "w-ai-old")
    ok("L3b 3 个镜按钮", pg.locator(".wk-seg").count() == 3, pg.locator(".wk-seg").count())
    ok("L3b 默认第 1 镜高亮", "on" in (pg.locator(".wk-seg").nth(0).get_attribute("class") or ""))
    pg.locator(".wk-seg").nth(2).click()
    pg.wait_for_timeout(600)
    ok("L3b 切第 3 镜换了源",
       (pg.locator("#workVideo").get_attribute("src") or "").endswith("clip3.mp4"),
       pg.locator("#workVideo").get_attribute("src"))
    ok("L3b 第 3 镜高亮", "on" in (pg.locator(".wk-seg").nth(2).get_attribute("class") or ""))
    ok("L3b 提示写 3 镜", "3 镜" in pg.locator("#workStageTip").inner_text(),
       pg.locator("#workStageTip").inner_text())

    # 幻灯片这条：元信息该说「屏数」，标签要说 0 元
    back_to_list(pg)
    open_work(pg, "w-slide")
    ok("L3c 幻灯片标签写 0 元", pg.locator("#workMode").inner_text() == "幻灯片 · 0 元",
       pg.locator("#workMode").inner_text())
    ok("L3c 元信息是屏数", "屏数" in pg.locator("#workMeta").inner_text()
       and "6 屏" in pg.locator("#workMeta").inner_text(),
       pg.locator("#workMeta").inner_text().replace("\n", " / "))
    ok("L3c 幻灯片不显示风格行", "风格" not in pg.locator("#workMeta").inner_text())
    # 幻灯片也得说清「用到了哪些视频」—— 它没有段表，靠出片时存下的 clips
    ok("L3c 幻灯片也列用到的视频",
       pg.locator("#workMedia video").count() == 1
       and "视频 · 4s" in pg.locator("#workMedia").inner_text(),
       pg.locator("#workMedia").inner_text().replace("\n", " / ")[:60])
    ok("L3c 素材行带视频",
       "1 段视频" in pg.locator("#workMeta").inner_text(),
       pg.locator("#workMeta").inner_text().replace("\n", " / ")[:120])
    ok("L3 无脚本错误", not errs, errs)


def case_work_novideo(p, ctx):
    """L4 没留下片子的作品：如实说明，且不摆一个点了没反应的「分享」。"""
    st = Stub()
    pg, errs = open_page(ctx, st)
    to_works(pg)
    open_work(pg, "w-novideo")
    ok("L4 提示没留下片子", not pg.locator("#workNoVideo").is_hidden())
    ok("L4 提示文案", "没留下片子" in pg.locator("#workNoVideo").inner_text(),
       pg.locator("#workNoVideo").inner_text())
    ok("L4 没有视频元素", pg.locator("#workVideo").is_hidden())
    ok("L4 不显示分享按钮", pg.locator("#workShare").is_hidden())
    ok("L4 素材还在", "出片失败那天写的字。" in pg.locator("#workDiary").inner_text())
    ok("L4 元信息说未出片", "未出片" in pg.locator("#workMeta").inner_text())
    ok("L4 无脚本错误", not errs, errs)


def case_work_broken(p, ctx):
    """L5 片子被清理过（地址 404）：别留一块黑屏，说清楚是打不开。"""
    works = [dict(WORKS[0], id="w-broken", videos=["/media/qa/bad.mp4"])]
    st = Stub(works=works)
    pg, errs = open_page(ctx, st)
    to_works(pg)
    open_work(pg, "w-broken")
    pg.wait_for_timeout(900)
    ok("L5 显示打不开的说明", not pg.locator("#workNoVideo").is_hidden())
    ok("L5 文案是「打不开了」", "打不开了" in pg.locator("#workNoVideo").inner_text(),
       pg.locator("#workNoVideo").inner_text())
    ok("L5 无脚本错误", not errs, errs)


def case_work_delete(p, ctx):
    """L6 删作品：先问一次；「再想想」不能删；确认后列表少一条，且真的推给了后端。"""
    st = Stub()
    pg, errs = open_page(ctx, st)
    to_works(pg)
    open_work(pg, "w-ai-1")
    pg.locator("#workDel").click()
    pg.wait_for_timeout(300)
    ok("L6 弹出确认框", pg.locator("#enAskMask").count() == 1)
    ok("L6 确认框说不可撤销", "没有撤销" in pg.locator("#enAskMask").inner_text(),
       pg.locator("#enAskMask").inner_text()[:80])
    pg.locator("#enAskMask [data-act=cancel]").click()
    pg.wait_for_timeout(300)
    ok("L6 再想想后还在播放页", not pg.locator("#view-work").is_hidden())
    back_to_list(pg)
    ok("L6 再想想后还是 4 条", pg.locator(".w-card").count() == 4)

    open_work(pg, "w-ai-1")
    pg.locator("#workDel").click()
    pg.locator("#enAskMask [data-act=ok]").click()
    pg.wait_for_timeout(900)
    ok("L6 删完回到列表", not pg.locator("#view-works").is_hidden())
    ok("L6 列表剩 3 条", pg.locator(".w-card").count() == 3, pg.locator(".w-card").count())
    ok("L6 那条没了", pg.locator('.w-card[data-id="w-ai-1"]').count() == 0)
    ok("L6 有回音", "已删除" in (pg.locator("#toastNote").inner_text() or ""),
       pg.locator("#toastNote").inner_text())
    ok("L6 推给后端 3 条", bool(st.puts) and len(st.puts[-1]) == 3,
       len(st.puts[-1]) if st.puts else "没推")
    ok("L6 无脚本错误", not errs, errs)


def case_work_delete_reload(p, ctx):
    """L7 删完立刻刷新：删除必须已经落到服务端，不能被启动同步搬回来（V2-71 同族）。"""
    st = Stub()
    pg, errs = open_page(ctx, st)
    to_works(pg)
    open_work(pg, "w-ai-1")
    pg.locator("#workDel").click()
    pg.locator("#enAskMask [data-act=ok]").click()
    pg.wait_for_timeout(150)                 # 只等界面反应，不给防抖留时间
    pg.reload(wait_until="load")
    pg.wait_for_timeout(1500)
    to_works(pg)
    ok("L7 刷新后还是 3 条", pg.locator(".w-card").count() == 3, pg.locator(".w-card").count())
    ok("L7 删掉那条没复活", pg.locator('.w-card[data-id="w-ai-1"]').count() == 0)
    ok("L7 服务端也只剩 3 条", len(st.works) == 3, len(st.works))
    ok("L7 无脚本错误", not errs, errs)


def case_work_reedit(p, ctx):
    """L8 重新编辑：带着上次的段回到创作页，并说清楚「原片不动、存第 2 版」。"""
    st = Stub()
    pg, errs = open_page(ctx, st)
    to_works(pg)
    open_work(pg, "w-ai-1")
    pg.locator("#workReedit").click()
    pg.wait_for_timeout(1200)
    ok("L8 进了创作页", not pg.locator("#view-create").is_hidden())
    ok("L8 编辑条出现", not pg.locator("#editBar").is_hidden())
    ok("L8 在原版本上 +1（第 2 版 → 第 3 版）", "第 3 版" in pg.locator("#editBarText").inner_text(),
       pg.locator("#editBarText").inner_text())
    ok("L8 四段都带回来（含用户拍的视频段）", pg.locator(".shot-row").count() == 4,
       pg.locator(".shot-row").count())
    rows = pg.locator(".shot-row").all_inner_texts()
    ok("L8 段落文字带回来", any("大巴行驶在山间公路上" in r for r in rows),
       [r.replace("\n", " ")[:40] for r in rows])
    ok("L8 状态说原片不动", "原片不动" in pg.locator("#createStatus").inner_text(),
       pg.locator("#createStatus").inner_text())
    # 原作品不该被这次「进来看看」改掉
    pg.locator('.nav a[data-view="works"]').click()
    pg.wait_for_timeout(800)
    ok("L8 原作品还在", pg.locator('.w-card[data-id="w-ai-1"]').count() == 1)
    ok("L8 没多出第 3 版", "第 3 版" not in pg.locator('.w-card[data-id="w-ai-1"]').inner_text())
    ok("L8 无脚本错误", not errs, errs)


def case_work_reedit_legacy(p, ctx):
    """L9 老作品（没有逐段明细）重新编辑：不能崩，也不能把「上次看的分镜」带进来。"""
    st = Stub()
    pg, errs = open_page(ctx, st)
    to_works(pg)
    open_work(pg, "w-ai-old")
    pg.locator("#workReedit").click()
    pg.wait_for_timeout(1200)
    ok("L9 进了创作页", not pg.locator("#view-create").is_hidden())
    ok("L9 没有编辑条（没有旧段可带）", pg.locator("#editBar").is_hidden())
    ok("L9 状态说回到那天的素材", "已回到" in pg.locator("#createStatus").inner_text(),
       pg.locator("#createStatus").inner_text())
    ok("L9 没有残留分镜", pg.locator(".shot-row").count() == 0,
       pg.locator(".shot-row").count())
    ok("L9 无脚本错误", not errs, errs)


def case_share_menu(p, ctx):
    """L10 分享菜单：两条路都要说人话，点别处能收起来，再点一次也能收。"""
    st = Stub()
    pg, errs = open_page(ctx, st)
    to_works(pg)
    open_work(pg, "w-ai-1")
    open_share(pg)
    ok("L10 菜单打开", not pg.locator("#workShareMenu").is_hidden())
    txt = pg.locator("#workShareMenu").inner_text()
    ok("L10 有保存到本地", "保存到本地" in txt, txt[:60])
    ok("L10 有微信选项", "用微信发给朋友" in txt)
    ok("L10 菜单里有文件名", "拾光机-" in txt and ".mp4" in txt)
    can_native = pg.evaluate("""(() => {
      try{
        const f = new File([new Blob([''], {type:'video/mp4'})], 'p.mp4', {type:'video/mp4'});
        return !!(navigator.canShare && navigator.canShare({files: [f]}));
      }catch(e){ return false; }
    })()""")
    if can_native:
        ok("L10 能系统分享时菜单这么说", "系统分享" in txt, txt.replace("\n", " ")[-60:])
    else:
        ok("L10 不能系统分享时说不支持", "不支持" in txt, txt.replace("\n", " ")[-60:])
    pg.locator("#workTitle").click()
    pg.wait_for_timeout(300)
    ok("L10 点别处收起", pg.locator("#workShareMenu").is_hidden())
    open_share(pg)
    open_share(pg)
    ok("L10 再点按钮收起", pg.locator("#workShareMenu").is_hidden())
    ok("L10 无脚本错误", not errs, errs)


def case_share_download(p, ctx):
    """L11 保存到本地：真的触发下载，文件名带日期，并给一句「存哪了」。"""
    st = Stub()
    pg, errs = open_page(ctx, st)
    to_works(pg)
    open_work(pg, "w-ai-1")
    open_share(pg)
    try:
        with pg.expect_download(timeout=15000) as info:
            pg.locator('#workShareMenu [data-act=download]').click()
        dl = info.value
        want = "拾光机-%s.mp4" % date.fromisoformat(D1).strftime("%Y.%m.%d")
        ok("L11 文件名带日期", dl.suggested_filename == want,
           dl.suggested_filename + " ≠ " + want)
        ok("L11 文件不是空的", Path(dl.path()).stat().st_size > 0,
           Path(dl.path()).stat().st_size)
    except Exception as e:
        ok("L11 触发下载", False, str(e)[:100])
    pg.wait_for_timeout(600)
    ok("L11 说存好了", "已保存" in pg.locator("#workNote").inner_text(),
       pg.locator("#workNote").inner_text())
    ok("L11 菜单收起了", pg.locator("#workShareMenu").is_hidden())
    ok("L11 无脚本错误", not errs, errs)


def case_share_download_fail(p, ctx):
    """L12 地址下不来（过期/跨域）：不能默默开个新窗口就完事，得给下一步。"""
    works = [dict(WORKS[0], id="w-broken", videos=["/media/qa/bad.mp4"])]
    st = Stub(works=works)
    pg, errs = open_page(ctx, st)
    to_works(pg)
    open_work(pg, "w-broken")
    open_share(pg)
    pg.locator('#workShareMenu [data-act=download]').click()
    pg.wait_for_timeout(1600)
    ok("L12 给出了手动保存的说明", pg.locator("#wkGuideMask").count() == 1,
       pg.locator("#workNote").inner_text())
    if pg.locator("#wkGuideMask").count():
        t = pg.locator("#wkGuideMask").inner_text()
        ok("L12 说明里教右键另存", "右键" in t or "长按" in t, t.replace("\n", " ")[:90])
    ok("L12 无脚本错误", not errs, errs)


def case_share_wechat_fallback(p, ctx):
    """L13 浏览器不能分享文件（老安卓 / 桌面 Chrome）：先存下来，再给「拖进微信」三步。"""
    st = Stub()
    ctx.add_init_script("""
      Object.defineProperty(navigator, 'canShare', {
        configurable: true, value: () => false
      });
    """)
    pg, errs = open_page(ctx, st)
    to_works(pg)
    open_work(pg, "w-ai-1")
    open_share(pg)
    ok("L13 菜单说会先存再拖", "拖进微信" in pg.locator("#workShareMenu").inner_text(),
       pg.locator("#workShareMenu").inner_text().replace("\n", " ")[-70:])
    try:
        with pg.expect_download(timeout=15000):
            pg.locator('#workShareMenu [data-act=wechat]').click()
        pg.wait_for_timeout(900)
        ok("L13 先下载了", True)
    except Exception as e:
        ok("L13 先下载了", False, str(e)[:80])
    t = pg.locator("#wkGuideMask").inner_text() if pg.locator("#wkGuideMask").count() else ""
    ok("L13 弹出发送引导", bool(t), t.replace("\n", " ")[:80])
    ok("L13 引导提到微信", "微信" in t)
    ok("L13 引导是三步", pg.locator("#wkGuideMask li").count() == 3,
       pg.locator("#wkGuideMask li").count())
    pg.locator(".wk-guide-close").click()
    pg.wait_for_timeout(300)
    ok("L13 知道了能关掉", pg.locator("#wkGuideMask").count() == 0)
    ok("L13 无脚本错误", not errs, errs)


def case_share_native(p, ctx):
    """L14 手机端（能调系统分享）：直接把文件交给系统面板，菜单要收起来。"""
    st = Stub()
    ctx.add_init_script("""
      Object.defineProperty(navigator, 'canShare', {
        configurable: true,
        value: (d) => !!(d && d.files && d.files.length)
      });
      Object.defineProperty(navigator, 'share', {
        configurable: true,
        value: async (d) => {
          window.__shared = (window.__shared || []).concat([{
            name: d.files && d.files[0] ? d.files[0].name : '',
            size: d.files && d.files[0] ? d.files[0].size : 0,
            title: d.title || ''
          }]);
        }
      });
    """)
    pg, errs = open_page(ctx, st)
    to_works(pg)
    open_work(pg, "w-ai-old")          # 3 镜：切到第 2 镜再分享，文件名该带「第2镜」
    pg.locator(".wk-seg").nth(1).click()
    pg.wait_for_timeout(500)
    open_share(pg)
    ok("L14 菜单说会弹系统分享", "系统分享" in pg.locator("#workShareMenu").inner_text(),
       pg.locator("#workShareMenu").inner_text().replace("\n", " ")[:90])
    pg.locator('#workShareMenu [data-act=wechat]').click()
    pg.wait_for_timeout(1800)
    shared = pg.evaluate("window.__shared || []")
    ok("L14 调用了系统分享", len(shared) == 1, shared)
    if shared:
        ok("L14 交给系统的文件名带第 2 镜", "第2镜" in shared[0]["name"], shared[0]["name"])
        ok("L14 文件不是空的", shared[0]["size"] > 0, shared[0]["size"])
        ok("L14 标题带日期", md(D2) in shared[0]["title"], shared[0]["title"])
    ok("L14 菜单收起了", pg.locator("#workShareMenu").is_hidden())
    ok("L14 没有多余的引导", pg.locator("#wkGuideMask").count() == 0)
    ok("L14 无脚本错误", not errs, errs)


def case_share_abort(p, ctx):
    """L15 用户点了系统面板里的「取消」：不该再偷偷存一份，也不该报错。"""
    st = Stub()
    ctx.add_init_script("""
      Object.defineProperty(navigator, 'canShare', {
        configurable: true, value: (d) => !!(d && d.files && d.files.length)
      });
      Object.defineProperty(navigator, 'share', {
        configurable: true,
        value: async () => { throw new DOMException('canceled', 'AbortError'); }
      });
    """)
    pg, errs = open_page(ctx, st)
    downs = []
    pg.on("download", lambda d: downs.append(d))
    to_works(pg)
    open_work(pg, "w-ai-1")
    open_share(pg)
    pg.locator('#workShareMenu [data-act=wechat]').click()
    pg.wait_for_timeout(2500)
    ok("L15 取消后没有偷偷下载", len(downs) == 0, len(downs))
    ok("L15 取消后没有硬塞引导", pg.locator("#wkGuideMask").count() == 0)
    ok("L15 按钮恢复了", pg.locator("#workShare").inner_text() == "分享",
       pg.locator("#workShare").inner_text())
    ok("L15 无脚本错误", not errs, errs)


def case_share_error(p, ctx):
    """L16 系统分享真的失败（不支持 / 权限被拒）：退回到「先存再拖」，不能吃掉错误。"""
    st = Stub()
    ctx.add_init_script("""
      Object.defineProperty(navigator, 'canShare', {
        configurable: true, value: (d) => !!(d && d.files && d.files.length)
      });
      Object.defineProperty(navigator, 'share', {
        configurable: true,
        value: async () => { throw new Error('NotAllowedError'); }
      });
    """)
    pg, errs = open_page(ctx, st)
    to_works(pg)
    open_work(pg, "w-ai-1")
    open_share(pg)
    try:
        with pg.expect_download(timeout=15000):
            pg.locator('#workShareMenu [data-act=wechat]').click()
        pg.wait_for_timeout(1200)
        ok("L16 失败后自动退回下载", True)
    except Exception as e:
        ok("L16 失败后自动退回下载", False, str(e)[:80])
    t = pg.locator("#wkGuideMask").inner_text() if pg.locator("#wkGuideMask").count() else ""
    ok("L16 给出下一步", "微信" in t, t.replace("\n", " ")[:80])
    ok("L16 无脚本错误", not errs, errs)


def case_media_clean(p, ctx):
    """L15 媒体占用：有可回收才给按钮；点了先问、再清、给回音、按钮自己消失。"""
    st = Stub(stats={"ok": True, "total_mb": 120.5, "files": 9, "orphan_mb": 5.2,
                     "orphans": 3, "reclaim_mb": 5.2, "trash_mb": 1.0})
    pg, errs = open_page(ctx, st)
    to_works(pg)
    use = pg.locator("#mediaUse").inner_text()
    ok("L15 写清占用与可回收", "120.5 MB" in use and "可回收 5.2 MB" in use, use)
    ok("L15 有回收站占用", "回收站 1 MB" in use, use)
    ok("L15 清理按钮出现", not pg.locator("#mediaClean").is_hidden())
    pg.locator("#mediaClean").click()
    pg.wait_for_timeout(300)
    ok("L15 先问一次", pg.locator("#enAskMask").count() == 1)
    ok("L15 说先进回收站", "回收站" in pg.locator("#enAskMask").inner_text())
    pg.locator("#enAskMask [data-act=ok]").click()
    pg.wait_for_timeout(1200)
    ok("L15 调了 gc", st.gc_called == 1, st.gc_called)
    ok("L15 有回音", "3 个文件" in (pg.locator("#toastNote").inner_text() or ""),
       pg.locator("#toastNote").inner_text())
    ok("L15 清理后按钮消失", pg.locator("#mediaClean").is_hidden())
    ok("L15 占用数字刷新了", "120.5 MB" not in pg.locator("#mediaUse").inner_text(),
       pg.locator("#mediaUse").inner_text())
    ok("L15 无脚本错误", not errs, errs)


def case_media_clean_fail(p, ctx):
    """L15b 清理失败：必须说出来，不能让按钮安静地什么都不做。"""
    st = Stub(stats={"ok": True, "total_mb": 120.5, "files": 9, "orphan_mb": 5.2,
                     "orphans": 3, "reclaim_mb": 5.2, "trash_mb": 0},
              gc_fail=True)
    pg, errs = open_page(ctx, st)
    to_works(pg)
    pg.locator("#mediaClean").click()
    pg.locator("#enAskMask [data-act=ok]").click()
    pg.wait_for_timeout(1200)
    ok("L15b 失败有回音", "清理失败" in (pg.locator("#toastNote").inner_text() or ""),
       pg.locator("#toastNote").inner_text())
    ok("L15b 按钮还在（还能再试）", not pg.locator("#mediaClean").is_hidden())
    ok("L15b 无脚本错误", not errs, errs)


def case_delete_last(p, ctx):
    """L19 删掉最后一条：回到空态，不是停在一条都没有的网格。"""
    st = Stub(works=[WORKS[0]])
    pg, errs = open_page(ctx, st)
    to_works(pg)
    open_work(pg, "w-ai-1")
    pg.locator("#workDel").click()
    pg.locator("#enAskMask [data-act=ok]").click()
    pg.wait_for_timeout(900)
    ok("L19 回到列表空态", "还没有作品" in pg.locator("#worksGrid").inner_text(),
       pg.locator("#worksGrid").inner_text()[:40])
    ok("L19 计数归零", pg.locator("#workCount").inner_text() == "0")
    ok("L19 后端也空了", st.works == [], st.works)
    ok("L19 无脚本错误", not errs, errs)


def case_snapshot_frozen(p, ctx):
    """L20 作品是快照：之后改那天的日记，作品页的素材不能跟着变。"""
    st = Stub()
    pg, errs = open_page(ctx, st)
    to_works(pg)
    open_work(pg, "w-ai-1")
    old = "山顶的风很大"
    ok("L20 先看到的是出片时的字", old in pg.locator("#workDiary").inner_text())
    back_to_list(pg)

    to_home(pg)
    daycell(pg, D1).click()
    pg.wait_for_timeout(700)
    new = "改过了：这一版日记已经换成完全不同的话。"
    ok("L20 能改那天的日记", edit_ce(pg, pg.locator("#diaryText"), new))
    # 已保存过的日子按钮是「已保存」且不可点，改动靠自动跟着存（页面文案也这么写）
    ok("L20 已保存的日子按钮不出尔反尔", pg.locator("#btnSaveDiary").inner_text().strip() == "已保存")
    pg.wait_for_timeout(1900)
    ok("L20 改动自动推给后端", any(d == D1 and any(new[:6] in str(b.get("value") or "")
                                  for b in (body.get("blocks") or []))
                             for d, body in st.puts),
       [(d, len(b.get("blocks") or [])) for d, b in st.puts])

    to_works(pg)
    open_work(pg, "w-ai-1")
    d = pg.locator("#workDiary").inner_text()
    ok("L20 作品里的字没变", old in d, d[:60])
    ok("L20 新写的字没串进来", "完全不同" not in d, d[:60])
    ok("L20 还挂着「快照」说明", "快照" in pg.locator("#workNote").inner_text())
    ok("L20 无脚本错误", not errs, errs)


def case_nav_memory(p, ctx):
    """L16 导航记忆：去别的 tab 再回来能回到那条；但点「我的作品」本身就是要退出去。"""
    st = Stub()
    pg, errs = open_page(ctx, st)
    to_works(pg)
    open_work(pg, "w-ai-old")
    nav = pg.locator('.nav a[data-view="works"]')

    # 去首页逛一圈，回来还落在刚才那条
    pg.locator('.nav a[data-view="home"]').click()
    pg.wait_for_timeout(800)
    ok("L16 在首页时提示能回那条", "回到刚才那条" in (nav.get_attribute("title") or ""),
       nav.get_attribute("title"))
    nav.click()
    pg.wait_for_timeout(800)
    ok("L16 从首页回来还是那条", not pg.locator("#view-work").is_hidden())
    ok("L16 标题对得上", pg.locator("#workTitle").inner_text().startswith(md(D2)),
       pg.locator("#workTitle").inner_text())

    # 在播放页点「我的作品」= 明确想退出去
    ok("L16 播放页时提示回列表", "回作品列表" in (nav.get_attribute("title") or ""),
       nav.get_attribute("title"))
    nav.click()
    pg.wait_for_timeout(800)
    ok("L16 回到列表", not pg.locator("#view-works").is_hidden())
    nav.click()
    pg.wait_for_timeout(800)
    ok("L16 再点不会又把人送回播放页", not pg.locator("#view-works").is_hidden())
    ok("L16 无脚本错误", not errs, errs)


def case_narrow(p, ctx):
    """L17 430px 手机：列表和播放页都不能横向溢出，分享菜单不能顶出屏幕。"""
    ctx2 = ctx.browser.new_context(viewport={"width": 430, "height": 900})
    ctx2.add_cookies([{"name": "sgj_auth", "value": COOKIE, "url": BASE}])
    st = Stub()
    pg, errs = open_page(ctx2, st)
    to_works(pg)
    ok("L17 列表不横向溢出",
       pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"),
       pg.evaluate("[document.documentElement.scrollWidth, window.innerWidth]"))
    open_work(pg, "w-ai-old")
    ok("L17 播放页不横向溢出",
       pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"),
       pg.evaluate("[document.documentElement.scrollWidth, window.innerWidth]"))
    open_share(pg)
    box = pg.locator("#workShareMenu").bounding_box()
    ok("L17 分享菜单没出屏", box and box["x"] >= 0 and box["x"] + box["width"] <= 431,
       box)
    ok("L17 无脚本错误", not errs, errs)
    ctx2.close()


def case_legacy(p, ctx):
    """L18 老作品没有 id：补一个稳定 id 并写回去，下次刷新还是同一条。"""
    old = {"day": day_num(D5), "mode": "ai", "style": "新海诚", "dur": 10,
           "at": "11月20日 20:00", "shots": 1, "videos": ["/media/qa/clip1.mp4"]}
    st = Stub(works=[old])
    pg, errs = open_page(ctx, st)
    to_works(pg)
    ok("L18 老作品也能显示", pg.locator(".w-card").count() == 1)
    cid = pg.locator(".w-card").first.get_attribute("data-id")
    ok("L18 补出了 id", bool(cid) and cid.startswith("w-legacy"), cid)
    pg.locator(".w-card").first.click()
    pg.wait_for_timeout(900)
    ok("L18 能打开播放页", not pg.locator("#view-work").is_hidden())
    ok("L18 没快照时挂诚实标签", not pg.locator("#workSnapTag").is_hidden())
    ok("L18 说明是现取的", "现取" in pg.locator("#workNote").inner_text(),
       pg.locator("#workNote").inner_text())
    pg.wait_for_timeout(700)
    ok("L18 id 写回后端", bool(st.puts) and (st.puts[-1][0].get("id") == cid),
       st.puts[-1][0].get("id") if st.puts else "没推")
    ok("L18 无脚本错误", not errs, errs)


# ---------------------------------------------------------------- 深链
# 地址栏里能记的只有「播放页」和「日记详情页」两层：
#   #/work/<id>        我的作品 · 播放页
#   #/entry/2026-11-29 日记本 · 某一篇

def open_at(ctx, stub, h):
    """冷启动一个带 hash 的地址 —— 等价于把链接粘进一个新标签页。"""
    pg, errs = open_page(ctx, stub, h)
    pg.wait_for_timeout(400)
    return pg, errs


def toast_text(pg):
    return pg.locator("#toastNote").inner_text() if pg.locator("#toastNote").count() else ""


def case_deep_work(p, ctx):
    """M1 复制 #/work/<id> 打开：直接落在播放页；点返回回列表，地址跟着清。"""
    st = Stub()
    pg, errs = open_at(ctx, st, "#/work/w-ai-1")
    ok("M1 落在播放页", not pg.locator("#view-work").is_hidden())
    ok("M1 标题就是那天", pg.locator("#workTitle").inner_text().startswith(md(D1)),
       pg.locator("#workTitle").inner_text())
    ok("M1 地址栏保留深链", pg.evaluate("location.hash") == "#/work/w-ai-1",
       pg.evaluate("location.hash"))
    ok("M1 导航高亮在「我的作品」",
       "active" in (pg.locator('.nav a[data-view="works"]').get_attribute("class") or ""))
    ok("M1 片子挂上了", bool(pg.locator("#workVideo").get_attribute("src")))
    back_to_list(pg)
    ok("M1 返回后地址清空", pg.evaluate("location.hash") == "",
       pg.evaluate("location.hash"))
    open_work(pg, "w-ai-old")
    ok("M1 从列表点进去也写地址", pg.evaluate("location.hash") == "#/work/w-ai-old",
       pg.evaluate("location.hash"))
    # 这正是用户报的那个缺口：在播放页按 F5，以前会回首页
    pg.reload()
    pg.wait_for_timeout(2400)
    ok("M1 播放页按 F5 还停在这条",
       not pg.locator("#view-work").is_hidden()
       and pg.locator("#workTitle").inner_text().startswith(md(D2)),
       pg.locator("#workTitle").inner_text())
    ok("M1 无脚本错误", not errs, errs)


def case_deep_work_bad(p, ctx):
    """M2 链接指向一条已经不存在的作品：别白屏，落到列表并说清楚。"""
    st = Stub()
    pg, errs = open_at(ctx, st, "#/work/w-gone")
    ok("M2 落到作品列表", not pg.locator("#view-works").is_hidden())
    ok("M2 提示这条不在了", "不在了" in toast_text(pg), toast_text(pg)[:40])
    ok("M2 地址被清掉", pg.evaluate("location.hash") == "",
       pg.evaluate("location.hash"))
    ok("M2 无脚本错误", not errs, errs)


def case_deep_entry(p, ctx):
    """M3 日记深链：刷新不丢页；点返回回列表；浏览器后退也回列表。"""
    st = Stub()
    pg, errs = open_at(ctx, st, "#/entry/" + D2)
    ok("M3 落在详情页", not pg.locator("#view-entry").is_hidden())
    ok("M3 打开的是那天", pg.locator("#entryDate").inner_text() == md(D2),
       pg.locator("#entryDate").inner_text())
    ok("M3 正文是那天的字", "煮了面" in pg.locator("#entryBody").inner_text(),
       pg.locator("#entryBody").inner_text()[:40])
    ok("M3 地址栏保留深链", pg.evaluate("location.hash") == "#/entry/" + D2,
       pg.evaluate("location.hash"))
    ok("M3 导航高亮在「日记本」",
       "active" in (pg.locator('.nav a[data-view="diary"]').get_attribute("class") or ""))
    pg.locator("#entryBack").click()
    pg.wait_for_timeout(800)
    ok("M3 返回后地址清空", pg.evaluate("location.hash") == "",
       pg.evaluate("location.hash"))
    # 从列表点进去，再按浏览器后退
    pg.locator("#diaryGrid .d-card:not(.empty)").first.click()
    pg.wait_for_timeout(900)
    h1 = pg.evaluate("location.hash")
    ok("M3 从列表点进详情会写地址", h1.startswith("#/entry/"), h1)
    pg.go_back()
    pg.wait_for_timeout(1000)
    ok("M3 浏览器后退回列表", not pg.locator("#view-diary").is_hidden())
    ok("M3 后退后地址清空", pg.evaluate("location.hash") == "",
       pg.evaluate("location.hash"))
    ok("M3 无脚本错误", not errs, errs)


def case_deep_entry_bad(p, ctx):
    """M4 链接指向一个没有日记的日子：回日记本并说明，不留在空白详情页。"""
    st = Stub()
    pg, errs = open_at(ctx, st, "#/entry/2026-01-01")
    ok("M4 落到日记本", not pg.locator("#view-diary").is_hidden())
    ok("M4 提示这篇不在了", "不在了" in toast_text(pg), toast_text(pg)[:40])
    ok("M4 地址被清掉", pg.evaluate("location.hash") == "",
       pg.evaluate("location.hash"))
    ok("M4 无脚本错误", not errs, errs)


def case_deep_entry_move(p, ctx):
    """M5 详情页改日期：地址要跟着换成新那天，否则刷新回到搬走前的空页。"""
    st = Stub()
    pg, errs = open_at(ctx, st, "#/entry/" + D1)
    pg.locator("#entryMove").click()
    pg.wait_for_timeout(400)
    pg.locator("#enMoveDate").fill(D3)
    pg.locator("#enMoveDate").dispatch_event("change")
    pg.wait_for_timeout(300)
    pg.locator('#enMoveMask button[data-act="ok"]').click()
    pg.wait_for_timeout(1200)
    ok("M5 地址跟着换成新日期", pg.evaluate("location.hash") == "#/entry/" + D3,
       pg.evaluate("location.hash"))
    pg.reload()
    pg.wait_for_timeout(2400)
    ok("M5 刷新后还停在搬过去那天",
       not pg.locator("#view-entry").is_hidden()
       and pg.locator("#entryDate").inner_text() == md(D3),
       pg.locator("#entryDate").inner_text())
    ok("M5 无脚本错误", not errs, errs)


def case_deep_switch(p, ctx):
    """M6 停在播放页时把地址换成别的：页面跟着切，视频要停住。"""
    st = Stub()
    pg, errs = open_at(ctx, st, "#/work/w-ai-1")
    pg.evaluate("location.hash = '#/work/w-ai-old'")
    pg.wait_for_timeout(1100)
    ok("M6 换成另一条作品", pg.locator("#workTitle").inner_text().startswith(md(D2)),
       pg.locator("#workTitle").inner_text())
    pg.evaluate("location.hash = '#/entry/%s'" % D1)
    pg.wait_for_timeout(1100)
    ok("M6 换成日记详情", not pg.locator("#view-entry").is_hidden())
    ok("M6 播放页的视频停住了",
       pg.evaluate("document.getElementById('workVideo').paused"))
    ok("M6 无脚本错误", not errs, errs)


CASES = {
    "works_empty": case_works_empty,
    "works_list": case_works_list,
    "work_page": case_work_page,
    "work_novideo": case_work_novideo,
    "work_broken": case_work_broken,
    "work_delete": case_work_delete,
    "work_delete_reload": case_work_delete_reload,
    "work_reedit": case_work_reedit,
    "work_reedit_legacy": case_work_reedit_legacy,
    "share_menu": case_share_menu,
    "share_download": case_share_download,
    "share_download_fail": case_share_download_fail,
    "share_wechat_fallback": case_share_wechat_fallback,
    "share_native": case_share_native,
    "share_abort": case_share_abort,
    "share_error": case_share_error,
    "media_clean": case_media_clean,
    "media_clean_fail": case_media_clean_fail,
    "delete_last": case_delete_last,
    "snapshot_frozen": case_snapshot_frozen,
    "nav_memory": case_nav_memory,
    "narrow": case_narrow,
    "legacy": case_legacy,
    "deep_work": case_deep_work,
    "deep_work_bad": case_deep_work_bad,
    "deep_entry": case_deep_entry,
    "deep_entry_bad": case_deep_entry_bad,
    "deep_entry_move": case_deep_entry_move,
    "deep_switch": case_deep_switch,
}


def main():
    load_assets()
    if not CLIP:
        print("!! media/clips 里没有 mp4，片子相关断言会全红")
    return run(CASES, before_case=lambda name: refresh_dates())


if __name__ == "__main__":
    raise SystemExit(main())
