# -*- coding: utf-8 -*-
"""
CSS 等价性快照（拆分前后各跑一次，逐像素 + 逐属性比对）
=========================================================
CSS 拆分最怕的不是语法错，是**层叠顺序变了**：一条 `.a{color:red}` 挪到另一条后面，
页面整体走形，但控制台一声不响。所以这个工具采两样东西：

  1. 截图（1440 / 900 / 430 三个宽度 × 6 个场景）—— 看得见的差异
  2. **整个 DOM 的 computed style**（每个元素的 70 个属性 + 盒子矩形）—— 看不见的差异也能抓到

截图相等可能掩盖 1px 的差别（抗锯齿下像素不变）；computed style 相等才是真等价。

    cd backend
    ./.venv/Scripts/python.exe tools/css_snapshot.py ../.shots/css-before.json
    # 改完 CSS 之后
    ./.venv/Scripts/python.exe tools/css_snapshot.py ../.shots/css-after.json
    ./.venv/Scripts/python.exe tools/css_snapshot.py --diff ../.shots/css-before.json ../.shots/css-after.json

所有 `/api/*` 都打桩（自造一天日记 + 一部作品），所以快照**可复现**，不随真库变化。
"""
import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

# 从后端根目录读取本机配置，确保脚本与运行中的服务使用同一访问口令。
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.config import CFG

BASE = "http://127.0.0.1:8000"
WIDTHS = [(1440, 900), (900, 900), (430, 900)]

# 采这些属性：覆盖布局 / 盒模型 / 排版 / 视觉 / 层叠。少一个就可能漏一种走形。
PROPS = [
    "display", "position", "top", "right", "bottom", "left", "float", "clear",
    "visibility", "opacity", "z-index", "box-sizing",
    "width", "height", "min-width", "min-height", "max-width", "max-height",
    "margin-top", "margin-right", "margin-bottom", "margin-left",
    "padding-top", "padding-right", "padding-bottom", "padding-left",
    "border-top-width", "border-right-width", "border-bottom-width", "border-left-width",
    "border-top-style", "border-bottom-style", "border-left-style", "border-right-style",
    "border-top-color", "border-left-color", "border-radius", "box-shadow",
    "outline-width", "outline-style", "outline-color",
    "background-color", "background-image", "background-size", "background-position",
    "background-repeat", "color", "font-family", "font-size", "font-weight", "font-style",
    "line-height", "letter-spacing", "text-align", "text-decoration-line", "text-transform",
    "white-space", "word-break", "overflow-wrap", "text-overflow", "vertical-align",
    "flex-direction", "flex-wrap", "justify-content", "align-items", "align-content",
    "align-self", "flex-grow", "flex-shrink", "flex-basis", "order",
    "grid-template-columns", "grid-template-rows", "grid-auto-flow", "row-gap", "column-gap",
    "overflow-x", "overflow-y", "object-fit", "object-position", "cursor", "pointer-events",
    "transform", "aspect-ratio", "list-style-type", "border-collapse",
]

# ---------------------------------------------------------------- 桩数据（自造，可复现）
# 用「今天」当主场景：首页默认选中今天，今天没内容就进不去创作页（#btnCreate 会被拦）。
# 日期相对今天算，跨月跑也不会假红（V2-94）。
from datetime import date, timedelta                          # noqa: E402

TODAY = date.today().isoformat()
YEST = (date.today() - timedelta(days=1)).isoformat()
DAY = TODAY

BLOCKS = [
    {"type": "text", "value": "早上七点出发，山里的雾还没散。室友说这次一定要爬到顶。"},
    {"type": "text", "value": "路边小摊的登山杖十块钱一根，我们各挑了一根。"},
    {"type": "img", "src": "/media/photos/qa.jpg", "name": "山路.jpg"},
    {"type": "audio", "src": "/media/audios/qa.mp3", "name": "口述.m4a"},
]
SHOTS = [
    {"no": "01", "kind": "comic", "name": "出发", "time": "07:10",
     "desc": "清晨，我和室友在路边小摊前挑登山杖。", "caption": "清晨出发",
     "captions": [{"text": "清晨出发", "manual": False}],
     "prompt": "x", "dur": 5, "cast": ["p1"], "scene": "loc1",
     "video": "/media/clips/qa01.mp4", "state": "ok", "stateText": "✓ 已出片"},
    {"no": "02", "kind": "comic", "name": "路上", "time": "08:30",
     "desc": "大巴行驶在山间公路上，我靠着窗看外面。", "caption": "车窗外全是山",
     "captions": [{"text": "车窗外全是山", "manual": False}],
     "prompt": "y", "dur": 5, "cast": ["p1"], "scene": "loc2",
     "video": "/media/clips/qa02.mp4", "state": "ok", "stateText": "✓ 已出片"},
    {"no": "03", "kind": "photo", "name": "山顶合影", "time": "12:00",
     "desc": "", "caption": "", "captions": [], "prompt": "", "dur": 3,
     "cast": [], "scene": "loc2", "src": "/media/photos/qa.jpg",
     "video": "/media/clips/qa03.mp4", "state": "ok", "stateText": "✓ 已出片"},
]
CHARS = [{"id": "p1", "name": "我", "gender": "女", "role": "主角",
          "note": "主角，和室友一起出游，负责买登山杖。",
          "look": "A young woman in her twenties, shoulder-length black hair, cream knit sweater.",
          "sheet": "/media/sheets/qa.png", "aka": []}]
PLACES = [
    {"id": "loc1", "name": "发车点", "desc": "清早的旅游大巴发车点", "anchor": "A coach bus stop."},
    {"id": "loc2", "name": "公路上", "desc": "坐在大巴里往窗外看", "anchor": "Interior of a coach bus."},
]
WORK = {"id": "w-qa-1", "date": YEST, "day": date.today().day - 1, "mode": "ai", "style": "日系动画", "light": "",
        "dur": 15, "mood": "开心", "at": "12:30", "ver": 2, "videos": ["/media/films/qa.mp4"],
        "segs": SHOTS, "snapDiary": {"blocks": BLOCKS}, "snapPhotos": [],
        "assets": {"characters": CHARS, "scenes": PLACES},
        "characters": CHARS, "scenes": PLACES}
DATA = {"ok": True,
        "diaries": {TODAY: {"blocks": BLOCKS, "mood": "开心"},
                    YEST: {"blocks": BLOCKS[:2], "mood": ""}},
        "works": [WORK], "stats": {"diaries": 2, "works": 1}}


def stub(route):
    u = route.request.url
    if "/api/data" in u:
        return route.fulfill(status=200, content_type="application/json",
                             body=json.dumps(DATA, ensure_ascii=False))
    if "/api/queue/jobs" in u:
        return route.fulfill(status=200, content_type="application/json",
                             body='{"ok":true,"jobs":[],"active":0}')
    if "/api/queue/job/" in u:
        return route.fulfill(status=404, content_type="application/json", body='{"ok":false}')
    if "/api/health" in u:
        return route.fulfill(status=200, content_type="application/json",
                             body='{"ok":true,"key_ready":true}')
    if "/api/check" in u:
        return route.fulfill(status=200, content_type="application/json",
                             body='{"chat":"ok","video":"auth-ok"}')
    if "/api/media/stats" in u:
        return route.fulfill(status=200, content_type="application/json",
                             body='{"ok":true,"clips":{"count":3,"mb":12.5},'
                                  '"frames":{"count":2,"mb":1.2},"total_mb":13.7}')
    if route.request.method in ("PUT", "POST", "DELETE"):
        return route.fulfill(status=200, content_type="application/json", body='{"ok":true}')
    if "/api/works" in u:
        return route.fulfill(status=200, content_type="application/json",
                             body=json.dumps({"ok": True, "works": [WORK]}, ensure_ascii=False))
    return route.continue_()


SNapshot_JS = """(props) => {
  const out = [];
  document.querySelectorAll('body *').forEach((el, i) => {
    const cs = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    const vals = props.map(p => cs.getPropertyValue(p));
    out.push([i, el.tagName, String(el.className || '').slice(0, 120),
              Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height),
              vals.join('|')]);
  });
  return out;
}"""


# ---------------------------------------------------------------- 场景（视图）
def go_home(pg):
    pg.goto(BASE, wait_until="load")


def go_diary(pg):
    go_home(pg)
    pg.locator("nav a[data-view='diary']").click()


def go_entry(pg):
    pg.goto(BASE + "/#/entry/" + DAY, wait_until="load")


def go_works(pg):
    go_home(pg)
    pg.locator("nav a[data-view='works']").click()


def go_work(pg):
    go_works(pg)
    pg.locator(".w-card").first.click()


def go_create(pg):
    go_home(pg)
    pg.locator("#btnCreate").click()


def go_create_ai(pg):
    """AI 模式：创作页的另一半样式（人物区 / 分镜卡 / 风格网格）全在这边。

    成片方式是在**首页**选的（`#view-home` 里的 `.mode`），创作页里没有这排 chip。
    """
    go_home(pg)
    pg.locator('.mode[data-mode="ai"]').click()
    pg.locator("#btnCreate").click()


SCENES = [("home", go_home), ("create", go_create), ("createai", go_create_ai),
          ("diary", go_diary), ("entry", go_entry),
          ("works", go_works), ("work", go_work)]


def collect(out_path: str) -> None:
    result = {"props": PROPS, "scenes": {}}
    shots = Path(out_path).parent
    shots.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        for w, h in WIDTHS:
            ctx = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=1)
            ctx.add_cookies([{"name": "sgj_auth", "value": CFG["ACCESS_CODE"], "url": BASE}])
            ctx.route("**/api/**", stub)
            ctx.route("**/media/**", lambda r: r.fulfill(status=404, body=""))
            for name, fn in SCENES:
                pg = ctx.new_page()
                try:
                    fn(pg)
                    pg.wait_for_timeout(1100)          # 等过渡跑完
                    key = "%s@%d" % (name, w)
                    png = shots / ("css-%s-%d.png" % (name, w))
                    pg.screenshot(path=str(png))
                    result["scenes"][key] = {
                        "shot": png.name,
                        "styles": pg.evaluate(SNapshot_JS, PROPS),
                        # 页面自己会不会横向溢出，也是样式的一部分
                        "scrollW": pg.evaluate("() => document.documentElement.scrollWidth"),
                    }
                    print("%-16s 元素 %4d" % (key, len(result["scenes"][key]["styles"])))
                finally:
                    pg.close()
            ctx.close()
        browser.close()

    Path(out_path).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    print("\n写入", out_path)


def diff(a_path: str, b_path: str) -> int:
    a = json.loads(Path(a_path).read_text(encoding="utf-8"))
    b = json.loads(Path(b_path).read_text(encoding="utf-8"))
    bad = 0

    keys = sorted(set(a["scenes"]) | set(b["scenes"]))
    for k in keys:
        sa, sb = a["scenes"].get(k), b["scenes"].get(k)
        if not sa or not sb:
            print("!! 场景缺失", k, bool(sa), bool(sb))
            bad += 1
            continue
        if sa["scrollW"] != sb["scrollW"]:
            print("!! %-16s 横向溢出宽度变了 %s → %s" % (k, sa["scrollW"], sb["scrollW"]))
            bad += 1
        ra, rb = sa["styles"], sb["styles"]
        if len(ra) != len(rb):
            print("!! %-16s 元素数变了 %d → %d" % (k, len(ra), len(rb)))
            bad += 1
            continue
        diffs = []
        for i, (x, y) in enumerate(zip(ra, rb)):
            if x == y:
                continue
            # 找出到底哪几个属性不同（矩形不一致也算）
            head_a, head_b = x[:7], y[:7]
            pa = x[7].split("|")
            pb = y[7].split("|")
            changed = [PROPS[j] for j in range(min(len(pa), len(pb))) if pa[j] != pb[j]]
            diffs.append((i, x[1], head_a[2][:40], head_a[3:7], head_b[3:7], changed[:6]))
        if diffs:
            bad += len(diffs)
            print("!! %-16s %d 个元素不同" % (k, len(diffs)))
            for d in diffs[:6]:
                print("     #%d <%s class=%s> rect %s → %s  属性 %s"
                      % (d[0], d[1], d[2], d[3], d[4], d[5]))
        else:
            print("✓  %-16s %d 个元素 computed style 完全一致" % (k, len(ra)))

    # 截图逐像素比对
    try:
        from PIL import Image, ImageChops
        for k in keys:
            sa, sb = a["scenes"].get(k), b["scenes"].get(k)
            if not sa or not sb:
                continue
            d1 = Path(a_path).parent
            ia = Image.open(d1 / sa["shot"]).convert("RGB")
            ib = Image.open(d1 / sb["shot"]).convert("RGB")
            if ia.size != ib.size:
                print("!! %-16s 截图尺寸不同 %s → %s" % (k, ia.size, ib.size))
                bad += 1
                continue
            bbox = ImageChops.difference(ia, ib).getbbox()
            if bbox:
                print("!! %-16s 截图像素有差异：%s" % (k, bbox))
                bad += 1
            else:
                print("✓  %-16s 截图逐像素一致" % k)
    except ImportError:
        print("（没装 Pillow，跳过截图比对）")

    print("\n" + ("全部等价（0 处差异）" if not bad else "发现 %d 处差异" % bad))
    return 0 if not bad else 1


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args:
        raise SystemExit(__doc__)
    if args[0] == "--diff":
        raise SystemExit(diff(args[1], args[2]))
    collect(args[0])
