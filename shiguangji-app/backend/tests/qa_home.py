"""首页 + 日记本的「用户视角」走查（全部打桩，¥0）。

    ./.venv/Scripts/python.exe tests/qa_home.py            # 全部
    ./.venv/Scripts/python.exe tests/qa_home.py home_date  # 指定几组

约定（沿用 qa_creation.py）：
- 所有 /api 都被 route 截住，`/api/data` 也自己给；PUT/DELETE 只写进内存，
  **不会碰真库**。
- 等待一律 pg.wait_for_timeout：Playwright 同步 API 在 time.sleep 期间不派发事件，
  读到的会是旧值（V2-66）——那会让「通过」和「失败」都不作数。
- 断言用真正的界面结果（文字 / 几何 / 实际发出的请求体），不看内部变量。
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
import os
import sys
import traceback
from datetime import date, timedelta

from playwright.sync_api import sync_playwright

from tests.harness import BASE, daycell, ok, run   # 走查骨架：浏览器/cookie/记账/收尾

CN_MONTH = ["一月", "二月", "三月", "四月", "五月", "六月",
            "七月", "八月", "九月", "十月", "十一月", "十二月"]

# 「今天」不能只在 import 时算一次：一轮跑十几分钟，跨过午夜之后页面读到的
# 是新的今天，脚本还拿着旧的，所有「今天/昨天」断言会集体假失败（V2-49 同族）。
TODAY = date.today()
TK = D1 = D2 = D5 = ""
SEED = {}


def refresh_dates():
    global TODAY, TK, D1, D2, D5, SEED
    t = date.today()
    TODAY, TK = t, t.isoformat()
    D1 = (t - timedelta(days=1)).isoformat()          # 昨天：有字、有心情
    D2 = (t - timedelta(days=3)).isoformat()          # 三天前：有字、有照片
    D5 = (t - timedelta(days=5)).isoformat()          # 空日子，用来测「改日期」
    SEED = {
        D1: {"blocks": [{"type": "text", "value": "昨天去看了银杏，叶子黄得很好看。"},
                        {"type": "text", "value": "路上买了一个烤红薯。"}], "mood": "开心"},
        D2: {"blocks": [{"type": "text", "value": "三天前下雨，在家煮了面。"},
                        {"type": "img", "src": "/media/photos/x.jpg", "name": "窗外的雨"}],
             "mood": "平静"},
    }


refresh_dates()


def md(d):
    return "%d月%d日" % (d.month, d.day)


# 上传用的测试图**现场生成**，不要指向 media/ 里的真实文件：
# 媒体回收（/api/media/gc）会把没人引用的图收走，用例就会因为「找不到文件」假红。
# 夹具固定放 tests/fixtures：跟着脚本走，不依赖「从哪个目录运行」。
FIXTURES = _root / "tests" / "fixtures"
FIXTURES.mkdir(parents=True, exist_ok=True)
PHOTO_FILE = str(FIXTURES / "_qa_photo.png")
if not os.path.exists(PHOTO_FILE):
    from PIL import Image
    Image.new("RGB", (360, 270), (214, 199, 168)).save(PHOTO_FILE)

# 音视频夹具同理：桩不校验字节内容（前端也不读），给个占位文件就够。
AUDIO_FILE = VIDEO_FILE = str(FIXTURES / "_qa_av.bin")
if not os.path.exists(AUDIO_FILE):
    with open(AUDIO_FILE, "wb") as f:
        f.write(b"QA-FAKE-MEDIA" * 16)


class Stub:
    """把后端完整体现在内存里：PUT 之后 /api/data 也要能读到（测「刷新还在」）。"""

    def __init__(self, diaries=None, works=None):
        self.diaries = json.loads(json.dumps(SEED if diaries is None else diaries))
        self.works = works or []
        self.puts = []
        self.deletes = []
        self.bad = []
        self.uploads = []          # 记录每次上传的 kind（audio/video），断言「真的发过」
        self.transcribes = []      # 记录转录请求体，断言 src 传的是块里的地址
        self.mute_video = False    # 置 True 模拟「无音轨视频」→ 400

    def handle(self, route):
        u, m = route.request.url, route.request.method
        try:
            if "/api/health" in u or "/api/check" in u:
                return route.fulfill(status=200, content_type="application/json",
                                     body='{"ok":true,"key_ready":true,"chat":"ok","video":"ok"}')
            if "/api/data" in u:
                return route.fulfill(status=200, content_type="application/json", body=json.dumps({
                    "ok": True, "diaries": self.diaries, "works": self.works,
                    "stats": {"diaries": len(self.diaries), "works": len(self.works)}},
                    ensure_ascii=False))
            if m in ("PUT", "DELETE") and "/api/diary/" in u:
                day = u.split("/api/diary/")[1].split("?")[0]
                if m == "DELETE":
                    self.deletes.append(day)
                    self.diaries.pop(day, None)
                else:
                    body = json.loads(route.request.post_data or "{}")
                    self.puts.append((day, body))
                    if body.get("blocks") or body.get("mood"):
                        self.diaries[day] = body
                    else:
                        self.diaries.pop(day, None)
                return route.fulfill(status=200, content_type="application/json", body='{"ok":true}')
            if "/api/photo" in u:
                return route.fulfill(status=200, content_type="application/json",
                                     body='{"ok":true,"url":"/media/photos/new.jpg"}')
            if "/api/upload/audio" in u:
                self.uploads.append("audio")
                return route.fulfill(status=200, content_type="application/json",
                                     body='{"ok":true,"url":"/media/audio/qa_a.mp3","dur":3.4,"deduped":false}')
            if "/api/upload/video" in u:
                if self.mute_video:
                    return route.fulfill(status=400, content_type="application/json",
                                         body='{"detail":"这个文件没有声音，是不是传错了？"}')
                self.uploads.append("video")
                return route.fulfill(status=200, content_type="application/json",
                                     body='{"ok":true,"url":"/media/videos/qa_v.mp4","dur":8.0,'
                                          '"cover":"/media/frames/qa_c.jpg","deduped":false}')
            if "/api/transcribe" in u:
                try:
                    self.transcribes.append(json.loads(route.request.post_data or "{}"))
                except Exception:
                    self.transcribes.append({"raw": route.request.post_data})
                return route.fulfill(status=200, content_type="application/json",
                                     body='{"ok":true,"text":"今天去了公园，樱花开了。","dur":3.4}')
            if "/api/media/stats" in u:
                return route.fulfill(status=200, content_type="application/json",
                                     body='{"ok":true,"total_mb":12.3,"files":3,"orphan_mb":0,"orphans":0}')
            if "/api/works" in u:
                return route.fulfill(status=200, content_type="application/json",
                                     body=json.dumps({"ok": True, "works": self.works}, ensure_ascii=False))
            return route.fulfill(status=200, content_type="application/json", body='{"ok":true}')
        except Exception:
            traceback.print_exc()
            return route.fulfill(status=200, content_type="application/json", body='{"ok":true}')


def open_page(ctx, stub):
    pg = ctx.new_page()
    errs = []

    def _err(e):
        errs.append(str(e))

    def _bad(r):
        if r.status >= 400:
            u = r.url
            if "/media/" in u or "favicon" in u:
                return                      # 桩里的假图，不是产品问题
            errs.append("HTTP %d %s" % (r.status, u.split("8000")[-1]))

    pg.on("pageerror", _err)
    pg.on("response", _bad)
    pg.route("**/api/**", stub.handle)
    pg.goto(BASE, wait_until="load")
    pg.wait_for_timeout(1400)
    return pg, errs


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


def to_diary(pg):
    pg.locator('.nav a[data-view="diary"]').click()
    pg.wait_for_timeout(700)


def to_home(pg):
    pg.locator('.nav a[data-view="home"]').click()
    pg.wait_for_timeout(700)


def monthDays(y, m):
    """这个月有几天（走查里所有「x / N 天」都从这儿算）。"""
    nxt = date(y + (1 if m == 12 else 0), 1 if m == 12 else m + 1, 1)
    return (nxt - timedelta(days=1)).day


def seedsIn(y, m):
    """种子落在某个月的有几篇。月初跑时「昨天/三天前」会落到上个月，
    所以断言一律按「种子真实落在哪个月」算，不写死本月（V2-94 / V2-99）。"""
    mk = "%04d-%02d" % (y, m)
    return len([k for k in SEED if str(k).startswith(mk)])


# ---------------------------------------------------------------- 首页
def case_home_base(p, ctx):
    st = Stub()
    pg, errs = open_page(ctx, st)
    ok("H1 日历标题=当月", pg.locator("#calTitle").inner_text() == "%s %d" % (CN_MONTH[TODAY.month - 1], TODAY.year),
       pg.locator("#calTitle").inner_text())
    ok("H1 今天有红圈且选中", "today" in (daycell(pg, TK).get_attribute("class") or "")
       and "selected" in (daycell(pg, TK).get_attribute("class") or ""))
    ok("H1 顶栏写今天", pg.locator("#dateMain").inner_text() == md(TODAY)
       and "今天" in pg.locator("#todayTag").inner_text(),
       pg.locator("#dateMain").inner_text() + " / " + pg.locator("#todayTag").inner_text())
    ok("H1 未来月按钮禁用", pg.locator("#calNext").is_disabled())
    # 月初跑用例时「昨天/三天前」会落到上个月：本月进度与绿点按种子真实落在哪个月算，
    # 不能写死 2 / 30（12 月是 31 天，1 号只有 1 天）（V2-94）
    _n_month = seedsIn(TODAY.year, TODAY.month)
    _dim = monthDays(TODAY.year, TODAY.month)
    ok("H1 本月进度按真数据算", pg.locator("#pickCount").inner_text() == "%d / %d 天" % (_n_month, _dim),
       pg.locator("#pickCount").inner_text())
    ok("H1 有记录的日子有绿点", pg.locator("#days .day.wrote").count() == _n_month,
       pg.locator("#days .day.wrote").count())
    ok("H1 最近两条、倒序", pg.locator(".recent-item").count() == 2
       and md(TODAY - timedelta(days=1)) in pg.locator(".recent-item").first.inner_text(),
       pg.locator(".recent-item").first.inner_text().replace("\n", " | "))
    ok("H1 去年今天=那天没写", "那天没写" in pg.locator("#lastYear").inner_text()
       and "empty" in (pg.locator("#lastYear").get_attribute("class") or ""))
    ok("H1 今天正文是空的", pg.locator("#diaryText").inner_text().strip() == "")
    ok("H1 无脚本错误", not errs, errs)


def case_home_month(p, ctx):
    st = Stub()
    pg, errs = open_page(ctx, st)
    pg.locator("#calPrev").click()
    pg.wait_for_timeout(350)
    title = pg.locator("#calTitle").inner_text()
    prev_m = TODAY.month - 1 or 12
    prev_y = TODAY.year if TODAY.month > 1 else TODAY.year - 1
    ok("H2 翻到上个月", title == "%s %d" % (CN_MONTH[prev_m - 1], prev_y), title)
    ok("H2 上月天数排满", pg.locator("#days .day:not(.blank)").count() == [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][prev_m - 1],
       pg.locator("#days .day:not(.blank)").count())
    _n_prev = seedsIn(prev_y, prev_m)
    ok("H2 上月进度等于上月的真数据（%d 篇）" % _n_prev,
       pg.locator("#pickCount").inner_text() == "%d / %d 天" % (_n_prev, monthDays(prev_y, prev_m)),
       pg.locator("#pickCount").inner_text())
    ok("H2 可以翻回来", pg.locator("#calNext").is_enabled())
    pg.locator("#calNext").click()
    pg.wait_for_timeout(350)
    ok("H2 回到当月且按钮再次禁用",
       pg.locator("#calTitle").inner_text() == "%s %d" % (CN_MONTH[TODAY.month - 1], TODAY.year)
       and pg.locator("#calNext").is_disabled())
    ok("H2 无脚本错误", not errs, errs)


def case_home_date(p, ctx):
    st = Stub()
    pg, errs = open_page(ctx, st)
    target = (TODAY - timedelta(days=9)).isoformat()
    daycell(pg, target).click()
    pg.wait_for_timeout(400)
    ok("H3 点日期后顶栏跟着走", pg.locator("#dateMain").inner_text() == md(TODAY - timedelta(days=9)),
       pg.locator("#dateMain").inner_text())
    ok("H3 非今天时出现「回今天」", pg.locator("#todayBack").is_visible())
    ok("H3 非今天时红标签变灰", "off" in (pg.locator("#todayTag").get_attribute("class") or ""))
    ok("H3 没记录的日子正文是空的", pg.locator("#diaryText").inner_text().strip() == "")
    ok("H3 空日子显示「写点字…」", "写点字" in pg.locator("#saveState").inner_text())
    pg.locator("#todayBack").click()
    pg.wait_for_timeout(400)
    ok("H3 回今天后标签复原", "今天" in pg.locator("#todayTag").inner_text()
       and not pg.locator("#todayBack").is_visible())
    # 未来日期
    nxt = TODAY + timedelta(days=1)
    if nxt.month == TODAY.month:
        daycell(pg, nxt.isoformat()).click()
        pg.wait_for_timeout(350)
        ok("H4 点未来日期给提示", pg.locator("#pickWarn").inner_text().find("还没到") >= 0
           and "show" in (pg.locator("#pickWarn").get_attribute("class") or ""),
           pg.locator("#pickWarn").inner_text())
        ok("H4 未来日期不会真的被选中", pg.locator("#dateMain").inner_text() == md(TODAY),
           pg.locator("#dateMain").inner_text())
    else:
        ok("H4 今天是月末，跳过未来日期用例", True, "skip")
    ok("H3/H4 无脚本错误", not errs, errs)


def case_home_recent(p, ctx):
    st = Stub()
    pg, errs = open_page(ctx, st)
    items = pg.locator(".recent-item")
    ok("H5 最近第一条是昨天且高亮当天", "current" not in (items.first.get_attribute("class") or ""))
    items.nth(1).click()
    pg.wait_for_timeout(400)
    ok("H5 点最近第二条跳到那天", pg.locator("#dateMain").inner_text() == md(TODAY - timedelta(days=3)),
       pg.locator("#dateMain").inner_text())
    ok("H5 点过去的那条后它自己高亮",
       "current" in (pg.locator(".recent-item").nth(1).get_attribute("class") or ""))
    ok("H5 正文跟着换成那天的", "三天前下雨" in pg.locator("#diaryText").inner_text(),
       pg.locator("#diaryText").inner_text()[:40])
    ok("H5 那天有 1 张照片（行内胶囊）", pg.locator("#diaryText .ph-wrap").count() == 1,
       pg.locator("#diaryText .ph-wrap").count())
    pg.locator(".recent-item").first.click()
    pg.wait_for_timeout(400)
    ok("H5 点回来正文也对", "昨天去看了银杏" in pg.locator("#diaryText").inner_text())
    ok("H5 无脚本错误", not errs, errs)


def case_home_save(p, ctx):
    st = Stub()
    pg, errs = open_page(ctx, st)
    txt = "今天爬上老君山，风很大。"
    ok("H7 能往正文里写字", edit_ce(pg, pg.locator("#diaryText"), txt))
    pg.wait_for_timeout(300)
    ok("H7 写完提示「还没保存」", "还没保存" in pg.locator("#saveState").inner_text(),
       pg.locator("#saveState").inner_text())
    ok("H7 保存按钮亮了", pg.locator("#btnSaveDiary").is_enabled())
    pg.locator("#btnSaveDiary").click()
    pg.wait_for_timeout(1000)
    ok("H7 保存后按钮变「已保存」", pg.locator("#btnSaveDiary").inner_text().strip() == "已保存",
       pg.locator("#btnSaveDiary").inner_text())
    ok("H7 保存后按钮禁用", pg.locator("#btnSaveDiary").is_disabled())
    ok("H7 日历今天多了绿点", "wrote" in (daycell(pg, TK).get_attribute("class") or ""))
    ok("H7 最近多一条今天", pg.locator(".recent-item").count() == 3
       and md(TODAY) in pg.locator(".recent-item").first.inner_text(),
       pg.locator(".recent-item").first.inner_text().replace("\n", " | "))
    _n7 = seedsIn(TODAY.year, TODAY.month) + 1
    ok("H7 本月进度 +1", pg.locator("#pickCount").inner_text()
       == "%d / %d 天" % (_n7, monthDays(TODAY.year, TODAY.month)),
       pg.locator("#pickCount").inner_text())
    ok("H7 真的推给后端了", any(d == TK and b.get("blocks") for d, b in st.puts),
       [(d, len(b.get("blocks") or [])) for d, b in st.puts])
    pg.reload(wait_until="load")
    pg.wait_for_timeout(1500)
    ok("H8 刷新后正文还在", txt in pg.locator("#diaryText").inner_text(),
       pg.locator("#diaryText").inner_text()[:40])
    ok("H8 刷新后仍显示已保存", "已保存" in pg.locator("#saveState").inner_text()
       or pg.locator("#btnSaveDiary").inner_text().strip() == "已保存",
       pg.locator("#saveState").inner_text())
    ok("H7/H8 无脚本错误", not errs, errs)


def case_home_mood(p, ctx):
    st = Stub()
    pg, errs = open_page(ctx, st)
    daycell(pg, TK).dblclick()
    pg.wait_for_timeout(500)
    ok("H9 双击日期弹出心情面板", pg.locator(".mood-blob").count() > 0,
       pg.locator(".mood-blob").count())
    pg.locator(".mood-blob", has_text="开心").first.click()
    pg.wait_for_timeout(1300)          # 心情落库走 700ms 防抖
    ok("H9 标完心情显示在正文下方", "开心" in pg.locator("#moodBadge").inner_text(),
       pg.locator("#moodBadge").inner_text())
    ok("H9 日历上出现表情", "has-mood" in (daycell(pg, TK).get_attribute("class") or ""))
    ok("H9 心情落库了", any(b.get("mood") == "开心" for _, b in st.puts),
       st.puts[-1][1].get("mood") if st.puts else "no put")
    ok("H9 只有心情也算一篇", pg.locator(".recent-item").count() == 3,
       pg.locator(".recent-item").count())
    ok("H9 无脚本错误", not errs, errs)


def case_home_rich(p, ctx):
    st = Stub()
    pg, errs = open_page(ctx, st)
    txt = "今天风很大，但山顶很好看。"
    ok("H10 先写一句", edit_ce(pg, pg.locator("#diaryText"), txt))
    pg.keyboard.press("Control+a")
    pg.wait_for_timeout(200)
    btn = pg.locator("#homeTools button", has_text="B").first
    if btn.count() == 0:
        btn = pg.locator("#homeTools button").first
    btn.click()
    pg.wait_for_timeout(400)
    html = pg.locator("#diaryText").inner_html()
    ok("H10 加粗真的加上了", ("<b" in html) or ("font-weight" in html), html[:120])
    pg.locator("#btnSaveDiary").click()
    pg.wait_for_timeout(1000)
    rich = ""
    for d, b in st.puts:
        if d == TK and b.get("blocks"):
            rich = json.dumps(b["blocks"], ensure_ascii=False)
    ok("H10 加粗跟着存进 rich", ("font-weight" in rich) or ("<b" in rich), rich[:160])
    ok("H10 纯文本 value 里没有标签", "今天风很大" in rich and "<b" not in rich.split('"value"')[-1][:40],
       rich[:160])
    ok("H10 无脚本错误", not errs, errs)


def case_home_photo(p, ctx):
    st = Stub()
    pg, errs = open_page(ctx, st)
    edit_ce(pg, pg.locator("#diaryText"), "中午在山顶吃了泡面。")
    pg.locator("#photoInput").set_input_files(PHOTO_FILE)
    pg.wait_for_timeout(1600)
    ok("H11 照片出现在正文里", pg.locator("#diaryText .ph-wrap").count() == 1,
       pg.locator("#diaryText .ph-wrap").count())
    ok("H11 照片显示成行内胶囊", pg.locator("#diaryText .ph-chip").count() == 1)
    pg.locator("#btnSaveDiary").click()
    pg.wait_for_timeout(1000)
    imgs = 0
    for d, b in st.puts:
        if d == TK:
            imgs = len([x for x in (b.get("blocks") or []) if x.get("type") == "img"])
    ok("H11 照片存进块序列", imgs == 1, imgs)
    # 删掉这张照片
    x = pg.locator("#diaryText .ph-x")
    if x.count():
        x.first.click()
        pg.wait_for_timeout(600)
        ok("H11 能删掉照片", pg.locator("#diaryText .ph-wrap").count() == 0,
           pg.locator("#diaryText .ph-wrap").count())
    else:
        ok("H11 找不到删除照片的按钮", False, "no .ph-x")
    ok("H11 无脚本错误", not errs, errs)


def case_home_editor(p, ctx):
    """H15 首页编辑器的手上动作：悬停预览 / 拖着照片换位置 / 点胶囊播放 /
    光标处插入 / 粘贴图片 / 把文件拖进日记区。
    这组是搬 features/home-editor.js 之前补的 —— 这些交互全都长在
    现在要搬的那一段里，没有绿基线就不动手（方案红线：先测后搬）。"""
    st = Stub(diaries={TK: {"blocks": [
        {"type": "text", "value": "开头一句话。"},
        {"type": "img", "id": "img_1", "src": "/media/photos/x.jpg", "name": "山上的云"},
        {"type": "audio", "src": "/media/audio/qa_a.mp3", "dur": 3.4, "name": "口述"},
        {"type": "text", "value": "结尾一句话。"},
    ]}})
    pg, errs = open_page(ctx, st)
    pg.wait_for_timeout(400)

    ok("H15 正文里有一张照片胶囊", pg.locator("#diaryText .ph-wrap").count() == 1,
       pg.locator("#diaryText .ph-wrap").count())

    # ---- 1) 悬停预览 ----
    pg.locator("#diaryText .ph-wrap").hover()
    pg.wait_for_timeout(400)
    on = "on" in (pg.locator("#phPreview").get_attribute("class") or "")
    src = pg.evaluate("() => (document.querySelector('#phPreview img')||{}).src || ''")
    ok("H15 悬停照片出预览浮层", on, pg.locator("#phPreview").get_attribute("class"))
    ok("H15 预览用的是这张图的地址", "x.jpg" in src, src[-30:])
    pg.mouse.move(5, 5)
    pg.wait_for_timeout(300)
    ok("H15 移开就收起",
       "on" not in (pg.locator("#phPreview").get_attribute("class") or ""))

    # ---- 2) 点胶囊开遮罩播放器，Esc 关闭 ----
    pg.locator("#diaryText .av-chip").first.click()
    pg.wait_for_timeout(500)
    ok("H15 点胶囊开播放器", pg.locator(".av-viewer").count() == 1
       and pg.locator(".av-viewer audio").count() == 1,
       pg.locator(".av-viewer").count())
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(400)
    ok("H15 Esc 关掉播放器", pg.locator(".av-viewer").count() == 0)

    # ---- 3) 拖着照片换位置（HTML5 drag：dragstart / dragover / drop） ----
    # 无头 Chromium 里「鼠标按下+移动」不会合成 HTML5 拖拽（那是浏览器 UI 层的事），
    # 所以直接派发真的 DragEvent + 同一个 DataTransfer —— 走的是产品代码里那三个监听器。
    pg.evaluate("""() => {
      const el = document.getElementById('diaryText');
      const chip = el.querySelector('.ph-wrap');
      const dt = new DataTransfer();
      chip.dispatchEvent(new DragEvent('dragstart', {bubbles: true, cancelable: true, dataTransfer: dt}));
      const r = el.getBoundingClientRect();
      const at = {bubbles: true, cancelable: true, dataTransfer: dt,
                  clientX: r.left + 8, clientY: r.top + 8};
      el.dispatchEvent(new DragEvent('dragover', at));
    }""")
    pg.wait_for_timeout(400)          # 插入光标是 requestAnimationFrame 画的，要等一帧
    caret_on = "on" in (pg.locator("#dropCaret").get_attribute("class") or "")
    pg.evaluate("""() => {
      const el = document.getElementById('diaryText');
      const chip = el.querySelector('.ph-wrap');
      const r = el.getBoundingClientRect();
      const dt = new DataTransfer();
      const at = {bubbles: true, cancelable: true, dataTransfer: dt,
                  clientX: r.left + 8, clientY: r.top + 8};
      el.dispatchEvent(new DragEvent('drop', at));
      chip.dispatchEvent(new DragEvent('dragend', {bubbles: true, dataTransfer: dt}));
    }""")
    pg.wait_for_timeout(2200)        # 落库是 500ms（serialize 后）+ 700ms（推送防抖）
    first = pg.evaluate("""() => {
      const el = document.getElementById('diaryText');
      const fe = el.firstElementChild;
      /* 插到最前面时，原来的首段会被切成「空文本 + 胶囊 + 剩下的字」，
         所以看 firstElementChild，不看 firstChild */
      return {first: fe ? fe.className : '',
              kids: Array.from(el.childNodes).slice(0, 4)
                .map(n => n.nodeType === 1 ? n.className : JSON.stringify(n.textContent))};
    }""")
    ok("H15 拖动时显示插入光标", caret_on, caret_on)
    ok("H15 照片被拖到最前面", first["first"] == "ph-wrap", first["kids"])
    ok("H15 拖完插入光标收掉",
       "on" not in (pg.locator("#dropCaret").get_attribute("class") or ""))
    ok("H15 换位后落库顺序：图在最前",
       any(d == TK and [b.get("type") for b in (bd.get("blocks") or [])][:1] == ["img"]
           for d, bd in st.puts),
       [(d, [b.get("type") for b in (bd.get("blocks") or [])]) for d, bd in st.puts][-2:])

    ok("H15 无脚本错误", not errs, errs)


def case_home_editor_insert(p, ctx):
    """H16 「落在光标处」与两条外部入口：粘贴图片 / 点「+ 加照片」/ 拖文件进日记区。

    点「+ 加照片」这个 div 会让编辑区失焦、选区被浏览器挪走，所以按钮改成
    **pointerdown 先兜一次选区**（V2-116）。于是这里有两种情形，都要锁住：
      · 从没在编辑区放过光标 → 没有可兜的，落末尾；
      · 光标在正文里 → 落在光标处（见 `home_editor_caret` / H17）。
    """
    st = Stub(diaries={TK: {"blocks": [
        {"type": "text", "value": "开头一句话。"},
        {"type": "text", "value": "结尾一句话。"},
    ]}})
    pg, errs = open_page(ctx, st)

    # ---- 1) 点「+ 加照片」：此刻还没记住过光标（见 docstring / V2-115），落在末尾 ----
    pg.locator(".photo-add").first.click()
    pg.wait_for_timeout(200)
    pg.locator("#photoInput").set_input_files(PHOTO_FILE)
    pg.wait_for_timeout(1800)
    tail = pg.evaluate("""() => {
      const el = document.getElementById('diaryText');
      const last = el.lastElementChild;
      return {n: el.querySelectorAll('.ph-wrap').length,
              lastIsChip: !!(last && last.classList.contains('ph-wrap'))};
    }""")
    ok("H16 点按钮加图（现状：没有记过光标就落在末尾）",
       tail["n"] == 1 and tail["lastIsChip"], tail)

    # ---- 2) 粘贴图片：光标在编辑区里，落点跟着光标 ----
    pg.evaluate("""() => {
      const el = document.getElementById('diaryText');
      el.focus();
      const t = el.firstChild;
      const r = document.createRange();
      r.setStart(t, 3); r.collapse(true);
      const s = window.getSelection(); s.removeAllRanges(); s.addRange(r);
    }""")
    pg.evaluate("""async () => {
      const c = document.createElement('canvas'); c.width = 12; c.height = 12;
      const g = c.getContext('2d'); g.fillStyle = '#c33'; g.fillRect(0, 0, 12, 12);
      const blob = await new Promise(r => c.toBlob(r, 'image/png'));
      const file = new File([blob], 'shot.png', {type: 'image/png'});
      const dt = new DataTransfer(); dt.items.add(file);
      const ev = new ClipboardEvent('paste', {bubbles: true, cancelable: true});
      Object.defineProperty(ev, 'clipboardData', {value: dt});
      document.getElementById('diaryText').dispatchEvent(ev);
    }""")
    pg.wait_for_timeout(2000)
    idx = pg.evaluate("""() => {
      const el = document.getElementById('diaryText');
      const chip = el.querySelector('.ph-wrap');
      return {n: el.querySelectorAll('.ph-wrap').length,
              chip: chip ? Array.prototype.indexOf.call(el.childNodes, chip) : -1,
              head: String((el.firstChild && el.firstChild.textContent) || '')};
    }""")
    ok("H16 粘贴图片变成胶囊", idx["n"] == 2, idx)
    ok("H16 粘贴的图落在光标处（第一段被切成两半）",
       idx["chip"] == 1 and idx["head"] == "开头一", idx)
    ok("H16 光标后面的字还在", "句话。" in pg.locator("#diaryText").inner_text())

    # ---- 3) 把文件直接拖进日记区 ----
    before2 = pg.locator("#diaryText .ph-wrap").count()
    pg.evaluate("""async () => {
      const c = document.createElement('canvas'); c.width = 12; c.height = 12;
      const g = c.getContext('2d'); g.fillStyle = '#3c3'; g.fillRect(0, 0, 12, 12);
      const blob = await new Promise(r => c.toBlob(r, 'image/png'));
      const file = new File([blob], 'drop.png', {type: 'image/png'});
      const dt = new DataTransfer(); dt.items.add(file);
      const zone = document.querySelector('.diary-strip');
      zone.dispatchEvent(new DragEvent('drop', {bubbles: true, cancelable: true, dataTransfer: dt}));
    }""")
    pg.wait_for_timeout(2000)
    ok("H16 拖文件进日记区也能加图", pg.locator("#diaryText .ph-wrap").count() == before2 + 1,
       pg.locator("#diaryText .ph-wrap").count())
    ok("H16 无脚本错误", not errs, errs)


def case_home_editor_caret(p, ctx):
    """H17 点「+ 加照片」按钮后，照片要落在光标处（V2-116 的修法验证）。

    按钮是个 div，点下去编辑区就失焦、选区被浏览器挪走。修法是**在 pointerdown
    就先记一次选区**（那时焦点还在编辑区）。所以这里必须用真的鼠标点击
    （locator.click 会派发 pointerdown / mousedown），不能直接 dispatch click。
    """
    st = Stub(diaries={TK: {"blocks": [
        {"type": "text", "value": "开头一句话。"},
        {"type": "text", "value": "结尾一句话。"},
    ]}})
    pg, errs = open_page(ctx, st)

    pg.evaluate("""() => {
      const el = document.getElementById('diaryText');
      el.focus();
      const t = el.firstChild;
      const r = document.createRange();
      r.setStart(t, 3); r.collapse(true);
      const s = window.getSelection(); s.removeAllRanges(); s.addRange(r);
    }""")
    pg.locator(".photo-add").first.click()          # 真点击：pointerdown → 失焦 → click
    pg.wait_for_timeout(200)
    pg.locator("#photoInput").set_input_files(PHOTO_FILE)
    pg.wait_for_timeout(1800)

    got = pg.evaluate("""() => {
      const el = document.getElementById('diaryText');
      const chip = el.querySelector('.ph-wrap');
      return {n: el.querySelectorAll('.ph-wrap').length,
              chip: chip ? Array.prototype.indexOf.call(el.childNodes, chip) : -1,
              head: String((el.firstChild && el.firstChild.textContent) || '')};
    }""")
    ok("H17 点按钮加的照片落在光标处（第一段被切成两半）",
       got["n"] == 1 and got["chip"] == 1 and got["head"] == "开头一", got)
    ok("H17 光标后面的字没被吃掉", "句话。" in pg.locator("#diaryText").inner_text())
    ok("H17 无脚本错误", not errs, errs)


def case_home_topbar(p, ctx):
    st = Stub()
    pg, errs = open_page(ctx, st)
    pg.locator("#prevDay").click()
    pg.wait_for_timeout(400)
    ok("H12 前一天：顶栏 -1 天", pg.locator("#dateMain").inner_text() == md(TODAY - timedelta(days=1)),
       pg.locator("#dateMain").inner_text())
    ok("H12 前一天：正文换成昨天的", "昨天去看了银杏" in pg.locator("#diaryText").inner_text())
    pg.locator("#nextDay").click()
    pg.wait_for_timeout(400)
    ok("H12 后一天回到今天", pg.locator("#dateMain").inner_text() == md(TODAY)
       and "今天" in pg.locator("#todayTag").inner_text())
    # 今天再点「后一天」= 未来
    pg.locator("#nextDay").click()
    pg.wait_for_timeout(400)
    nxt = TODAY + timedelta(days=1)
    if nxt.month == TODAY.month:
        ok("H12 今天点后一天给提示、不跳走",
           ("还没到" in pg.locator("#pickWarn").inner_text())
           and pg.locator("#dateMain").inner_text() == md(TODAY),
           pg.locator("#dateMain").inner_text() + " / " + pg.locator("#pickWarn").inner_text())
    else:
        ok("H12 今天是月末，跳过", True, "skip")
    ok("H12 无脚本错误", not errs, errs)


def case_home_create(p, ctx):
    st = Stub(diaries={})
    pg, errs = open_page(ctx, st)
    ok("H13 空日记：默认选幻灯片", "on" in (pg.locator('.mode[data-mode="slide"]').get_attribute("class") or ""))
    pg.locator("#btnCreate").click()
    pg.wait_for_timeout(800)
    ok("H13 空日记点进入创作：留在首页", "hidden" in (pg.locator("#view-create").get_attribute("class") or ""))
    ok("H13 空日记点进入创作：给出原因", "先写" in pg.locator("#pickWarn").inner_text()
       or "日记" in pg.locator("#pickWarn").inner_text(),
       pg.locator("#pickWarn").inner_text())
    edit_ce(pg, pg.locator("#diaryText"), "写了两个字。")
    pg.wait_for_timeout(400)
    pg.locator("#btnCreate").click()
    pg.wait_for_timeout(1200)
    ok("H14 有内容后能进创作页", "hidden" not in (pg.locator("#view-create").get_attribute("class") or ""))
    ok("H14 进创作页后首页高亮", "active" in (pg.locator('.nav a[data-view="home"]').get_attribute("class") or ""))
    ok("H13/H14 无脚本错误", not errs, errs)


# ---------------------------------------------------------------- 日记本
def case_book_base(p, ctx):
    st = Stub()
    pg, errs = open_page(ctx, st)
    to_diary(pg)
    ok("D1 日记本篇数=2", pg.locator("#diaryCount").inner_text() == "2",
       pg.locator("#diaryCount").inner_text())
    ok("D1 两张卡 + 一张「去挑一天」", pg.locator("#diaryGrid .d-card").count() == 3
       and pg.locator("#diaryGrid .d-card.empty").count() == 1)
    first = pg.locator("#diaryGrid .d-card").first.inner_text().replace("\n", " | ")
    _y = TODAY - timedelta(days=1)
    ok("D1 第一张是最近的昨天", ("%02d.%02d" % (_y.month, _y.day)) in first, first[:80])
    ok("D1 卡上有心情与字数", "开心" in first and "26 字" in first, first[:80])
    _d3 = TODAY - timedelta(days=3)
    ok("D1 列表倒序", ("%02d.%02d" % (_d3.month, _d3.day))
       in pg.locator("#diaryGrid .d-card").nth(1).inner_text())
    pg.locator("#diaryGrid .d-card").first.click()
    pg.wait_for_timeout(700)
    ok("D2 点卡进详情", pg.locator("#entryDate").inner_text() == md(TODAY - timedelta(days=1)),
       pg.locator("#entryDate").inner_text())
    ok("D2 详情页两段正文", pg.locator("#entryBody .en-row").count() == 2)
    ok("D2 页头写星期/字数", "字" in pg.locator("#entrySub").inner_text(),
       pg.locator("#entrySub").inner_text())
    ok("D2 日记本 tab 高亮", "active" in (pg.locator('.nav a[data-view="diary"]').get_attribute("class") or ""))
    pg.locator("#entryBack").click()
    pg.wait_for_timeout(600)
    ok("D2 「← 日记本」回到列表", "hidden" not in (pg.locator("#view-diary").get_attribute("class") or ""))
    ok("D2 无脚本错误", not errs, errs)


def case_entry_edit(p, ctx):
    st = Stub()
    pg, errs = open_page(ctx, st)
    to_diary(pg)
    pg.locator("#diaryGrid .d-card").first.click()
    pg.wait_for_timeout(700)
    new = "昨天去看了银杏，叶子黄得发亮。"
    ok("D3 详情页能改字", edit_ce(pg, pg.locator("#entryBody .en-p").first, new))
    pg.locator("#entryDate").click()          # 失焦，触发 commit
    pg.wait_for_timeout(900)
    ok("D3 改完给「改动已存」回执", "改动已存" in pg.locator("#entrySaved").inner_text(),
       pg.locator("#entrySaved").inner_text())
    ok("D3 改动推给后端", any(d == D1 and "发亮" in json.dumps(b, ensure_ascii=False) for d, b in st.puts),
       [(d, len(b.get("blocks") or [])) for d, b in st.puts])
    pg.locator("#entryBack").click()
    pg.wait_for_timeout(600)
    ok("D3 列表摘要跟着变", "发亮" in pg.locator("#diaryGrid .d-card").first.inner_text())
    pg.locator("#diaryGrid .d-card").first.click()
    pg.wait_for_timeout(600)
    ok("D3 重新打开内容还在", "发亮" in pg.locator("#entryBody").inner_text())
    # 加一段
    before = pg.locator("#entryBody .en-row").count()
    pg.locator("#entryAddText").click()
    pg.wait_for_timeout(500)
    ok("D4 加一段后多一行", pg.locator("#entryBody .en-row").count() == before + 1,
       pg.locator("#entryBody .en-row").count())
    ok("D4 新段落拿到焦点",
       "en-p" in (pg.evaluate("() => (document.activeElement||{}).className || ''") or ""),
       pg.evaluate("() => (document.activeElement||{}).className || ''"))
    pg.keyboard.type("晚上在民宿煮了面。")
    pg.wait_for_timeout(700)
    pg.locator("#entryDate").click()
    pg.wait_for_timeout(800)
    pg.locator("#entryBack").click()
    pg.wait_for_timeout(600)
    ok("D4 新段进列表摘要", "煮了面" in pg.locator("#diaryGrid .d-card").first.inner_text(),
       pg.locator("#diaryGrid .d-card").first.inner_text()[:80])
    ok("D3/D4 无脚本错误", not errs, errs)


def case_entry_del(p, ctx):
    st = Stub()
    pg, errs = open_page(ctx, st)
    to_diary(pg)
    pg.locator("#diaryGrid .d-card").first.click()
    pg.wait_for_timeout(700)
    n0 = pg.locator("#entryBody .en-row").count()
    pg.locator("#entryBody .en-row").first.locator(".en-row-del").click()
    pg.wait_for_timeout(600)
    ok("D5 删一段后少一行", pg.locator("#entryBody .en-row").count() == n0 - 1,
       pg.locator("#entryBody .en-row").count())
    ok("D5 给撤销", pg.locator("#toastUndo").count() == 1
       and "撤销" in (pg.locator("#toastUndo").inner_text() or ""),
       pg.locator("#toastUndo").inner_text() if pg.locator("#toastUndo").count() else "none")
    pg.locator("#toastUndo button").click()
    pg.wait_for_timeout(700)
    ok("D5 撤销把段落放回去了", pg.locator("#entryBody .en-row").count() == n0,
       pg.locator("#entryBody .en-row").count())
    ok("D5 内容原样", "银杏" in pg.locator("#entryBody").inner_text())
    ok("D5 无脚本错误", not errs, errs)


def case_entry_move(p, ctx):
    st = Stub()
    pg, errs = open_page(ctx, st)
    to_diary(pg)
    pg.locator("#diaryGrid .d-card:not(.empty)").last.click()   # 三天前那篇（有照片）
    pg.wait_for_timeout(700)
    ok("D6 打开的是有照片那篇", pg.locator("#entryBody .en-photo").count() == 1)
    pg.locator("#entryMove").click()
    pg.wait_for_timeout(400)
    ok("D6 改日期弹窗默认填当天", pg.locator("#enMoveDate").input_value() == D2,
       pg.locator("#enMoveDate").input_value())
    # 撞上已有日记
    pg.locator("#enMoveDate").fill(D1)
    pg.locator("#enMoveDate").dispatch_event("change")
    pg.wait_for_timeout(300)
    ok("D6 撞上已有日记时红字说明", "已经有日记" in pg.locator("#enMoveMsg").inner_text(),
       pg.locator("#enMoveMsg").inner_text())
    pg.locator('#enMoveMask button[data-act="ok"]').click()
    pg.wait_for_timeout(400)
    ok("D6 撞车时不关闭弹窗也不搬", pg.locator("#enMoveMask").count() == 1
       and pg.locator("#entryDate").inner_text() == md(TODAY - timedelta(days=3)),
       pg.locator("#entryDate").inner_text())
    # 挪到空日子
    pg.locator("#enMoveDate").fill(D5)
    pg.locator("#enMoveDate").dispatch_event("change")
    pg.wait_for_timeout(300)
    ok("D6 空日子给绿字预告", "会挪到" in pg.locator("#enMoveMsg").inner_text(),
       pg.locator("#enMoveMsg").inner_text())
    pg.locator('#enMoveMask button[data-act="ok"]').click()
    pg.wait_for_timeout(1000)
    ok("D6 挪完页头日期变了", pg.locator("#entryDate").inner_text() == md(TODAY - timedelta(days=5)),
       pg.locator("#entryDate").inner_text())
    ok("D6 照片跟着搬过去", pg.locator("#entryBody .en-photo").count() == 1)
    pg.locator("#entryBack").click()
    pg.wait_for_timeout(700)
    dates = pg.locator("#diaryGrid .d-card:not(.empty) .d-day").all_inner_texts()
    ok("D6 列表里旧日期消失、新日期出现",
       ("%02d.%02d" % ((TODAY - timedelta(days=3)).month, (TODAY - timedelta(days=3)).day)) not in dates
       and ("%02d.%02d" % ((TODAY - timedelta(days=5)).month, (TODAY - timedelta(days=5)).day)) in dates,
       dates)
    ok("D6 旧行真的删了、新行写进去了", any(d == D5 for d, _ in st.puts) or D5 in st.deletes,
       st.puts[-1][0] if st.puts else "")
    ok("D6 无脚本错误", not errs, errs)


def case_entry_row_drag(p, ctx):
    """D14 详情页「行内拖拽换位」：照片/音视频行的手柄拖动、↑↓ 键盘换位、
    两头边界提示、只有一行时的提示。这组是搬 features/detail.js 之前补的
    （S6 收尾时留的尾巴）—— 拖拽逻辑在 entryRow 里就绑上了，搬渲染必然带走它。"""
    st = Stub(diaries={D1: {"blocks": [
        {"type": "text", "value": "第一段文字。"},
        {"type": "text", "value": "第二段文字。"},
        {"type": "img", "src": "/media/photos/x.jpg", "name": "窗外"},
    ], "mood": "开心"}})
    pg, errs = open_page(ctx, st)
    to_diary(pg)
    pg.locator("#diaryGrid .d-card:not(.empty)").first.click()
    pg.wait_for_timeout(700)

    ok("D14 打开的是三行那篇（两段字 + 一张照片）",
       pg.locator("#entryBody .en-row").count() == 3
       and pg.locator("#entryBody .en-photo").count() == 1,
       pg.locator("#entryBody .en-row").count())
    order0 = pg.eval_on_selector_all(
        "#entryBody .en-row", "els => els.map(e => e.classList.contains('row-photo') ? 'img' : 'text')")
    ok("D14 初始顺序：字、字、图", order0 == ["text", "text", "img"], order0)

    # ---- 1) 指针拖动：把照片从最后一行拖到最上面 ----
    handle = pg.locator('#entryBody .en-row[data-bi="2"] .en-drag')
    hb = handle.bounding_box()
    first = pg.locator("#entryBody .en-row").first.bounding_box()
    pg.mouse.move(hb["x"] + hb["width"] / 2, hb["y"] + hb["height"] / 2)
    pg.mouse.down()
    pg.mouse.move(first["x"] + 40, first["y"] + 4, steps=8)
    pg.wait_for_timeout(150)
    ok("D14 拖动中有插入线", pg.locator("#entryBody .en-drop").count() == 1,
       pg.locator("#entryBody .en-drop").count())
    ok("D14 拖动中这一行半透明、整块进重排态",
       "dragging" in (pg.locator('#entryBody .en-row[data-bi="2"]').get_attribute("class") or "")
       and "reordering" in (pg.locator("#entryBody").get_attribute("class") or ""),
       pg.locator("#entryBody").get_attribute("class"))
    pg.mouse.up()
    pg.wait_for_timeout(900)

    order1 = pg.eval_on_selector_all(
        "#entryBody .en-row", "els => els.map(e => e.classList.contains('row-photo') ? 'img' : 'text')")
    ok("D14 松手后照片到了第一行", order1 == ["img", "text", "text"], order1)
    ok("D14 拖动结束后插入线收掉、重排态退掉",
       pg.locator("#entryBody .en-drop").count() == 0
       and "reordering" not in (pg.locator("#entryBody").get_attribute("class") or ""))
    ok("D14 两段文字原样、顺序没乱",
       "第一段文字" in pg.locator('#entryBody .en-row[data-bi="1"]').inner_text()
       and "第二段文字" in pg.locator('#entryBody .en-row[data-bi="2"]').inner_text(),
       pg.locator("#entryBody").inner_text().replace("\n", " | ")[:70])
    ok("D14 换位结果推给后端（img 排第一）",
       any(d == D1 and [b.get("type") for b in (bd.get("blocks") or [])][:1] == ["img"]
           for d, bd in st.puts),
       [(d, [b.get("type") for b in (bd.get("blocks") or [])]) for d, bd in st.puts][-2:])

    # ---- 2) 键盘：手柄聚焦后按 ↓ 换一行 ----
    pg.locator('#entryBody .en-row[data-bi="0"] .en-drag').focus()
    pg.keyboard.press("ArrowDown")
    pg.wait_for_timeout(700)
    order2 = pg.eval_on_selector_all(
        "#entryBody .en-row", "els => els.map(e => e.classList.contains('row-photo') ? 'img' : 'text')")
    ok("D14 手柄按 ↓ 往下换一行", order2 == ["text", "img", "text"], order2)
    ok("D14 换位后焦点还在手柄上（能连着按）",
       pg.evaluate("() => (document.activeElement||{}).className || ''").find("en-drag") >= 0,
       pg.evaluate("() => (document.activeElement||{}).className || ''"))

    # ---- 3) 两头边界：焦点还在手柄上，再按一次到底，第三次给提示 ----
    pg.keyboard.press("ArrowDown")
    pg.wait_for_timeout(600)
    order3 = pg.eval_on_selector_all(
        "#entryBody .en-row", "els => els.map(e => e.classList.contains('row-photo') ? 'img' : 'text')")
    ok("D14 再按 ↓ 照片到最下面", order3 == ["text", "text", "img"], order3)
    pg.keyboard.press("ArrowDown")
    pg.wait_for_timeout(400)
    ok("D14 已经在最下面时给提示、不乱动",
       "已经在最下面" in (pg.locator("#toastNote").inner_text() or "")
       and pg.eval_on_selector_all(
           "#entryBody .en-row",
           "els => els.map(e => e.classList.contains('row-photo') ? 'img' : 'text')") == ["text", "text", "img"],
       pg.locator("#toastNote").inner_text() if pg.locator("#toastNote").count() else "none")

    ok("D14 无脚本错误", not errs, errs)


def case_entry_row_drag_one(p, ctx):
    """D15 只有一行时拖手柄：给一句「不用挪」，不能进入重排态。"""
    st = Stub(diaries={D1: {"blocks": [
        {"type": "img", "src": "/media/photos/only.jpg", "name": "唯一一张"},
    ]}})
    pg, errs = open_page(ctx, st)
    to_diary(pg)
    pg.locator("#diaryGrid .d-card:not(.empty)").first.click()
    pg.wait_for_timeout(700)
    ok("D15 只有一行照片", pg.locator("#entryBody .en-row").count() == 1)
    hb = pg.locator("#entryBody .en-drag").bounding_box()
    pg.mouse.move(hb["x"] + hb["width"] / 2, hb["y"] + hb["height"] / 2)
    pg.mouse.down()
    pg.mouse.move(hb["x"] + 30, hb["y"] - 60, steps=5)
    pg.wait_for_timeout(200)
    ok("D15 单行拖动给提示", "只此一行" in (pg.locator("#toastNote").inner_text() or ""),
       pg.locator("#toastNote").inner_text() if pg.locator("#toastNote").count() else "none")
    ok("D15 单行拖动不进重排态、不出插入线",
       "reordering" not in (pg.locator("#entryBody").get_attribute("class") or "")
       and pg.locator("#entryBody .en-drop").count() == 0,
       pg.locator("#entryBody").get_attribute("class"))
    pg.mouse.up()
    pg.wait_for_timeout(200)
    ok("D15 照片还在、没丢", pg.locator("#entryBody .en-photo").count() == 1)
    ok("D15 无脚本错误", not errs, errs)


def case_entry_delete(p, ctx):
    st = Stub()
    pg, errs = open_page(ctx, st)
    to_diary(pg)
    pg.locator("#diaryGrid .d-card").first.click()
    pg.wait_for_timeout(700)
    pg.locator("#entryDel").click()
    pg.wait_for_timeout(400)
    ok("D7 删除前有确认框", pg.locator("#enAskMask").count() == 1
       and "删掉" in pg.locator("#enAskMask").inner_text(),
       pg.locator("#enAskMask").inner_text()[:60] if pg.locator("#enAskMask").count() else "none")
    pg.locator('#enAskMask button[data-act="cancel"]').click()
    pg.wait_for_timeout(300)
    ok("D7 「再想想」就不删", pg.locator("#enAskMask").count() == 0
       and "entries" not in "" and pg.locator("#entryDate").count() == 1)
    pg.locator("#entryDel").click()
    pg.wait_for_timeout(400)
    pg.locator('#enAskMask button[data-act="ok"]').click()
    pg.wait_for_timeout(900)
    ok("D7 删除后回列表", "hidden" not in (pg.locator("#view-diary").get_attribute("class") or ""))
    ok("D7 篇数 -1", pg.locator("#diaryCount").inner_text() == "1",
       pg.locator("#diaryCount").inner_text())
    ok("D7 后端也删了", D1 in st.deletes, st.deletes)
    to_home(pg)
    _n7d = seedsIn(TODAY.year, TODAY.month) - (1 if str(D1).startswith(TK[:7]) else 0)
    ok("D7 首页绿点跟着少一个", pg.locator("#days .day.wrote").count() == _n7d,
       "%d（期望 %d）" % (pg.locator("#days .day.wrote").count(), _n7d))
    ok("D7 无脚本错误", not errs, errs)


def case_book_pick(p, ctx):
    st = Stub()
    # 今天也写一篇，凑够 3 篇
    st.diaries[TK] = {"blocks": [{"type": "text", "value": "今天补记一句。"}], "mood": None}
    pg, errs = open_page(ctx, st)
    to_diary(pg)
    ok("D8 三篇", pg.locator("#diaryCount").inner_text() == "3")
    pg.locator("#pickToggle").click()
    pg.wait_for_timeout(500)
    ok("D8 进选择模式：按钮变「完成」", pg.locator("#pickToggle").inner_text().strip() == "完成")
    ok("D8 批量条浮出来", pg.locator("#pickBarBox").is_visible())
    ok("D8 不在选择模式时不出「去挑一天」", pg.locator("#diaryGrid .d-card.empty").count() == 0)
    ok("D8 没勾时删除按钮禁用", pg.locator("#pickDelete").is_disabled())
    pg.locator("#diaryGrid .d-card").nth(0).click()
    pg.locator("#diaryGrid .d-card").nth(1).click()
    pg.wait_for_timeout(400)
    ok("D8 勾两篇计数对", "已选 2 篇" in pg.locator("#pickCountText").inner_text().replace("\n", ""),
       pg.locator("#pickCountText").inner_text().replace("\n", ""))
    ok("D8 删除按钮文案跟着变", "删除这 2 篇" in pg.locator("#pickDelete").inner_text(),
       pg.locator("#pickDelete").inner_text())
    pg.locator("#pickDelete").click()
    pg.wait_for_timeout(400)
    ok("D8 批量删除也先确认", pg.locator("#enAskMask").count() == 1
       and "删掉这 2 篇" in pg.locator("#enAskMask").inner_text())
    pg.locator('#enAskMask button[data-act="ok"]').click()
    pg.wait_for_timeout(900)
    ok("D8 删完剩 1 篇", pg.locator("#diaryCount").inner_text() == "1",
       pg.locator("#diaryCount").inner_text())
    ok("D8 删完自动退出选择模式", pg.locator("#pickBarBox").is_hidden())
    ok("D8 前端把两次删除都发了", len(st.deletes) >= 2, st.deletes)
    # 全选 / 全不选
    pg.locator("#pickToggle").click()
    pg.wait_for_timeout(400)
    pg.locator("#pickAll").click()
    pg.wait_for_timeout(400)
    n = pg.locator("#diaryGrid .d-card:not(.empty)").count()
    ok("D9 全选勾上所有篇", "已选 %d 篇" % n in pg.locator("#pickCountText").inner_text().replace("\n", ""),
       pg.locator("#pickCountText").inner_text().replace("\n", ""))
    pg.locator("#pickAll").click()
    pg.wait_for_timeout(400)
    ok("D9 再点一次全不选", "已选 0 篇" in pg.locator("#pickCountText").inner_text().replace("\n", ""),
       pg.locator("#pickCountText").inner_text().replace("\n", ""))
    ok("D8/D9 无脚本错误", not errs, errs)


def case_new_entry(p, ctx):
    st = Stub(diaries={D2: SEED[D2]})       # 今天没有
    pg, errs = open_page(ctx, st)
    to_diary(pg)
    pg.locator("#newEntry").click()
    pg.wait_for_timeout(900)
    ok("D10 写一篇：回到首页", "hidden" not in (pg.locator("#view-home").get_attribute("class") or ""))
    ok("D10 写一篇：选中今天", pg.locator("#dateMain").inner_text() == md(TODAY))
    ok("D10 写一篇：光标已经在正文里",
       pg.evaluate("() => (document.activeElement||{}).id || ''") == "diaryText",
       pg.evaluate("() => (document.activeElement||{}).id || ''"))
    # 今天已经有一篇时
    edit_ce(pg, pg.locator("#diaryText"), "今天写过了。")
    pg.locator("#btnSaveDiary").click()
    pg.wait_for_timeout(800)
    to_diary(pg)
    pg.locator("#newEntry").click()
    pg.wait_for_timeout(800)
    ok("D10 今天已有：回首页并说明", "hidden" not in (pg.locator("#view-home").get_attribute("class") or "")
       and "已经有一篇" in (pg.locator("#toastNote").inner_text() if pg.locator("#toastNote").count() else ""),
       pg.locator("#toastNote").inner_text() if pg.locator("#toastNote").count() else "no toast")
    ok("D10 无脚本错误", not errs, errs)


def case_entry_rich(p, ctx):
    st = Stub()
    pg, errs = open_page(ctx, st)
    to_diary(pg)
    pg.locator("#diaryGrid .d-card").first.click()
    pg.wait_for_timeout(700)
    ed = pg.locator("#entryBody .en-p").first
    ed.click()
    pg.keyboard.press("Control+a")
    pg.wait_for_timeout(200)
    btn = pg.locator("#entryTools button", has_text="B").first
    if btn.count() == 0:
        btn = pg.locator("#entryTools button").first
    btn.click()
    pg.wait_for_timeout(700)
    html = ed.inner_html()
    ok("D11 详情页能加粗", ("<b" in html) or ("font-weight" in html), html[:120])
    pg.locator("#entryBack").click()
    pg.wait_for_timeout(700)
    pg.locator("#diaryGrid .d-card").first.click()
    pg.wait_for_timeout(700)
    html2 = pg.locator("#entryBody .en-p").first.inner_html()
    ok("D11 重开这一页加粗还在", ("<b" in html2) or ("font-weight" in html2), html2[:120])
    ok("D11 已经落库", any(d == D1 and ("font-weight" in json.dumps(b, ensure_ascii=False)
                                        or "<b" in json.dumps(b, ensure_ascii=False)) for d, b in st.puts),
       [(d, "rich" in json.dumps(b, ensure_ascii=False)) for d, b in st.puts])
    ok("D11 无脚本错误", not errs, errs)


def case_entry_photo(p, ctx):
    st = Stub()
    pg, errs = open_page(ctx, st)
    to_diary(pg)
    pg.locator("#diaryGrid .d-card:not(.empty)").last.click()   # 有照片那篇
    pg.wait_for_timeout(700)
    ok("D12 有照片的行", pg.locator("#entryBody .en-photo").count() == 1)
    pg.locator('#entryBody .en-ph-btn[data-act="del"]').click()
    pg.wait_for_timeout(700)
    ok("D12 删掉照片", pg.locator("#entryBody .en-photo").count() == 0)
    ok("D12 照片删完还有文字，篇还在", pg.locator("#entryBody .en-p").count() >= 1)
    pg.locator("#toastUndo button").click()
    pg.wait_for_timeout(700)
    ok("D12 撤销把照片放回来", pg.locator("#entryBody .en-photo").count() == 1)
    # 加一张
    pg.locator("#entryPhotoInput").set_input_files(PHOTO_FILE)
    pg.wait_for_timeout(1600)
    ok("D12 能加一张照片", pg.locator("#entryBody .en-photo").count() == 2,
       pg.locator("#entryBody .en-photo").count())
    ok("D12 无脚本错误", not errs, errs)


def case_entry_av(p, ctx):
    """P1 新能力走查：上传语音、提取文字的「留 / 删」两分支、
    纯录音日记不被判空（dayHasContent 认 audio.src）、无音轨视频给提示。
    桩按真实接口实现并留证据（V2-76）：uploads / transcribes 都有记录。"""
    st = Stub()
    pg, errs = open_page(ctx, st)
    to_diary(pg)
    pg.locator("#diaryGrid .d-card:not(.empty)").first.click()     # D1 那篇
    pg.wait_for_timeout(700)

    # 1) 加一段语音
    pg.locator("#entryAudioInput").set_input_files(AUDIO_FILE)
    pg.wait_for_timeout(1400)
    ok("D13 语音块出现（audio 播放器）",
       pg.locator("#entryBody .en-av audio").count() == 1,
       pg.locator("#entryBody .en-av").count())
    ok("D13 真的发过 /api/upload/audio", "audio" in st.uploads, st.uploads)
    ok("D13 PUT 里带着 audio 块",
       any(any(b.get("type") == "audio" for b in (bd.get("blocks") or []))
           for d, bd in st.puts if d == D1),
       [(d, [b.get("type") for b in (bd.get("blocks") or [])]) for d, bd in st.puts][-2:])

    # 2) 提取文字 → 弹「留着 / 删掉」→ 点「删掉（只留文字）」
    pg.locator("#entryBody .en-av [data-act=trans]").click()
    pg.wait_for_timeout(1000)
    ok("D13 转录请求带的 src 是块里的地址",
       st.transcribes and st.transcribes[-1].get("src") == "/media/audio/qa_a.mp3",
       st.transcribes)
    ok("D13 识别出的文字插到下面", "樱花" in pg.locator("#entryBody").inner_text(),
       pg.locator("#entryBody").inner_text()[-60:])
    ok("D13 弹「留着 / 删掉」", pg.locator("#enAskMask").count() == 1
       and "删掉（只留文字）" in pg.locator("#enAskMask").inner_text(),
       pg.locator("#enAskMask").inner_text() if pg.locator("#enAskMask").count() else "no mask")
    pg.locator("#enAskMask [data-act=cancel]").click()
    pg.wait_for_timeout(900)
    ok("D13 删掉分支：块没了、文字还在",
       pg.locator("#entryBody .en-av").count() == 0
       and "樱花" in pg.locator("#entryBody").inner_text(),
       "av=%d" % pg.locator("#entryBody .en-av").count())

    # 3) 再传一段 → 这次点「留着（默认）」
    pg.locator("#entryAudioInput").set_input_files(AUDIO_FILE)
    pg.wait_for_timeout(1400)
    pg.locator("#entryBody .en-av [data-act=trans]").click()
    pg.wait_for_timeout(1000)
    pg.locator("#enAskMask [data-act=ok]").click()
    pg.wait_for_timeout(700)
    ok("D13 留着分支：块还在", pg.locator("#entryBody .en-av").count() == 1,
       pg.locator("#entryBody .en-av").count())

    # 4) 清空文字 → 纯录音日记：这篇不该被判空，刷新仍在、日历仍有绿点
    for i in range(pg.locator("#entryBody .en-p").count()):
        ed = pg.locator("#entryBody .en-p").nth(i)
        ed.click()
        pg.keyboard.press("Control+a")
        pg.keyboard.press("Delete")
        pg.locator("#entryDate").click()      # 失焦触发 commit
        pg.wait_for_timeout(600)
    pg.locator("#entryBack").click()
    pg.wait_for_timeout(900)
    # 月初（如 12-01 跑）时 D1 在上个月，日历当前只画本月，那格根本不在 DOM 里：
    # 先回首页翻到 D1 所在的月份，再查绿点，否则必定 30 秒超时（V2-94）
    if D1[:7] != TODAY.strftime("%Y-%m"):
        pg.locator('.nav a[data-view="home"]').click()
        pg.wait_for_timeout(400)
        pg.locator("#calPrev").click()
        pg.wait_for_timeout(500)
    ok("D13 纯录音日记还在列表里",
       "wrote" in (daycell(pg, D1).get_attribute("class") or ""),
       daycell(pg, D1).get_attribute("class"))
    pg.locator('.nav a[data-view="diary"]').click()
    pg.wait_for_timeout(700)
    pg.locator("#diaryGrid .d-card:not(.empty)").first.click()
    pg.wait_for_timeout(800)
    ok("D13 刷新后录音块还在", pg.locator("#entryBody .en-av audio").count() == 1,
       pg.locator("#entryBody .en-av").count())

    # 5) 无音轨视频 → 后端 400，前端要说明白为什么
    st.mute_video = True
    pg.locator("#entryVideoInput").set_input_files(VIDEO_FILE)
    pg.wait_for_timeout(1400)
    ok("D13 无音轨视频给提示", pg.locator("#toastNote").count() > 0
       and "没有声音" in (pg.locator("#toastNote").inner_text() or ""),
       pg.locator("#toastNote").inner_text() if pg.locator("#toastNote").count() else "no toast")
    ok("D13 无音轨视频没有塞进正文", pg.locator("#entryBody .en-av.is-video").count() == 0)
    # 上面的 400 是桩**故意**返回的（测的就是这个分支），不算脚本/请求错误
    real_errs = [e for e in errs if "upload/video" not in e]
    ok("D13 无脚本错误", not real_errs, real_errs)


def case_home_av(p, ctx):
    """首页正文三入口（用户 2026-11-30 补充需求）：＋加语音 / ＋加视频 / 🎙说一段。
    chip 与照片同一套：插光标、× 移除、刷新仍在；口述面板能开能录。"""
    st = Stub()
    pg, errs = open_page(ctx, st)
    pg.locator("#diaryText").click()
    pg.keyboard.type("今天想用语音记两笔。")
    pg.wait_for_timeout(400)

    # 1) ＋加语音：chip 插进正文、BLOCKS 里真的有 audio 块、刷新仍在
    pg.locator("#photoRow .photo-add", has_text="加语音").click()
    pg.wait_for_timeout(300)
    pg.locator("#homeAudioInput").set_input_files(AUDIO_FILE)
    pg.wait_for_timeout(1500)
    ok("H14 首页语音 chip 插入", pg.locator("#diaryText .av-wrap.av-audio").count() == 1,
       pg.locator("#diaryText .av-wrap").count())
    ok("H14 PUT 里带着 audio 块",
       any(any(b.get("type") == "audio" for b in (bd.get("blocks") or []))
           for d, bd in st.puts if d == TK),
       [(d, [b.get("type") for b in (bd.get("blocks") or [])]) for d, bd in st.puts][-2:])
    pg.reload(wait_until="load")
    pg.wait_for_timeout(1600)
    ok("H14 刷新后 chip 还在", pg.locator("#diaryText .av-wrap.av-audio").count() == 1,
       pg.locator("#diaryText .av-wrap").count())

    # 2) 🎙说一段：面板弹出、能开始录、录完出现第二个 chip
    pg.locator("#photoRow .photo-add", has_text="说一段").click()
    pg.wait_for_timeout(500)
    m = pg.locator("#recMask")
    ok("H14 口述面板弹出", m.count() == 1)
    if m.count():
        m.locator("[data-act=start]").click()
        pg.wait_for_timeout(900)
        ok("H14 点开始后状态变成在录",
           "正在录" in (pg.locator("#recState").inner_text() or ""),
           pg.locator("#recState").inner_text() if pg.locator("#recState").count() else "面板没了")
        m.locator("[data-act=stop]").click()
        for _ in range(15):
            pg.wait_for_timeout(700)
            if pg.locator("#recMask").count() == 0:
                break
        ok("H14 录完出现第二个 chip", pg.locator("#diaryText .av-wrap").count() == 2,
           pg.locator("#diaryText .av-wrap").count())
        # 口述自动转文字（用户 2026-11-30 追加）：录完不用点任何东西，文字直接进正文
        ok("H14 录完自动转文字进正文",
           "樱花开了" in pg.locator("#diaryText").inner_text(),
           pg.locator("#diaryText").inner_text()[-70:])
        ok("H14 两个胶囊都带「转字」按钮",
           pg.locator("#diaryText .av-wrap .av-tt").count() == 2,
           pg.locator("#diaryText .av-wrap .av-tt").count())
    ok("H14 无脚本错误", not errs, errs[:3])


def case_save_reload(p, ctx):
    """J1 「已保存」是一句承诺：点完按钮立刻刷新，内容必须还在。
    保存按钮只排了一个 700ms 的防抖推送，这中间刷新 = 服务端没有、本地被覆盖。"""
    st = Stub()
    pg, errs = open_page(ctx, st)
    txt = "刚写完就刷新，看看还在不在。"
    ok("J1 先写字", edit_ce(pg, pg.locator("#diaryText"), txt))
    pg.locator("#btnSaveDiary").click()
    pg.reload(wait_until="load")          # 不等防抖，模拟「点完就刷新」
    pg.wait_for_timeout(1600)
    ok("J1 保存后立刻刷新，内容还在", txt in pg.locator("#diaryText").inner_text(),
       pg.locator("#diaryText").inner_text()[:40] or "(空)")
    ok("J1 服务端真的收到这一篇", any(d == TK for d, _ in st.puts), st.puts)
    ok("J1 无脚本错误", not errs, errs)


def case_entry_clear(p, ctx):
    """J2 详情页把每一段都清空：没有心情的篇不该继续占着日记本。
    （有心情的篇要留着 —— 心情本身就是一条记录，见 J2b。）"""
    st = Stub(diaries={D1: {"blocks": [
        {"type": "text", "value": "第一段。"},
        {"type": "text", "value": "第二段。"}]}})
    pg, errs = open_page(ctx, st)
    to_diary(pg)
    pg.locator("#diaryGrid .d-card").first.click()
    pg.wait_for_timeout(700)
    n = pg.locator("#entryBody .en-p").count()
    for i in range(n):
        ed = pg.locator("#entryBody .en-p").nth(i)
        ed.click()
        pg.keyboard.press("Control+a")
        pg.keyboard.press("Delete")
        pg.locator("#entryDate").click()      # 失焦触发 commit
        pg.wait_for_timeout(650)
    pg.locator("#entryBack").click()
    pg.wait_for_timeout(800)
    ok("J2 清空后这一篇不在列表里", pg.locator("#diaryCount").inner_text() == "0",
       pg.locator("#diaryCount").inner_text())
    ok("J2 清空后有提示", pg.locator("#toastNote").count() > 0
       and "清空" in pg.locator("#toastNote").inner_text(),
       pg.locator("#toastNote").inner_text() if pg.locator("#toastNote").count() else "no toast")
    to_home(pg)
    ok("J2 日历上那天不再有绿点", "wrote" not in (daycell(pg, D1).get_attribute("class") or ""),
       daycell(pg, D1).get_attribute("class"))
    ok("J2 后端也删了这一行", D1 in st.deletes, st.deletes)
    ok("J2 无脚本错误", not errs, errs)


def case_clear_keeps_mood(p, ctx):
    """J2b 只清文字、留着心情：这篇要留着，并说清「没有配字」。"""
    st = Stub(diaries={D1: {"blocks": [{"type": "text", "value": "一句话。"}], "mood": "开心"}})
    pg, errs = open_page(ctx, st)
    to_diary(pg)
    pg.locator("#diaryGrid .d-card").first.click()
    pg.wait_for_timeout(700)
    ed = pg.locator("#entryBody .en-p").first
    ed.click()
    pg.keyboard.press("Control+a")
    pg.keyboard.press("Delete")
    pg.locator("#entryDate").click()
    pg.wait_for_timeout(800)
    pg.locator("#entryBack").click()
    pg.wait_for_timeout(800)
    ok("J2b 有心情就还留在日记本", pg.locator("#diaryCount").inner_text() == "1",
       pg.locator("#diaryCount").inner_text())
    ok("J2b 卡片说明只有心情", "没有配字" in pg.locator("#diaryGrid .d-card").first.inner_text()
       or "0 字" in pg.locator("#diaryGrid .d-card").first.inner_text(),
       pg.locator("#diaryGrid .d-card").first.inner_text()[:80].replace("\n", " | "))
    ok("J2b 无脚本错误", not errs, errs)


def case_narrow(p, ctx):
    """J3 手机宽度（430）：三个页面都不许横向溢出。"""
    st = Stub()
    pg, errs = open_page(ctx, st)
    pg.set_viewport_size({"width": 430, "height": 900})
    pg.wait_for_timeout(600)

    def over(tag):
        w, sw = pg.evaluate("() => [innerWidth, document.documentElement.scrollWidth]")
        ok("J3 %s 不横向溢出" % tag, sw <= w + 1, "%s / %s" % (sw, w))
        return w, sw

    over("首页")
    to_diary(pg)
    over("日记本")
    pg.locator("#diaryGrid .d-card").first.click()
    pg.wait_for_timeout(700)
    over("日记详情")
    pg.locator("#entryBack").click()
    pg.wait_for_timeout(500)
    to_home(pg)
    # 日历 7 列不能挤出去
    box = pg.locator("#days").bounding_box()
    ok("J3 日历在本屏内", box and box["x"] >= 0 and box["x"] + box["width"] <= 431,
       box and (round(box["x"]), round(box["width"])))
    ok("J3 无脚本错误", not errs, errs)


def case_long_text(p, ctx):
    """J4 超长的一篇文章：卡片不能把网格撑破。"""
    long_txt = "今天" + "走了很久的山路，" * 40
    st = Stub(diaries={D1: {"blocks": [{"type": "text", "value": long_txt}], "mood": "开心"}})
    pg, errs = open_page(ctx, st)
    to_diary(pg)
    grid = pg.locator("#diaryGrid").bounding_box()
    card = pg.locator("#diaryGrid .d-card").first.bounding_box()
    doc = pg.evaluate("() => [innerWidth, document.documentElement.scrollWidth]")
    ok("J4 长文卡片不超出网格", card and grid and card["x"] + card["width"] <= grid["x"] + grid["width"] + 1,
       (card and round(card["width"]), grid and round(grid["width"])))
    ok("J4 页面不横向溢出", doc[1] <= doc[0] + 1, doc)
    ok("J4 摘要有截断（最多 3 行）", pg.locator("#diaryGrid .d-card .d-excerpt").first.evaluate(
        "e => e.getBoundingClientRect().height <= 13 * 1.8 * 3 + 2"),
       pg.locator("#diaryGrid .d-card .d-excerpt").first.evaluate(
           "e => [Math.round(e.getBoundingClientRect().height), e.scrollHeight, e.clientHeight]"))
    pg.locator("#diaryGrid .d-card").first.click()
    pg.wait_for_timeout(600)
    doc2 = pg.evaluate("() => [innerWidth, document.documentElement.scrollWidth]")
    ok("J4 详情页长文不溢出", doc2[1] <= doc2[0] + 1, doc2)
    ok("J4 无脚本错误", not errs, errs)


def case_entry_to_home(p, ctx):
    """J6 详情页「去首页出片」：回首页、选中这一天、正文对得上。"""
    st = Stub()
    pg, errs = open_page(ctx, st)
    to_diary(pg)
    pg.locator("#diaryGrid .d-card:not(.empty)").last.click()
    pg.wait_for_timeout(700)
    pg.locator("#entryEdit").click()
    pg.wait_for_timeout(900)
    ok("J6 回到首页", "hidden" not in (pg.locator("#view-home").get_attribute("class") or ""))
    ok("J6 选中的是刚才那篇的日期", pg.locator("#dateMain").inner_text() == md(TODAY - timedelta(days=3)),
       pg.locator("#dateMain").inner_text())
    ok("J6 正文就是那篇", "三天前下雨" in pg.locator("#diaryText").inner_text(),
       pg.locator("#diaryText").inner_text()[:40])
    ok("J6 无脚本错误", not errs, errs)


def case_book_empty(p, ctx):
    """J7 一篇都没有时，日记本不能是白板。"""
    st = Stub(diaries={})
    pg, errs = open_page(ctx, st)
    to_diary(pg)
    ok("J7 篇数是 0", pg.locator("#diaryCount").inner_text() == "0",
       pg.locator("#diaryCount").inner_text())
    ok("J7 只有一张「去挑一天」卡", pg.locator("#diaryGrid .d-card").count() == 1
       and pg.locator("#diaryGrid .d-card.empty").count() == 1)
    ok("J7 空状态有说明", "没记的日子" in pg.locator("#diaryGrid").inner_text(),
       pg.locator("#diaryGrid").inner_text()[:60])
    pg.locator("#diaryGrid .d-card.empty").click()
    pg.wait_for_timeout(700)
    ok("J7 点空卡回首页", "hidden" not in (pg.locator("#view-home").get_attribute("class") or ""))
    ok("J7 无脚本错误", not errs, errs)


def case_cal_year(p, ctx):
    """J8 一直往前翻：跨年标题要带年份，翻回来还能对上。"""
    st = Stub()
    pg, errs = open_page(ctx, st)
    for _ in range(12):
        pg.locator("#calPrev").click()
        pg.wait_for_timeout(120)
    title = pg.locator("#calTitle").inner_text()
    ok("J8 翻 12 个月到去年同月", title == "%s %d" % (CN_MONTH[TODAY.month - 1], TODAY.year - 1), title)
    ok("J8 还能翻回来", pg.locator("#calNext").is_enabled())
    for _ in range(12):
        pg.locator("#calNext").click()
        pg.wait_for_timeout(120)
    ok("J8 回到当月", pg.locator("#calTitle").inner_text() == "%s %d" % (CN_MONTH[TODAY.month - 1], TODAY.year),
       pg.locator("#calTitle").inner_text())
    ok("J8 无脚本错误", not errs, errs)


def case_move_future(p, ctx):
    """J9 改日期到未来：不许搬（这条只能靠 JS 校验，input 的 max 拦不住手输）。"""
    st = Stub()
    pg, errs = open_page(ctx, st)
    to_diary(pg)
    pg.locator("#diaryGrid .d-card").first.click()
    pg.wait_for_timeout(700)
    pg.locator("#entryMove").click()
    pg.wait_for_timeout(400)
    nxt = (TODAY + timedelta(days=1))
    pg.locator("#enMoveDate").fill(nxt.isoformat())
    pg.locator("#enMoveDate").dispatch_event("change")
    pg.wait_for_timeout(300)
    ok("J9 未来日期给红字", "还没到" in pg.locator("#enMoveMsg").inner_text(),
       pg.locator("#enMoveMsg").inner_text())
    pg.locator('#enMoveMask button[data-act="ok"]').click()
    pg.wait_for_timeout(400)
    ok("J9 点「挪过去」也不搬", pg.locator("#entryDate").inner_text() == md(TODAY - timedelta(days=1)),
       pg.locator("#entryDate").inner_text())
    ok("J9 无脚本错误", not errs, errs)


def case_home_av_drag(p, ctx):
    """H18 音视频胶囊也能像照片一样拖动换位（2026-12-02 新加）。

    照片那一套是 `.ph-wrap` + `dragImgId`；这次把状态泛化成 `dragBlockId`，
    选择器同时认 `.ph-wrap[data-img-id]` 与 `.av-wrap[data-av-id]`。
    这一组锁住三件事：视频能拖、拖动时出插入线、松手落位并落库。
    """
    st = Stub(diaries={TK: {"blocks": [
        {"type": "text", "value": "开头一句话。"},
        {"type": "video", "id": "vid_1", "src": "/media/video/qa.mp4",
         "dur": 6.0, "cover": "/media/video/qa_cover.jpg", "name": "路上拍的"},
        {"type": "text", "value": "结尾一句话。"},
    ]}})
    pg, errs = open_page(ctx, st)
    pg.wait_for_timeout(500)

    chip = pg.locator("#diaryText .av-wrap")
    ok("H18 正文里有视频胶囊", chip.count() == 1, chip.count())
    ok("H18 胶囊是可拖的", chip.first.get_attribute("draggable") == "true",
       chip.first.get_attribute("draggable"))

    # 拖到最前面（无头不合成 HTML5 拖拽，直接派发真 DragEvent + 同一个 DataTransfer）
    pg.evaluate("""() => {
      const el = document.getElementById('diaryText');
      const chip = el.querySelector('.av-wrap');
      const dt = new DataTransfer();
      chip.dispatchEvent(new DragEvent('dragstart', {bubbles: true, cancelable: true, dataTransfer: dt}));
      const r = el.getBoundingClientRect();
      const at = {bubbles: true, cancelable: true, dataTransfer: dt,
                  clientX: r.left + 8, clientY: r.top + 8};
      el.dispatchEvent(new DragEvent('dragover', at));
    }""")
    pg.wait_for_timeout(400)          # 插入光标是 rAF 画的，等一帧
    caret_on = "on" in (pg.locator("#dropCaret").get_attribute("class") or "")
    pg.evaluate("""() => {
      const el = document.getElementById('diaryText');
      const chip = el.querySelector('.av-wrap');
      const r = el.getBoundingClientRect();
      const dt = new DataTransfer();
      const at = {bubbles: true, cancelable: true, dataTransfer: dt,
                  clientX: r.left + 8, clientY: r.top + 8};
      el.dispatchEvent(new DragEvent('drop', at));
      chip.dispatchEvent(new DragEvent('dragend', {bubbles: true, dataTransfer: dt}));
    }""")
    pg.wait_for_timeout(2200)        # 500ms 序列化 + 700ms 推送防抖
    first = pg.evaluate("""() => {
      const el = document.getElementById('diaryText');
      const fe = el.firstElementChild;
      return {first: fe ? fe.className : ''};
    }""")
    ok("H18 拖动时显示插入光标", caret_on, caret_on)
    ok("H18 视频被拖到最前面", first["first"] == "av-wrap av-video", first)
    ok("H18 换位后落库顺序：视频在最前",
       any(d == TK and [b.get("type") for b in (bd.get("blocks") or [])][:1] == ["video"]
           for d, bd in st.puts),
       [(d, [b.get("type") for b in (bd.get("blocks") or [])]) for d, bd in st.puts][-2:])

    # 拖完再正常点一下：还是要能打开播放器（防「拖拽守卫」误伤普通点击）
    pg.locator("#diaryText .av-chip").first.click()
    pg.wait_for_timeout(600)
    ok("H18 拖完再点仍能开播放器", pg.locator(".av-viewer").count() == 1,
       pg.locator(".av-viewer").count())
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(300)
    ok("H18 无脚本错误", not errs, errs[:3])
    pg.close()


CASES = {
    "home_base": case_home_base,    "home_month": case_home_month,
    "home_date": case_home_date,
    "home_recent": case_home_recent,
    "home_save": case_home_save,
    "home_mood": case_home_mood,
    "home_rich": case_home_rich,
    "home_photo": case_home_photo,
    "home_topbar": case_home_topbar,
    "home_editor": case_home_editor,
    "home_editor_insert": case_home_editor_insert,
    "home_editor_caret": case_home_editor_caret,
    "home_av_drag": case_home_av_drag,
    "home_create": case_home_create,
    "book_base": case_book_base,
    "entry_edit": case_entry_edit,
    "entry_del": case_entry_del,
    "entry_move": case_entry_move,
    "entry_row_drag": case_entry_row_drag,
    "entry_row_drag_one": case_entry_row_drag_one,
    "entry_delete": case_entry_delete,
    "book_pick": case_book_pick,
    "new_entry": case_new_entry,
    "entry_rich": case_entry_rich,
    "entry_photo": case_entry_photo,
    "entry_av": case_entry_av,
    "home_av": case_home_av,
    "save_reload": case_save_reload,
    "entry_clear": case_entry_clear,
    "clear_mood": case_clear_keeps_mood,
    "narrow": case_narrow,
    "long_text": case_long_text,
    "entry_to_home": case_entry_to_home,
    "book_empty": case_book_empty,
    "cal_year": case_cal_year,
    "move_future": case_move_future,
}


def main():
    # fake 麦克风：口述录音（MediaRecorder）在 headless 下没有它走不通
    return run(CASES, mic=True, before_case=lambda name: refresh_dates())


if __name__ == "__main__":
    raise SystemExit(main())
