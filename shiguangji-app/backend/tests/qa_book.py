"""日记本搜索（v2.1 P2）的「用户视角」走查（全部打桩，¥0）。

    ./.venv/Scripts/python.exe tests/qa_book.py            # 全部
    ./.venv/Scripts/python.exe tests/qa_book.py book_text  # 指定几组

约定（沿用 qa_home.py / qa_creation.py）：
- 所有 /api 都被 route 截住，`/api/data` 也自己给；**不会碰真库**。
- 等待一律 pg.wait_for_timeout（V2-66）。
- 断言用真正的界面结果（结果卡文字 / <mark> 高亮 / 深链 URL），不看内部变量。

种子三天：
- D1 昨天正文两段 + 心情「开心」
- D2 三天前正文一段 + 带名字的照片「窗外的雨」+ 心情「平静」
- D3 四天前无正文，只有录音块（名字+转录文字）和视频块（名字+转录文字）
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

from playwright.sync_api import sync_playwright

from tests.harness import BASE, ok, run

TODAY = date.today()
D1 = (TODAY - timedelta(days=1)).isoformat()      # 昨天
D2 = (TODAY - timedelta(days=3)).isoformat()      # 三天前
D3 = (TODAY - timedelta(days=4)).isoformat()      # 四天前

SEED = {
    D1: {"blocks": [{"type": "text", "value": "昨天去看了银杏，叶子黄得很好看。"},
                    {"type": "text", "value": "路上买了一个烤红薯。"}], "mood": "开心"},
    D2: {"blocks": [{"type": "text", "value": "三天前下雨，在家煮了面。"},
                    {"type": "img", "src": "/media/photos/qa_rain.jpg", "name": "窗外的雨"}],
         "mood": "平静"},
    D3: {"blocks": [
        {"type": "audio", "src": "/media/audio/qa_a.mp3", "dur": 3.4,
         "name": "清晨的鸟叫", "text": "今天去了公园，樱花开了。"},
        {"type": "video", "src": "/media/videos/qa_v.mp4", "dur": 8.0,
         "cover": "/media/frames/qa_c.jpg", "name": "湖边散步",
         "text": "在湖边看了鸭子。"},
    ], "mood": ""},
}


class Stub:
    def __init__(self):
        self.diaries = json.loads(json.dumps(SEED))

    def handle(self, route):
        u, m = route.request.url, route.request.method
        try:
            if "/api/health" in u or "/api/check" in u:
                return route.fulfill(status=200, content_type="application/json",
                                     body='{"ok":true,"key_ready":true,"chat":"ok","video":"ok"}')
            if "/api/data" in u:
                return route.fulfill(status=200, content_type="application/json", body=json.dumps({
                    "ok": True, "diaries": self.diaries, "works": [],
                    "stats": {"diaries": len(self.diaries), "works": 0}},
                    ensure_ascii=False))
            if m in ("PUT", "DELETE") and "/api/diary/" in u:
                day = u.split("/api/diary/")[1].split("?")[0]
                if m == "DELETE":
                    self.diaries.pop(day, None)
                else:
                    body = json.loads(route.request.post_data or "{}")
                    if body.get("blocks") or body.get("mood"):
                        self.diaries[day] = body
                    else:
                        self.diaries.pop(day, None)
                return route.fulfill(status=200, content_type="application/json", body='{"ok":true}')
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
                return
            errs.append("HTTP %d %s" % (r.status, u.split("8000")[-1]))

    pg.on("pageerror", _err)
    pg.on("response", _bad)
    pg.route("**/api/**", stub.handle)
    pg.goto(BASE, wait_until="load")
    pg.wait_for_timeout(1400)
    return pg, errs


def to_diary(pg):
    pg.locator('.nav a[data-view="diary"]').click()
    pg.wait_for_timeout(700)


def to_home(pg):
    pg.locator('.nav a[data-view="home"]').click()
    pg.wait_for_timeout(700)


def search(pg, q):
    """输入关键词并等结果稳定；返回当前结果卡列表。"""
    box = pg.locator("#bookSearch")
    box.click()
    pg.keyboard.press("Control+a")
    pg.keyboard.press("Delete")
    if q:
        pg.keyboard.type(q, delay=30)
    pg.wait_for_timeout(500)
    return pg.locator("#diaryGrid .d-card.search-hit")


def day_cards(pg):
    """正式的日记卡（排除「去挑一天」那张 empty 卡）。"""
    return pg.locator("#diaryGrid .d-card:not(.empty)")


def card_days(pg):
    return [c.locator(".d-day").inner_text() for c in pg.locator("#diaryGrid .d-card.search-hit").all()]


# ---------------------------------------------------------------- 用例
def case_book_text(p, ctx):
    """搜正文：命中、高亮、按天分组、点击进详情（深链）。"""
    st = Stub()
    pg, errs = open_page(ctx, st)
    to_diary(pg)
    ok("B1 搜索框在日记本页头", pg.locator("#bookSearch").is_visible()
       and "Ctrl+K" in pg.locator("#bookSearch").get_attribute("placeholder"))
    ok("B1 未搜索时列表是 3 天", day_cards(pg).count() == 3, day_cards(pg).count())

    cards = search(pg, "烤红薯")
    ok("B2 搜正文命中 1 天", cards.count() == 1, cards.count())
    ok("B2 命中的是昨天", card_days(pg) == ["%d.%02d" % ((TODAY - timedelta(days=1)).month, (TODAY - timedelta(days=1)).day)],
       card_days(pg))
    ok("B2 命中词高亮", pg.locator("#diaryGrid .d-card mark").count() >= 1
       and pg.locator("#diaryGrid .d-card mark").first.inner_text() == "烤红薯",
       pg.locator("#diaryGrid .d-card mark").first.inner_text())
    ok("B2 带正文标签", "正文" in pg.locator("#diaryGrid .d-card .s-tag").first.inner_text(),
       pg.locator("#diaryGrid .d-card .s-tag").first.inner_text())
    ok("B2 顶部计数", "找到 1 篇" in pg.locator("#bookSearchHint").inner_text(),
       pg.locator("#bookSearchHint").inner_text())

    # 点击结果卡 → 进那天的详情页（深链）
    cards.first.click()
    pg.wait_for_timeout(800)
    ok("B2 点结果卡进详情", pg.locator("#view-entry").is_visible()
       and ("#/entry/" + D1) in pg.url, pg.url)
    ok("B2 无脚本错误", not errs, errs)


def case_book_fields(p, ctx):
    """照片名 / 心情 / 转录文字 / 音视频名：一天内多个命中，多的收口。"""
    st = Stub()
    pg, errs = open_page(ctx, st)
    to_diary(pg)

    cards = search(pg, "窗外的雨")
    ok("B3 搜照片名命中照片那天", cards.count() == 1
       and "照片" in cards.first.locator(".s-tag").first.inner_text(), card_days(pg))

    cards = search(pg, "平静")
    ok("B4 搜心情命中", cards.count() == 1
       and "心情" in cards.first.locator(".s-tag").first.inner_text(), card_days(pg))

    cards = search(pg, "樱花开了")
    ok("B5 搜转录文字命中录音那天", cards.count() == 1
       and card_days(pg) == ["%d.%02d" % ((TODAY - timedelta(days=4)).month, (TODAY - timedelta(days=4)).day)]
       and "转录" in cards.first.locator(".s-tag").first.inner_text(),
       card_days(pg))

    cards = search(pg, "湖边")
    ok("B5 搜视频名与转录都命中同一天", cards.count() == 1
       and cards.first.locator(".s-hit").count() >= 2,
       cards.first.locator(".s-hit").count())
    ok("B5 无脚本错误", not errs, errs)


def case_book_date(p, ctx):
    """日期词：X月X日 / YYYY-MM / 单月 都认；不是日期词就不走日期线。"""
    st = Stub()
    pg, errs = open_page(ctx, st)
    to_diary(pg)

    q1 = "%d月%d日" % ((TODAY - timedelta(days=3)).month, (TODAY - timedelta(days=3)).day)
    cards = search(pg, q1)
    ok("B6 「X月X日」命中那一天", cards.count() == 1
       and "日期" in cards.first.locator(".s-tag").first.inner_text(), card_days(pg))

    # 月份断言不写死「本月」：种子是「今天-1/-3/-4 天」，跨月（比如每月 1 号跑）
    # 会落到上个月，写死本月就是必红（V2-94 / V2-99 同一族坑）。
    seed_days = [D1, D2, D3]
    m1 = D1[:7]                                   # 种子里最近那天所在的月
    expect_m = sum(1 for d in seed_days if d[:7] == m1)
    cards = search(pg, m1)
    ok("B6 「YYYY-MM」命中该月 %d 篇" % expect_m, cards.count() == expect_m,
       "%s -> %s" % (m1, cards.count()))

    cards = search(pg, "%d月" % int(m1[5:7]))
    ok("B6 「X月」单月也认", cards.count() == expect_m, cards.count())

    cards = search(pg, "1999-13")
    ok("B6 瞎日期不误报", cards.count() == 0, cards.count())
    ok("B6 无脚本错误", not errs, errs)


def case_book_empty_clear(p, ctx):
    """无结果、清空按钮、Escape、Ctrl+K 聚焦。"""
    st = Stub()
    pg, errs = open_page(ctx, st)
    to_diary(pg)

    search(pg, "不存在的词zyx")
    ok("B7 无结果给空态卡", pg.locator("#diaryGrid .search-empty").count() == 1
       and "不存在的词zyx" in pg.locator("#diaryGrid .search-empty").inner_text(),
       pg.locator("#diaryGrid .search-empty").inner_text()[:40])
    ok("B7 计数不给假数", pg.locator("#bookSearchHint").inner_text().strip() == "",
       pg.locator("#bookSearchHint").inner_text())

    # × 清空 → 回全量列表
    pg.locator("#bookSearchClear").click()
    pg.wait_for_timeout(500)
    ok("B7 点 × 回全量列表", day_cards(pg).count() == 3
       and pg.locator("#diaryGrid .search-hit").count() == 0,
       day_cards(pg).count())

    # Escape 同样清空
    search(pg, "烤红薯")
    pg.locator("#bookSearch").press("Escape")
    pg.wait_for_timeout(500)
    ok("B7 Escape 清空", pg.locator("#diaryGrid .search-hit").count() == 0
       and day_cards(pg).count() == 3,
       day_cards(pg).count())

    # Ctrl+K：在首页也能一键跳到日记本并聚焦
    to_home(pg)
    pg.keyboard.press("Control+k")
    pg.wait_for_timeout(700)
    ok("B8 Ctrl+K 跳日记本并聚焦", pg.locator("#view-diary").is_visible()
       and pg.evaluate("document.activeElement && document.activeElement.id") == "bookSearch",
       pg.evaluate("document.activeElement && document.activeElement.id"))
    ok("B8 无脚本错误", not errs, errs)


def case_book_pick(p, ctx):
    """搜索态与批量选择互斥：先开选择再打字 → 选择模式退出；清空后列表恢复。"""
    st = Stub()
    pg, errs = open_page(ctx, st)
    to_diary(pg)
    pg.locator("#pickToggle").click()
    pg.wait_for_timeout(400)
    ok("B9 能进选择模式", "完成" in pg.locator("#pickToggle").inner_text(),
       pg.locator("#pickToggle").inner_text())
    search(pg, "烤红薯")
    ok("B9 打字后退出选择模式", "选择" in pg.locator("#pickToggle").inner_text()
       and pg.locator("#pickBarBox").is_hidden())
    pg.locator("#bookSearchClear").click()
    pg.wait_for_timeout(500)
    ok("B9 清空后列表恢复", day_cards(pg).count() == 3)
    ok("B9 无脚本错误", not errs, errs)


CASES = {
    "book_text": case_book_text,
    "book_fields": case_book_fields,
    "book_date": case_book_date,
    "book_empty_clear": case_book_empty_clear,
    "book_pick": case_book_pick,
}

if __name__ == "__main__":
    raise SystemExit(run(CASES, per_case=False))
