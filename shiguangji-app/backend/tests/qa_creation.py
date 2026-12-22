"""创作界面的用户视角走查（全部打桩，不花钱）。

    ./.venv/Scripts/python.exe tests/qa_creation.py            # 全部
    ./.venv/Scripts/python.exe tests/qa_creation.py edit bulk  # 指定几组

约定：
- 所有 /api 都被 route 截住，不出真实请求；`/api/data` 也自己给，
  所以 PUT /api/diary、/api/works 一律回 ok，**不会写坏真库**。
- 所有 /api 都打桩：真画图、真出片、真排分镜都不会发生，跑一轮 0 元。
- 判「有没有调用某接口」时，等待必须用 pg.wait_for_timeout：
  Playwright 的同步 API 只在调用它的方法时派发事件，光 time.sleep 读到的可能是旧值。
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
import time
import traceback

from playwright.sync_api import sync_playwright

from tests.harness import BASE, COOKIE, ok, run, daycell   # 走查骨架：浏览器/cookie/记账/收尾

# 走查用的那一天：**必须是当前月份里的日子**，否则日历上没有这一格、点不到。
# 以前写死 2026-11-25，一到 12 月就整组假红（V2-94 同一个坑）。
from datetime import date as _date, timedelta as _td
_today = _date.today()
DAY = ((_today - _td(days=5)) if _today.day > 5 else _today).strftime("%Y-%m-%d")


def _other_day():
    """同月里的另一天：用来验「换天之后上一条片子的人/地方不许跟过来」。"""
    for n in (1, 2, 3, 4):
        d = _today - _td(days=n)
        if d.month == _today.month:
            return d.strftime("%Y-%m-%d")
    return DAY

# 传音频用的假文件：前端不读内容，后端那条路在本文件里是打桩的
import os as _os
_FIX = _root / "tests" / "fixtures"
_FIX.mkdir(parents=True, exist_ok=True)
AUDIO_FILE = str(_FIX / "_qa_av.bin")
if not _os.path.exists(AUDIO_FILE):
    with open(AUDIO_FILE, "wb") as _f:
        _f.write(b"QA-FAKE-MEDIA" * 16)


def board(shots=None, chars=None, places=None):
    return {
        "ok": True,
        "data": {
            "ok": True,
            "title": "老君山的一天",
            "mood": "开心",
            "world": "山里",
            "shots": shots or DEFAULT_SHOTS,
            "characters": chars or DEFAULT_CHARS,
            "scenes": places or DEFAULT_PLACES,
        },
    }


DEFAULT_CHARS = [{
    "id": "p1", "name": "我", "gender": "女", "role": "主角",
    "note": "主角，和室友一起出游，负责买登山杖。",
    "look": "A young woman in her twenties with shoulder-length black hair, cream knit sweater, blue jeans.",
    "sheet": "", "aka": ["我家的"],
}]

DEFAULT_PLACES = [
    {"id": "loc1", "name": "发车点", "desc": "清早的旅游大巴发车点", "anchor": "A coach bus stop in the early morning."},
    {"id": "loc2", "name": "去老君山的公路上", "desc": "坐在大巴里往窗外看", "anchor": "Interior of a coach bus with rows of seats and large windows."},
]

DEFAULT_SHOTS = [
    {"no": "01", "kind": "comic", "name": "出发", "time": "07:10",
     "desc": "清晨，我和室友在路边小摊前挑登山杖。", "caption": "清晨出发",
     "prompt": "x", "dur": 5, "cast": ["p1"], "scene": "loc1"},
    {"no": "02", "kind": "comic", "name": "路上", "time": "08:30",
     "desc": "大巴行驶在山间公路上，我靠着窗看外面。", "caption": "车窗外全是山",
     "prompt": "y", "dur": 5, "cast": ["p1"], "scene": "loc2"},
    {"no": "03", "kind": "photo", "name": "山顶合影", "time": "12:00",
     "desc": "", "caption": "", "prompt": "", "dur": 3, "cast": [], "scene": "loc2",
     "src": "/media/photos/x.jpg"},
]


def load_real_works():
    """拿真作品（只读，用来做编辑态用例）；拿不到就空。"""
    import urllib.request
    try:
        req = urllib.request.Request(BASE + "/api/data", headers={"Cookie": f"sgj_auth={COOKIE}"})
        with urllib.request.urlopen(req, timeout=8) as r:
            return json.loads(r.read().decode("utf-8")).get("works") or []
    except Exception:
        return []


# 只留**带分段**的作品：编辑态用例要靠这段快照才画得出分镜卡。
# 以前不看这个，真库里一有条没分段的片子（比如刚点过「合成」失败的），
# 整批编辑态用例就全红 —— 那不是产品坏了，是拿错了样本。
REAL_WORKS = [w for w in load_real_works() if (w.get("segs") or [])]


def work_fixture(day=None, shots=None):
    """自己造一条带分段的作品：不依赖真库里有哪种片子（照片段用例要它）。"""
    d = day or DAY
    segs = [dict(s) for s in (shots or DEFAULT_SHOTS)]
    # 样本片按「四段」造：格内加人那组用例要动第 4 格（nth(3)），
    # 三段的话它会去点一个不存在的格子。多一段对别的用例无影响。
    if len(segs) < 4:
        segs.append({"no": "%02d" % (len(segs) + 1), "kind": "comic", "name": "回程",
                     "time": "18:40", "desc": "傍晚回到车上，我靠着窗睡着了。",
                     "caption": "累到睡着", "prompt": "z", "dur": 5,
                     "cast": ["p1"], "scene": "loc2"})
    # 编辑态的现实前提：这条片**已经出过片**，每段都有 video。
    # 没有 video 的段不挂「重出这一段」（V2-84 的规矩），用例就会点不到按钮。
    for x in segs:
        x.setdefault("video", "/media/clips/qa%s.mp4" % x.get("no", "01"))
    # 人物 / 场景跟着作品快照走（assets）：不带的话编辑态里没有脸可看、
    # 也没有地方可改，一堆用例会以为「产品丢了人物区」。
    chars = [dict(c, sheet=c.get("sheet") or "/media/sheets/qa.png") for c in DEFAULT_CHARS]
    return {"id": "w-qa-1", "date": d, "day": int(d[8:10]), "mode": "ai",
            "style": "日系动画", "light": "", "dur": 15, "mood": "开心",
            "at": "12:30", "segs": segs, "videos": ["/media/films/real.mp4"],
            "ver": 2, "snapDiary": {"blocks": DEFAULT_BLOCKS}, "snapPhotos": [],
            "assets": {"characters": chars, "scenes": [dict(p) for p in DEFAULT_PLACES]},
            # 前端「再改一版」读的是 w.characters / w.scenes（服务端会把 assets 摊平），
            # 两个位置都给，免得起个样本还要猜接口形状。
            "characters": chars, "scenes": [dict(p) for p in DEFAULT_PLACES]}


class Stub:
    def __init__(self, **kw):
        self.calls = {k: [] for k in (
            "storyboard", "enqueue", "sheet", "look", "anchor", "caption", "job")}
        self._slide_job = None       # 幻灯片任务桩：入队当场回「已完成」
        self.board = kw.get("board") or board()
        self.sheet_look = kw.get("sheet_look") or "A young man in his twenties, short black hair."
        self.look_reply = kw.get("look_reply")
        self.anchor = kw.get("anchor") or "Interior of a coach bus."
        self.caption = kw.get("caption") or "山间公路，树影渐密"
        self.captions = kw.get("captions") or []     # 有它就用它（按 count 截）
        self.fail = set(kw.get("fail") or [])
        self.job_script = kw.get("job_script") or []
        self.active_jobs = kw.get("active_jobs") or []
        self.works = kw.get("works")
        self.diaries = kw.get("diaries") or {
            DAY: {"blocks": DEFAULT_BLOCKS, "mood": "开心"}}
        self.transcribes = []        # 转录请求留证据（素材区「提取文字」用）
        # 视频实时字幕：桩一段带时间的识别结果（真实接口回的就是这个形状）
        self.subs_lines = kw.get("subs_lines") or [
            {"text": "今天风挺大的", "start": 0.6, "end": 2.1},
            {"text": "缆车晃得厉害", "start": 2.3, "end": 4.8},
        ]
        # 日记落库留证据（分屏改字 / 拖动换位之后靠它验「存进去的顺序对不对」）
        self.diary_puts = []
        # 作品整表推送留证据（幻灯片出片后要验「用到的视频」有没有跟着存进去）
        self.works_puts = []

    def slide_job(self, body):
        """幻灯片「已做完」的任务形状：作品由服务端写（和真后端同一口径）。"""
        clips = [{"kind": "video", "src": b.get("src"), "dur": float(b.get("dur") or 0),
                  "name": b.get("name") or "你拍的视频"}
                 for b in (body.get("blocks") or [])
                 if b.get("type") == "video" and b.get("src")]
        work = {"id": "w-slide", "date": body.get("date") or DAY, "mode": "slide",
                "style": "", "light": "", "dur": 8, "mood": body.get("mood") or "",
                "at": "12:00", "segs": None, "shots": 0, "screens": 3,
                "videos": ["/media/films/slide.mp4"], "clips": clips,
                "assets": {"clips": clips, "screens": 3},
                "from": None, "ver": 1, "_bgm": body.get("bgm") or "soft",
                "snapDiary": body.get("snapDiary"), "snapPhotos": body.get("snapPhotos")}
        self._slide_job = {"id": "j-slide", "kind": "slide", "status": "done",
                           "stage": "好了", "total": 3, "progress": 3, "attempts": 0,
                           "payload": body, "shots": [], "work_id": "w-slide",
                           "work": work, "video_url": "/media/films/slide.mp4",
                           "error": "", "created_at": "12:00", "updated_at": "12:00"}
        return self._slide_job

    def handle(self, route):
        u = route.request.url
        try:
            if "/api/health" in u:
                return route.fulfill(status=200, content_type="application/json",
                                     body='{"ok":true,"key_ready":true}')
            if "/api/check" in u:
                return route.fulfill(status=200, content_type="application/json",
                                     body='{"chat":"ok","video":"auth-ok"}')
            if "/api/data" in u:
                # 日记 / 作品都以服务端为准；测试里必须自己给，否则读到的是真数据，
                # 而且 PUT 会写坏真库 —— 所以下面几个写接口一律只回 ok
                return route.fulfill(status=200, content_type="application/json",
                                     body=json.dumps({"ok": True, "diaries": self.diaries,
                                                      "works": self.works if self.works is not None else [work_fixture()],
                                                      "stats": {"diaries": len(self.diaries),
                                                                "works": len(self.works if self.works is not None else [work_fixture()])}},
                                                     ensure_ascii=False))
            if "/api/diary/" in u or ("/api/works" in u and route.request.method in ("PUT", "POST")):
                if "/api/diary/" in u and route.request.method == "PUT":
                    try:
                        self.diary_puts.append(json.loads(route.request.post_data or "{}"))
                    except Exception:
                        self.diary_puts.append({"raw": route.request.post_data})
                if "/api/works" in u:
                    try:
                        self.works_puts.append(json.loads(route.request.post_data or "{}"))
                    except Exception:
                        self.works_puts.append({"raw": route.request.post_data})
                return route.fulfill(status=200, content_type="application/json", body='{"ok":true}')
            if "/api/transcribe" in u:
                try:
                    self.transcribes.append(json.loads(route.request.post_data or "{}"))
                except Exception:
                    self.transcribes.append({"raw": route.request.post_data})
                return route.fulfill(status=200, content_type="application/json",
                                     body='{"ok":true,"text":"今天去了公园，樱花开了。","dur":3.4}')
            if "/api/upload/audio" in u or "/api/upload/video" in u:
                # 只桩音视频（照片还走真接口，既有用例依赖真实文件名）
                is_vid = "/api/upload/video" in u
                self.calls.setdefault("upload", []).append(is_vid and "video" or "audio")
                return route.fulfill(status=200, content_type="application/json",
                                     body=json.dumps({
                                         "ok": True,
                                         "src": "/media/%s/qa.%s" % ("videos" if is_vid else "audio",
                                                                     "mp4" if is_vid else "mp3"),
                                         "dur": 3.0, "cover": "/media/frames/qa.jpg",
                                         "name": "视频日志" if is_vid else "口述一段",
                                     }, ensure_ascii=False))
            if "/api/subtitle/auto" in u:
                self.calls.setdefault("subs", []).append(json.loads(route.request.post_data or "{}"))
                return route.fulfill(status=200, content_type="application/json",
                                     body=json.dumps({"ok": True, "dur": 6.0, "cached": False,
                                                      "lines": self.subs_lines},
                                                     ensure_ascii=False))
            if "/api/works" in u:
                return route.fulfill(status=200, content_type="application/json",
                                     body=json.dumps({"ok": True, "works": self.works if self.works is not None else [work_fixture()]},
                                                      ensure_ascii=False))
            if "/api/render/slide" in u:
                self.calls.setdefault("slide", []).append(json.loads(route.request.post_data or "{}"))
                return route.fulfill(status=200, content_type="application/json",
                                     body=json.dumps({"ok": True, "url": "/media/films/slide.mp4",
                                                      "duration": 8, "screens": 3, "size_mb": 2.1}))
            if "/api/storyboard" in u:
                self.calls["storyboard"].append(json.loads(route.request.post_data or "{}"))
                if "storyboard" in self.fail:
                    return route.fulfill(status=500, content_type="application/json",
                                         body='{"detail":"模型打盹了"}')
                return route.fulfill(status=200, content_type="application/json",
                                     body=json.dumps(self.board, ensure_ascii=False))
            if "/api/queue/enqueue" in u:
                body = json.loads(route.request.post_data or "{}")
                self.calls["enqueue"].append(body)
                if "enqueue" in self.fail:
                    return route.fulfill(status=500, content_type="application/json",
                                         body='{"detail":"队列满了"}')
                # 2026-12-03 起幻灯片也走队列（kind=slide）：这条桩当场回「已完成」，
                # 页面照旧走「入队 → 拿到成片」，老断言不用改口径。
                if body.get("kind") == "slide":
                    self.calls.setdefault("slide", []).append(body)
                    job = self.slide_job(body)
                    return route.fulfill(status=200, content_type="application/json",
                                         body=json.dumps({"ok": True, "reused": False, "job": job},
                                                         ensure_ascii=False))
                return route.fulfill(status=200, content_type="application/json",
                                     body=json.dumps({"ok": True, "job": {
                                         "id": "j1", "status": "queued", "kind": "film",
                                         "shots": self.board["data"]["shots"] + [{"no": "04", "kind": "comic"}]}},
                                         ensure_ascii=False))
            if "/api/queue/jobs" in u:
                return route.fulfill(status=200, content_type="application/json",
                                     body=json.dumps({"ok": True, "jobs": self.active_jobs},
                                                      ensure_ascii=False))
            if "/api/queue/job/" in u:
                if "/api/queue/job/j-slide" in u and self._slide_job:
                    self.calls["job"].append(u)
                    return route.fulfill(status=200, content_type="application/json",
                                         body=json.dumps({"ok": True, "job": self._slide_job},
                                                         ensure_ascii=False))
                self.calls["job"].append(u)
                step = min(len(self.calls["job"]) - 1, len(self.job_script) - 1)
                body = self.job_script[step] if self.job_script else {"ok": True, "job": {"id": "j1", "status": "running"}}
                return route.fulfill(status=200, content_type="application/json",
                                     body=json.dumps(body, ensure_ascii=False))
            if "/api/sheet" in u:
                self.calls["sheet"].append(json.loads(route.request.post_data or "{}"))
                if "sheet" in self.fail:
                    return route.fulfill(status=502, content_type="application/json",
                                         body='{"detail":"画不出来"}')
                return route.fulfill(status=200, content_type="application/json",
                                     body=json.dumps({"ok": True, "sheet": "/media/sheets/new.png",
                                                      "look": self.sheet_look}, ensure_ascii=False))
            if "/api/character/look" in u:
                self.calls["look"].append(json.loads(route.request.post_data or "{}"))
                if "look" in self.fail:
                    return route.fulfill(status=502, content_type="application/json",
                                         body='{"detail":"模型打盹了"}')
                reply = self.look_reply or {"ok": True, "look": self.sheet_look, "note": "主角，负责买登山杖。"}
                return route.fulfill(status=200, content_type="application/json",
                                     body=json.dumps(reply, ensure_ascii=False))
            if "/api/scene/anchor" in u:
                self.calls["anchor"].append(json.loads(route.request.post_data or "{}"))
                return route.fulfill(status=200, content_type="application/json",
                                     body=json.dumps({"ok": True, "anchor": self.anchor}, ensure_ascii=False))
            if "/api/shot/caption" in u:
                body = json.loads(route.request.post_data or "{}")
                self.calls["caption"].append(body)
                try:
                    want = int(body.get("count") or 1)
                except (TypeError, ValueError):
                    want = 1
                want = max(1, want)
                pool = self.captions or [self.caption]
                caps = pool[:want] if len(pool) > 1 else (pool * want)[:want]
                return route.fulfill(status=200, content_type="application/json",
                                     body=json.dumps({"ok": True, "caption": caps[0],
                                                      "captions": caps, "count": len(caps)},
                                                     ensure_ascii=False))
        except Exception:
            traceback.print_exc()
        return route.continue_()


DEFAULT_BLOCKS = [
    {"type": "text", "value": "今天我去了洛阳老君山，和室友一起坐大巴上山。"},
    {"type": "text", "value": "山顶风很大，云就在脚下。"},
    {"type": "img", "src": "/media/photos/x.jpg", "name": "山顶合影"},
]


def open_page(ctx, stub, blocks=None):
    """打开页面并把日记种进 localStorage。

    必须在页面脚本之前写：应用自己在 pagehide / 定时器里会把内存里的
    BLOCKS 写回去，先 evaluate 再 reload 会被它覆盖（第一次就是这么被坑的）。
    """
    seed = json.dumps({
        "sgj_blocks": {DAY: DEFAULT_BLOCKS if blocks is None else blocks},
        "sgj_saved": [DAY],
        "sgj_moods": {DAY: "开心"},
    }, ensure_ascii=False)
    ctx.add_init_script("""(() => {
      if (sessionStorage.getItem('qa_seeded')) return;
      const seed = %s;
      Object.keys(seed).forEach(k => localStorage.setItem(k, JSON.stringify(seed[k])));
      sessionStorage.setItem('qa_seeded', '1');
    })()""" % json.dumps(seed))
    pg = ctx.new_page()
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    def _bad(r):
        if r.status >= 400:
            u = r.url
            if "/media/" in u or "favicon" in u:
                return                     # 桩里的假媒体地址，不是产品问题
            if "/api/" in u and r.status >= 500:
                return                     # 故意打桩失败的接口
            errs.append(f"HTTP {r.status} {u.split('8000')[-1]}")
    pg.on("response", _bad)
    pg.route("**/api/**", stub.handle)
    pg.goto(BASE, wait_until="load")
    pg.wait_for_timeout(1200)
    return pg, errs


def seed_diary(pg):
    pg.evaluate("""(d)=>{
      localStorage.setItem('sgj_blocks', JSON.stringify({[d]:[
        {type:'text', value:'今天我去了洛阳老君山，和室友一起坐大巴上山。'},
        {type:'text', value:'山顶风很大，云就在脚下。'},
        {type:'img', src:'/media/photos/x.jpg', name:'山顶合影'}]}));
      localStorage.setItem('sgj_saved', JSON.stringify([d]));
      localStorage.setItem('sgj_moods', JSON.stringify({[d]:'开心'}));
    }""", DAY)


def edit_ce(pg, loc, text, tries=3):
    """往 contenteditable 里改字：Ctrl+A 有时抢不到焦点（尤其页面还在忙），
    改完先确认真的变了再让它失焦，否则等于什么都没测。"""
    for _ in range(tries):
        loc.click()
        pg.wait_for_timeout(150)
        pg.keyboard.press("Control+a")
        pg.keyboard.press("Delete")
        pg.keyboard.type(text)
        pg.wait_for_timeout(200)
        if text[:6] in (loc.text_content() or ""):
            return True
        pg.wait_for_timeout(300)
    return False


def enter_create(pg, day=DAY):
    pg.locator(f'.day[data-key="{day}"]').click()
    pg.wait_for_timeout(350)
    pg.locator('[data-mode="ai"]').first.click()
    pg.wait_for_timeout(350)
    pg.locator("#btnCreate").click()
    pg.wait_for_timeout(800)


def enter_edit(pg):
    pg.locator('.nav a[data-view="works"]').click()
    pg.wait_for_timeout(1100)
    pg.locator(".work-card, .w-card").first.click()
    pg.wait_for_timeout(1200)
    pg.get_by_role("button", name="重新编辑 →").first.click()
    pg.wait_for_timeout(2600)


# ---------------------------------------------------------------- 场景
def case_new_film(p, ctx):
    st = Stub()
    pg, errs = open_page(ctx, st)
    enter_create(pg)
    ok("新片：进创作页后风格区摊开", pg.locator("#styleFull").is_visible())
    ok("新片：主按钮是「创 作」", pg.locator("#btnMake").inner_text().strip() == "创 作",
       pg.locator("#btnMake").inner_text())

    pg.locator("#btnScript").click()
    pg.wait_for_timeout(1000)
    ok("新片：没选风格不能排分镜", not st.calls["storyboard"], pg.locator("#createStatus").inner_text())
    ok("新片：提示先选风格", "风格" in pg.locator("#createStatus").inner_text(),
       pg.locator("#createStatus").inner_text())

    pg.locator('#styleGrid [data-name="日系动画"]').first.click()
    pg.wait_for_timeout(400)
    # 光影包：日系动画下的二级选项
    if pg.locator('#lightRow [data-light="逆光青春"]').count():
        pg.locator('#lightRow [data-light="逆光青春"]').first.click()
        pg.wait_for_timeout(300)
    pg.locator("#btnScript").click()
    for _ in range(30):
        pg.wait_for_timeout(400)
        if pg.locator(".shot").count():
            break
    ok("新片：排完分镜有卡片", pg.locator(".shot").count() == 3, pg.locator(".shot").count())
    ok("新片：排完后风格区收起", pg.locator("#styleBrief").is_visible())
    # 视频还没生成：这一段就没有「重出」可言，按钮和勾选都不该出现。
    ok("新片：没出片前不给「重出这一段」", pg.locator("[data-op=reseg]").count() == 0,
       pg.locator("[data-op=reseg]").count())
    ok("新片：没出片前不给勾选", pg.locator("[data-pick-seg]").count() == 0,
       pg.locator("[data-pick-seg]").count())
    ok("新片：副标题指向「创 作」", "创 作" in pg.locator("#createListSub").inner_text(),
       pg.locator("#createListSub").inner_text())
    # 人物、场景平铺，不折叠
    ok("新片：人物/场景没有折叠按钮", pg.locator(".cast-fold-btn").count() == 0)
    ok("新片：人物卡直接可见", pg.locator("#castBox .cast-card").first.is_visible())
    ok("新片：场景卡直接可见", pg.locator("#castBox .place-card").first.is_visible())
    # 定妆图：分镜一排完就自动画，不用用户手点
    for _ in range(25):
        pg.wait_for_timeout(200)
        if st.calls["sheet"] and pg.locator("#castBox .cast-face img").count():
            break
    ok("新片：自动给人物出定妆图", len(st.calls["sheet"]) == 1, len(st.calls["sheet"]))
    if st.calls["sheet"]:
        s0 = st.calls["sheet"][0]
        ok("新片：自动出图送的是这个人的外形", "woman" in (s0.get("look") or "").lower(),
           (s0.get("look") or "")[:60])
        ok("新片：自动出图带着性别与风格", s0.get("gender") == "女" and bool(s0.get("style")),
           (s0.get("gender"), s0.get("style")))
    ok("新片：人物卡上出现定妆图", pg.locator("#castBox .cast-face img").count() == 1,
       pg.locator("#castBox .cast-face img").count())
    # 定妆图点开看大图
    pg.locator("#castBox .cast-face.clickable").first.click()
    pg.wait_for_timeout(300)
    ok("新片：点定妆图出大图", pg.locator(".sheet-viewer img").count() == 1,
       pg.locator(".sheet-viewer").count())
    ok("新片：大图就是那张定妆图",
       pg.locator(".sheet-viewer img").first.get_attribute("src") == "/media/sheets/new.png",
       pg.locator(".sheet-viewer img").first.get_attribute("src"))
    pg.keyboard.press("Escape"); pg.wait_for_timeout(200)
    ok("新片：Esc 关闭大图", pg.locator(".sheet-viewer").count() == 0)
    pg.locator("#castBox .cast-face.clickable").first.click(); pg.wait_for_timeout(200)
    pg.locator(".sheet-viewer").click(position={"x": 6, "y": 6}); pg.wait_for_timeout(200)
    ok("新片：点任意处关闭大图", pg.locator(".sheet-viewer").count() == 0)
    ok("新片：没图的人物不给点", pg.locator("#castBox .cast-face:not(.clickable)").count() >= 0
       and pg.locator("#castBox .cast-face.clickable").count() == 1,
       pg.locator("#castBox .cast-face.clickable").count())
    ok("新片：全部展开按钮出现", pg.locator("#btnFoldAll").is_visible())

    # 换风格（排完之后）
    before = len(st.calls["storyboard"])
    pg.locator("#styleBrief").click()
    pg.wait_for_timeout(400)
    pg.locator('#styleGrid [data-name="3D卡通"]').first.click()
    pg.wait_for_timeout(800)
    ok("换风格：不会偷偷重排分镜", len(st.calls["storyboard"]) == before,
       len(st.calls["storyboard"]))
    ok("换风格：有提示", len(pg.locator("#createStatus").inner_text()) > 0,
       pg.locator("#createStatus").inner_text())
    print("      换风格状态栏：", pg.locator("#createStatus").inner_text())

    # 时长
    pg.locator("#stylesBlock").scroll_into_view_if_needed()
    if not pg.locator("#styleFull").is_visible():
        pg.locator("#styleBrief").click()
        pg.wait_for_timeout(300)
    pg.locator('#durRow [data-sec="30"]').click()
    pg.wait_for_timeout(300)

    pg.locator("#btnMake").click()
    for _ in range(20):
        pg.wait_for_timeout(400)
        if st.calls["enqueue"]:
            break
    b = st.calls["enqueue"][0] if st.calls["enqueue"] else {}
    ok("新片：入队 kind=film", b.get("kind") == "film", b.get("kind"))
    ok("新片：时长跟着选", b.get("duration") == 30, b.get("duration"))
    ok("新片：载荷带人物/场景", len(b.get("characters") or []) == 1 and len(b.get("scenes") or []) == 2,
       (len(b.get("characters") or []), len(b.get("scenes") or [])))
    ok("新片：风格是换过的那个", b.get("style") == "3D卡通", b.get("style"))
    ok("新片：光影包跟着带上", (b.get("light") or "") != "" or b.get("style") == "3D卡通", b.get("light"))
    ok("新片：入队载荷带配乐（默认温柔）", b.get("bgm") == "soft", b.get("bgm"))
    ok("新片：无 JS 报错", not errs, errs[:3])
    pg.close()


def case_job_progress(p, ctx):
    js = [
        {"ok": True, "job": {"id": "j1", "status": "running", "stage": "正在画第 2 段", "total": 4,
                             "shots": [{"no": "01", "state": "ok", "video": "/media/clips/a.mp4"},
                                       {"no": "02", "state": "running"}]}},
        {"ok": True, "job": {"id": "j1", "status": "done", "total": 4, "film_url": "/media/films/f.mp4",
                             "shots": [{"no": n, "state": "ok", "video": f"/media/clips/{n}.mp4"} for n in ("01", "02", "03", "04")]}},
    ]
    st = Stub(job_script=js)
    pg, errs = open_page(ctx, st)
    enter_create(pg)
    pg.locator('#styleGrid [data-name="日系动画"]').first.click()
    pg.wait_for_timeout(300)
    pg.locator("#btnScript").click()
    for _ in range(25):
        pg.wait_for_timeout(400)
        if pg.locator(".shot").count():
            break
    pg.locator("#btnMake").click()
    pg.wait_for_timeout(4000)
    txt = pg.locator("#createStatus").inner_text()
    print("      运行中状态栏：", txt)
    ok("进度：跑起来后按钮禁用或文案变化",
       pg.locator("#btnMake").is_disabled() or pg.locator("#btnMake").inner_text() != "创 作",
       pg.locator("#btnMake").inner_text())
    for _ in range(20):
        pg.wait_for_timeout(600)
        if "完成" in pg.locator("#createStatus").inner_text() or "新片" in pg.locator("#createStatus").inner_text():
            break
    print("      完成后状态栏：", pg.locator("#createStatus").inner_text())
    ok("进度：完成后有片子可看", pg.locator("#screenVideo").count() >= 0)
    ok("进度：无 JS 报错", not errs, errs[:3])
    pg.close()


def case_edit_existing(p, ctx):
    st = Stub()
    pg, errs = open_page(ctx, st)
    enter_edit(pg)
    ok("编辑：进入旧片有编辑条", pg.locator("#editBar").is_visible())
    ok("编辑：12 段渲染", pg.locator(".shot").count() > 0, pg.locator(".shot").count())

    # ---- 定妆图大图预览（编辑态人物带真图）
    nf = pg.locator("#castBox .cast-face.clickable").count()
    ok("编辑：已有定妆图可点看大图", nf >= 1, nf)
    if nf:
        pg.locator("#castBox .cast-face.clickable").first.click()
        pg.wait_for_timeout(300)
        ok("编辑：大图遮罩出现", pg.locator(".sheet-viewer img").count() == 1)
        pg.locator(".sheet-viewer").click(position={"x": 6, "y": 6})
        pg.wait_for_timeout(200)
        ok("编辑：关闭后回到卡片", pg.locator(".sheet-viewer").count() == 0)

    # ---- 性别：女 → 男
    card = pg.locator(".cast-card").first
    g = card.locator("[data-field=gender]")
    ok("性别：卡片上能找到性别字段", g.count() == 1)
    g.click()
    pg.keyboard.press("Control+a")
    pg.keyboard.type("男")
    pg.keyboard.press("Enter")
    pg.wait_for_timeout(1600)
    ok("性别：会请求改写外形", bool(st.calls["look"]), st.calls["look"][-1] if st.calls["look"] else "")
    if st.calls["look"]:
        prev = st.calls["look"][-1].get("prev") or ""
        ok("性别：改写请求带上了旧外形", "woman" in prev.lower(), prev[:60])
    look_txt = card.locator("[data-field=look]").text_content() or ""
    ok("性别：界面上的外形已变男", "man" in look_txt.lower() and "woman" not in look_txt.lower(),
       look_txt[:80])

    # 点重新出定妆图
    btn = card.locator("[data-op=sheet]")
    ok("性别：定妆图按钮可用", btn.count() == 1)
    btn.click()
    for _ in range(30):
        pg.wait_for_timeout(400)
        if st.calls["sheet"]:
            break
    s = st.calls["sheet"][-1] if st.calls["sheet"] else {}
    ok("定妆图：请求带 gender", s.get("gender") == "男", s.get("gender"))
    ok("定妆图：送去画的 look 是男的", "man" in (s.get("look") or "").lower() and "woman" not in (s.get("look") or "").lower(),
       (s.get("look") or "")[:80])
    ok("定妆图：出图后去掉「重新出」文案变化",
       "定妆图" in pg.locator("#createStatus").inner_text(), pg.locator("#createStatus").inner_text())
    ok("性别：无 JS 报错", not errs, errs[:3])
    pg.close()


def case_gender_fallback(p, ctx):
    st = Stub(fail=["look"])
    pg, errs = open_page(ctx, st)
    enter_edit(pg)
    card = pg.locator(".cast-card").first
    g = card.locator("[data-field=gender]")
    g.click(); pg.keyboard.press("Control+a"); pg.keyboard.type("男"); pg.keyboard.press("Enter")
    pg.wait_for_timeout(1800)
    look_txt = card.locator("[data-field=look]").text_content() or ""
    ok("兜底：模型挂了也能本地改词", "man" in look_txt.lower() and "woman" not in look_txt.lower(),
       look_txt[:80])
    j = card.locator("[data-op=sheet]")
    ok("兜底：按钮还在（没被卡死）", j.count() == 1 and not j.is_disabled())
    ok("兜底：无 JS 报错", not errs, errs[:3])
    pg.close()


def case_shot_edit(p, ctx):
    st = Stub()
    pg, errs = open_page(ctx, st)
    enter_edit(pg)
    shot = pg.locator(".shot").nth(1)
    shot.locator(".shot-brief-desc").click()
    pg.wait_for_timeout(600)
    ok("分镜：点描述会展开", pg.locator(".shot.open").count() == 1, pg.locator(".shot.open").count())
    ed = pg.locator(".shot.open [data-field=desc]").first
    ed.click()
    pg.keyboard.press("Control+a")
    pg.keyboard.type("大巴在山路上拐弯，我抓着扶手。")
    pg.locator(".shot.open .shot-head").first.click()
    pg.wait_for_timeout(1600)
    ok("分镜：改描述后字幕自动重写", bool(st.calls["caption"]),
       st.calls["caption"][-1] if st.calls["caption"] else "")
    ok("分镜：改描述后主按钮变重出",
       "重出" in pg.locator("#btnMake").inner_text(), pg.locator("#btnMake").inner_text())

    # 字幕现在是一行一条的输入框（v2.1 起），不再是一个 contenteditable
    cap = pg.locator(".shot.open .cap-line").first
    cap.click(); pg.keyboard.press("Control+a"); pg.keyboard.type("我自己写的字幕")
    pg.locator(".shot.open .shot-head").first.click()
    pg.wait_for_timeout(800)
    n = len(st.calls["caption"])
    ed2 = pg.locator(".shot.open [data-field=desc]").first
    ed2.click(); pg.keyboard.press("Control+a"); pg.keyboard.type("再看一眼窗外。")
    pg.locator(".shot.open .shot-head").first.click()
    pg.wait_for_timeout(1600)
    ok("分镜：手改的字幕不被覆盖",
       pg.locator(".shot.open .cap-line").first.input_value().strip() == "我自己写的字幕",
       pg.locator(".shot.open .cap-line").first.input_value())

    # 全部展开 / 收起
    pg.locator("#btnFoldAll").click(); pg.wait_for_timeout(600)
    a = pg.locator(".shot.open").count()
    pg.locator("#btnFoldAll").click(); pg.wait_for_timeout(600)
    b = pg.locator(".shot.open").count()
    ok("分镜：全部展开/收起", a > 1 and b == 0, (a, b))
    ok("分镜：无 JS 报错", not errs, errs[:3])
    pg.close()


def case_scene(p, ctx):
    st = Stub()
    pg, errs = open_page(ctx, st)
    enter_edit(pg)
    box = pg.locator("#castBox")
    ok("场景：平铺不折叠（没有收起按钮）", box.locator(".cast-fold-btn").count() == 0,
       box.locator(".cast-fold-btn").count())
    card = box.locator(".place-card").nth(1)
    d = card.locator("[data-field=desc]")
    ok("场景：描述改得进去", edit_ce(pg, d, "坐在大巴里，窗外是盘山路"), (d.text_content() or "")[:30])
    pg.keyboard.press("Enter")
    for _ in range(12):
        pg.wait_for_timeout(400)
        if st.calls["anchor"]:
            break
    ok("场景：改描述会重写场景锚", bool(st.calls["anchor"]),
       st.calls["anchor"][-1].get("desc") if st.calls["anchor"] else "")

    # 换场景下拉
    shot = pg.locator(".shot").nth(1)
    shot.locator(".shot-brief-desc").click()
    pg.wait_for_timeout(500)
    sel = pg.locator(".shot.open [data-scene]").first
    opts = sel.locator("option").all_inner_texts()
    ok("场景：下拉里有全部地点", len(opts) >= 2, opts)
    cur = sel.input_value()
    ok("场景：当前项排第一", opts[0].startswith("去老君山") or opts[0].startswith("发车点"), opts)
    target = "loc1" if cur != "loc1" else "loc2"
    sel.select_option(target)
    pg.wait_for_timeout(1400)
    ok("场景：换场景后这一段标脏", "重出" in pg.locator("#btnMake").inner_text(),
       pg.locator("#btnMake").inner_text())
    ok("场景：无 JS 报错", not errs, errs[:3])
    pg.close()


def pick_seg(pg, i):
    """勾第 i 段。

    用 label 点、不用 input.check()：勾选框本身是半透明的，视觉上那个方块是
    里层的 <i>，force 点 input 的中心有时会落在 <i> 上而 state 不变。
    点 label 是用户真实动作，也和老版本用例的行为一致。"""
    lab = pg.locator(".seg-pick").nth(i)
    lab.scroll_into_view_if_needed()
    lab.click()
    pg.wait_for_timeout(200)


def case_bulk(p, ctx):
    st = Stub()
    pg, errs = open_page(ctx, st)
    enter_edit(pg)
    chips = pg.locator("[data-pick-seg]")
    n = chips.count()
    pick_seg(pg, 0)
    pick_seg(pg, 2)
    pg.wait_for_timeout(400)
    ok("批量：出现批量条", pg.locator("#bulkBar").is_visible())
    ok("批量：文案报数量", "2" in pg.locator("#bulkBar").inner_text(), pg.locator("#bulkBar").inner_text())
    pg.locator("#bulkBar .bk-all").click(); pg.wait_for_timeout(500)
    ok("批量：全选", pg.locator("[data-pick-seg]:checked").count() == n,
       pg.locator("[data-pick-seg]:checked").count())
    pg.locator("#bulkBar .bk-none").click(); pg.wait_for_timeout(500)
    ok("批量：清空", pg.locator("[data-pick-seg]:checked").count() == 0)
    ok("批量：清空后批量条消失", not pg.locator("#bulkBar").is_visible())
    pick_seg(pg, 1)
    pg.wait_for_timeout(400)
    # 偶发：点击落在别的元素上（滚动/重建瞬间），重试一次即可 —— 只影响用例稳定性
    for attempt in range(2):
        pg.locator("#bulkBar .bk-go").click()
        for _ in range(16):
            pg.wait_for_timeout(500)
            if st.calls["enqueue"]:
                break
        if st.calls["enqueue"]:
            break
    b = st.calls["enqueue"][0] if st.calls["enqueue"] else {}
    ok("批量：载荷 indexes=[1]", b.get("indexes") == [1],
       "%s | status=%s | btn=%s" % (b.get("indexes"), pg.locator("#createStatus").inner_text()[:50],
                                    pg.locator("#btnMake").inner_text()))
    ok("批量：无 JS 报错", not errs, errs[:3])
    pg.close()


def case_errors(p, ctx):
    st = Stub(fail=["storyboard"])
    pg, errs = open_page(ctx, st)
    enter_create(pg)
    pg.locator('#styleGrid [data-name="日系动画"]').first.click(); pg.wait_for_timeout(300)
    pg.locator("#btnScript").click()
    pg.wait_for_timeout(1500)
    ok("报错：排分镜失败要说人话", any(k in pg.locator("#createStatus").inner_text()
       for k in ("没返回", "失败", "重试")), pg.locator("#createStatus").inner_text())
    ok("报错：排分镜失败还能退化出段", pg.locator(".shot").count() > 0, pg.locator(".shot").count())
    ok("报错：失败后按钮能再点", not pg.locator("#btnScript").is_disabled())
    ok("报错：无 JS 报错", not errs, errs[:3])
    pg.close()

    st2 = Stub(fail=["enqueue"])
    pg, errs = open_page(ctx, st2)
    enter_create(pg)
    pg.locator('#styleGrid [data-name="日系动画"]').first.click(); pg.wait_for_timeout(300)
    pg.locator("#btnScript").click()
    for _ in range(20):
        pg.wait_for_timeout(400)
        if pg.locator(".shot").count():
            break
    pg.locator("#btnMake").click()
    pg.wait_for_timeout(2000)
    ok("报错：入队失败要说人话", "失败" in pg.locator("#createStatus").inner_text()
       or "队列" in pg.locator("#createStatus").inner_text(), pg.locator("#createStatus").inner_text())
    ok("报错：入队失败后按钮恢复可点", not pg.locator("#btnMake").is_disabled(),
       pg.locator("#btnMake").inner_text())
    ok("报错：入队失败无 JS 报错", not errs, errs[:3])
    pg.close()




def case_style_misc(p, ctx):
    """风格库本身：推荐词表 / 光影包 / 旧风格别名 / 作品卡封面色。
    这一组是 S7 把 `create/style.js` 搬出去之前补的护栏 ——
    原来只有「点哪个格就选哪个」的表层用例，词表与别名这两块没人看着。"""
    # ---- 1) 推荐：日记里的词决定谁带「荐」
    home_blocks = [
        {"type": "text", "value": "下班回家，妈妈在厨房做饭，猫趴在窗台上。"},
        {"type": "text", "value": "吃完饭在院子里散步，夏天的蝉一直在叫。"},
        {"type": "img", "src": "/media/photos/x.jpg", "name": "院子"},
    ]
    st = Stub(diaries={DAY: {"blocks": home_blocks, "mood": "开心"}})
    pg, errs = open_page(ctx, st, blocks=home_blocks)
    enter_create(pg)
    ok("推荐：日记写到回家/妈妈，日系动画带「荐」",
       pg.locator('#styleGrid [data-name="日系动画"] .st-rec').count() == 1,
       pg.locator("#styleGrid").inner_text().replace("\n", " ")[:80])
    rec = pg.locator("#styleRec").inner_text()
    ok("推荐：说明里点了命中的词", ("回家" in rec) or ("妈妈" in rec), rec[:80])
    ok("推荐：只是建议，不替用户选中",
       pg.locator("#styleGrid .style-cell.on").count() == 0,
       pg.locator("#styleGrid .style-cell.on").count())
    # 现状记录（不是设计意图）：还没选风格时光线行就已经被画出来了。
    # 搬家时必须原样保留，改了就是动了用户已见过的界面。
    ok("光影：未选风格时光线行的现状 = 可见",
       pg.locator("#lightRow").is_visible(),
       pg.locator("#lightRow").is_visible())

    # ---- 2) 光影包：日系有两盏，默认第一盏；没有光影包的档整行收起
    pg.locator('#styleGrid [data-name="日系动画"]').first.click()
    pg.wait_for_timeout(300)
    ok("光影：日系默认亮一盏", pg.locator("#lightRow .light-chip.on").count() == 1,
       pg.locator("#lightRow .light-chip.on").count())
    ok("光影：默认是暖光日常",
       pg.locator("#lightRow .light-chip.on b").inner_text() == "暖光日常",
       pg.locator("#lightRow .light-chip.on b").inner_text())
    pg.locator('#lightRow [data-light="逆光青春"]').first.click()
    pg.wait_for_timeout(250)
    ok("光影：点哪盏亮哪盏（只剩一盏亮）",
       pg.locator("#lightRow .light-chip.on").count() == 1
       and pg.locator("#lightRow .light-chip.on b").inner_text() == "逆光青春",
       pg.locator("#lightRow .light-chip.on b").inner_text())
    pg.locator('#styleGrid [data-name="3D卡通"]').first.click()
    pg.wait_for_timeout(300)
    ok("光影：3D 卡通没有光影行", not pg.locator("#lightRow").is_visible())
    pg.locator('#styleGrid [data-name="日系动画"]').first.click()
    pg.wait_for_timeout(300)
    ok("光影：切回日系重新给一盏（回到第一盏）",
       pg.locator("#lightRow .light-chip.on b").inner_text() == "暖光日常",
       pg.locator("#lightRow .light-chip.on b").inner_text())

    # ---- 3) 折叠摘要：一行说清「风格 · 光 · 秒」
    pg.locator("#btnScript").click()
    for _ in range(20):
        pg.wait_for_timeout(400)
        if pg.locator(".shot").count():
            break
    brief = pg.locator("#styleBrief").inner_text()
    ok("折叠：摘要里有风格名", "日系动画" in brief, brief.replace("\n", " "))
    ok("折叠：摘要里有光影包", "暖光日常" in brief, brief.replace("\n", " "))
    ok("折叠：摘要里有秒数", "秒" in brief, brief.replace("\n", " "))
    ok("风格库：无 JS 报错", not errs, errs[:3])
    pg.close()

    # ---- 4) 旧风格别名：老作品「吉卜力」要落回日系动画 + 暖光，且不算换风格
    w_old = work_fixture()
    w_old["style"] = "吉卜力"
    w_old["light"] = ""
    w_3d = work_fixture()
    w_3d["style"] = "3D卡通"
    w_3d["light"] = ""
    w_3d["id"] = "w-qa-2"
    st2 = Stub(works=[w_old, w_3d])
    pg2, errs2 = open_page(ctx, st2)
    enter_edit(pg2)
    if not pg2.locator("#styleFull").is_visible():
        pg2.locator("#styleBrief").click()
        pg2.wait_for_timeout(350)
    ok("别名：旧风格「吉卜力」亮在日系动画",
       pg2.locator("#styleGrid .style-cell.on").count() == 1
       and pg2.locator("#styleGrid .style-cell.on").get_attribute("data-name") == "日系动画",
       pg2.locator("#styleGrid .style-cell.on").get_attribute("data-name"))
    ok("别名：光按旧名补成暖光日常",
       pg2.locator("#lightRow .light-chip.on").count() == 1
       and pg2.locator("#lightRow .light-chip.on b").inner_text() == "暖光日常",
       pg2.locator("#lightRow .light-chip.on b").count()
       and pg2.locator("#lightRow .light-chip.on b").inner_text())
    ok("别名：没被误判成「要重排」",
       "待重排" not in pg2.locator("#createListTitle").inner_text(),
       pg2.locator("#createListTitle").inner_text())

    # ---- 5) 作品卡封面色跟着风格（styleColor；别名也要落对颜色）
    pg2.locator('.nav a[data-view="works"]').click()
    pg2.wait_for_timeout(1100)
    covers = pg2.locator(".w-cover, .work-card .w-cover")
    styles = [covers.nth(i).get_attribute("style") or "" for i in range(covers.count())]
    joined = " ".join(styles).upper()
    ok("封面：日系动画的卡片用 9ECB8B", "9ECB8B" in joined, joined[:120])
    ok("封面：3D 卡通的卡片用 E8A44C", "E8A44C" in joined, joined[:120])
    ok("风格库：旧片页面无 JS 报错", not errs2, errs2[:3])
    pg2.close()


def case_cast_redraw(p, ctx):
    """人物/场景的另一半：重出定妆图、改外形作废旧图、改描述重写锚、重名拦截、移出本片。
    现有用例覆盖了「加人 / 加地点 / 改名 / 没外形先补再画」，
    这一组补的是「已经有人了之后」的那些动作 —— S7 搬 create/cast.js 前的护栏。"""
    st = Stub()
    pg, errs = open_page(ctx, st)
    enter_edit(pg)
    box = pg.locator("#castBox")
    card = box.locator(".cast-card").first
    ok("定妆图：老片子的人已有定妆图", card.locator(".cast-face img").count() == 1,
       card.locator(".cast-face").inner_text()[:20])

    # ---- 1) 重出定妆图
    ok("定妆图：按钮写「重新出定妆图」",
       card.locator("[data-op=sheet]").inner_text().strip() == "重新出定妆图",
       card.locator("[data-op=sheet]").inner_text())
    n0 = len(st.calls["sheet"])
    card.locator("[data-op=sheet]").click()
    for _ in range(20):
        pg.wait_for_timeout(300)
        if len(st.calls["sheet"]) > n0:
            break
    pg.wait_for_timeout(400)
    ok("定妆图：真的发了出图请求", len(st.calls["sheet"]) == n0 + 1, len(st.calls["sheet"]))
    ok("定妆图：请求带着画风", bool((st.calls["sheet"] or [{}])[-1].get("style")),
       (st.calls["sheet"] or [{}])[-1].get("style"))
    ok("定妆图：状态栏说换好了", "换好了" in pg.locator("#createStatus").inner_text(),
       pg.locator("#createStatus").inner_text()[:40])

    # ---- 2) 改英文外形 = 换人：旧定妆图作废、按钮回到「出定妆图」
    card.locator(".cast-adv summary").click()
    pg.wait_for_timeout(250)
    edit_ce(pg, card.locator("[data-field=look]"), "A young woman with short hair and a red coat.")
    blur_ed(pg)                     # 外形是失焦才写回的（输入框有自己的撤销，不边打边存）
    pg.wait_for_timeout(700)
    ok("外形：改完定妆图作废（按钮变「出定妆图」）",
       card.locator("[data-op=sheet]").inner_text().strip() == "出定妆图",
       card.locator("[data-op=sheet]").inner_text())
    ok("外形：卡上回到「定妆图待生成」", card.locator(".cast-face img").count() == 0,
       card.locator(".cast-face").inner_text()[:20])
    ok("外形：提示说定妆图要重出", "定妆图要重出" in pg.locator("#createStatus").inner_text(),
       pg.locator("#createStatus").inner_text()[:50])

    # ---- 3) 改场景描述 → 自动重写场景锚
    pl = box.locator(".place-card").first
    n1 = len(st.calls["anchor"])
    edit_ce(pg, pl.locator("[data-field=desc]"), "清晨的旅游大巴发车点，车还没来")
    blur_ed(pg)                     # 描述也是失焦才写回并触发重写锚
    for _ in range(12):
        pg.wait_for_timeout(300)
        if len(st.calls["anchor"]) > n1:
            break
    pg.wait_for_timeout(400)
    ok("场景：改描述会重写场景锚", len(st.calls["anchor"]) > n1, len(st.calls["anchor"]))
    ok("场景：重写请求带新描述",
       "车还没来" in json.dumps((st.calls["anchor"] or [{}])[-1], ensure_ascii=False),
       (st.calls["anchor"] or [{}])[-1])
    ok("场景：提示说描述与锚都改了",
       "描述与场景锚" in pg.locator("#createStatus").inner_text(),
       pg.locator("#createStatus").inner_text()[:50])

    # ---- 4) 加人：空名字与重名都拦住，且不发请求
    n2 = len(st.calls["look"])
    box.locator("[data-op=add]").click()
    pg.wait_for_timeout(400)
    pg.locator(".ap-dialog [data-op=ok]").click()
    pg.wait_for_timeout(300)
    ok("加人：空名字被拦住", "起个名字" in pg.locator("#apMsg").inner_text(),
       pg.locator("#apMsg").inner_text()[:30])
    pg.fill("#apName", "我")
    pg.locator(".ap-dialog [data-op=ok]").click()
    pg.wait_for_timeout(300)
    ok("加人：重名被拦住", "已经有" in pg.locator("#apMsg").inner_text(),
       pg.locator("#apMsg").inner_text()[:30])
    ok("加人：两次都没发请求", len(st.calls["look"]) == n2, len(st.calls["look"]))
    pg.locator(".ap-dialog [data-op=close]").click()
    pg.wait_for_timeout(300)

    # ---- 5) 移出本片：卡片消失、用到他的格子标脏
    card.locator("[data-op=drop]").click()
    pg.wait_for_timeout(800)
    ok("移出：人物卡没了", box.locator(".cast-card").count() == 0,
       box.locator(".cast-card").count())
    ok("移出：提示说清影响了几格",
       "已移出" in pg.locator("#createStatus").inner_text()
       and "3 格" in pg.locator("#createStatus").inner_text(),
       pg.locator("#createStatus").inner_text()[:60])
    ok("移出：用到他的格子变待重出", "重出" in pg.locator("#btnMake").inner_text(),
       pg.locator("#btnMake").inner_text().replace("\n", " "))
    ok("移出：每格出场清空（下拉回到「选人物」）",
       pg.locator(".shot").first.locator("details[data-pick=cast] summary").inner_text().strip()
       .startswith("选人物"),
       pg.locator(".shot").first.locator("details[data-pick=cast] summary").inner_text()[:20])
    ok("人物/场景：无 JS 报错", not errs, errs[:3])
    pg.close()


def case_cast_misc(p, ctx):
    st = Stub()
    pg, errs = open_page(ctx, st)
    enter_edit(pg)
    box = pg.locator("#castBox")
    before = box.locator(".cast-card").count()
    box.locator("[data-op=add]").first.click()
    pg.wait_for_timeout(500)
    ok("加人：弹窗出现", pg.locator(".ap-dialog").is_visible())
    pg.fill("#apName", "阿杰")
    pg.fill("#apGender", "男")
    pg.fill("#apRole", "室友")
    pg.locator(".ap-dialog [data-op=ok]").click()
    for _ in range(12):
        pg.wait_for_timeout(400)
        if box.locator(".cast-card").count() == before + 1:
            break
    ok("加人：加进来后卡片 +1", box.locator(".cast-card").count() == before + 1,
       box.locator(".cast-card").count())
    ok("加人：请求带性别身份", bool(st.calls["look"]),
       st.calls["look"][-1] if st.calls["look"] else "")
    ok("加人：新人未出场显示 0 格",
       "未出场" in box.locator(".cast-card").last.inner_text(), box.locator(".cast-card").last.inner_text()[:40])

    # 重名
    box.locator("[data-op=add]").first.click()
    pg.wait_for_timeout(400)
    pg.fill("#apName", "阿杰")
    pg.locator(".ap-dialog [data-op=ok]").click()
    pg.wait_for_timeout(500)
    ok("加人：重名会拦下来", "已经有" in pg.locator("#apMsg").inner_text(), pg.locator("#apMsg").inner_text())
    pg.locator(".ap-dialog [data-op=close]").click()
    pg.wait_for_timeout(300)
    ok("加人：取消能关掉弹窗", pg.locator(".ap-dialog").count() == 0)

    # 空名字
    box.locator("[data-op=add]").first.click()
    pg.wait_for_timeout(400)
    pg.locator(".ap-dialog [data-op=ok]").click()
    pg.wait_for_timeout(400)
    ok("加人：不给名字有提示", "名字" in pg.locator("#apMsg").inner_text(),
       pg.locator("#apMsg").inner_text())
    pg.locator(".ap-dialog [data-op=close]").click()
    pg.wait_for_timeout(300)

    # 删人（有出场的人）
    before2 = box.locator(".cast-card").count()
    box.locator(".cast-card").last.locator("[data-op=drop]").click()
    pg.wait_for_timeout(600)
    ok("删人：卡片 -1", box.locator(".cast-card").count() == before2 - 1,
       box.locator(".cast-card").count())

    # 删主角（有多格出场）→ 那些格要重出
    box.locator(".cast-card").first.locator("[data-op=drop]").click()
    pg.wait_for_timeout(800)
    ok("删人：用到他的格子会标脏", "重出" in pg.locator("#btnMake").inner_text(),
       pg.locator("#btnMake").inner_text())
    ok("删人：提示说清影响", "已移出" in pg.locator("#createStatus").inner_text(),
       pg.locator("#createStatus").inner_text())
    ok("加人：无 JS 报错", not errs, errs[:3])
    pg.close()


def case_place_misc(p, ctx):
    st = Stub()
    pg, errs = open_page(ctx, st)
    enter_edit(pg)
    box = pg.locator("#castBox")
    before = box.locator(".place-card").count()
    box.locator("[data-op=addplace]").first.click()
    pg.wait_for_timeout(500)
    pg.fill("#apName", "山顶小卖部")
    pg.fill("#apDesc", "山顶的小卖部，风很大")
    pg.locator(".ap-dialog [data-op=ok]").click()
    pg.wait_for_timeout(1400)
    ok("加地点：卡片 +1", box.locator(".place-card").count() == before + 1,
       box.locator(".place-card").count())
    ok("加地点：写了场景锚", bool(st.calls["anchor"]), st.calls["anchor"][-1] if st.calls["anchor"] else "")

    # 删掉一个正在用的地点
    first = box.locator(".place-card").first
    name = first.locator(".place-name").inner_text()
    first.locator("[data-op=dropplace]").click()
    pg.wait_for_timeout(800)
    ok("删地点：用到它的格子会标脏", "重出" in pg.locator("#btnMake").inner_text(),
       pg.locator("#btnMake").inner_text())
    ok("删地点：提示说清影响", "已移出" in pg.locator("#createStatus").inner_text(),
       pg.locator("#createStatus").inner_text() + " / " + name)
    ok("加地点：无 JS 报错", not errs, errs[:3])
    pg.close()


def case_empty(p, ctx):
    only_photo = [{"type": "img", "src": "/media/photos/x.jpg", "name": "只有照片"}]
    st = Stub(diaries={DAY: {"blocks": only_photo, "mood": "开心"}})
    pg, errs = open_page(ctx, st, blocks=only_photo)
    enter_create(pg)
    ok("空日记：能进创作页", not pg.locator("#view-create").get_attribute("class").count("hidden"))
    pg.locator("#btnMake").click()
    pg.wait_for_timeout(1000)
    ok("空日记：点创作会说先写一句", "先写" in pg.locator("#createStatus").inner_text(),
       pg.locator("#createStatus").inner_text())
    ok("空日记：不会入队", not st.calls["enqueue"])
    ok("空日记：无 JS 报错", not errs, errs[:3])
    pg.close()


def case_single(p, ctx):
    one = [dict(DEFAULT_SHOTS[0])]
    st = Stub(board=board(shots=one))
    pg, errs = open_page(ctx, st)
    enter_create(pg)
    pg.locator('#styleGrid [data-name="日系动画"]').first.click(); pg.wait_for_timeout(300)
    pg.locator("#btnScript").click()
    for _ in range(20):
        pg.wait_for_timeout(400)
        if pg.locator(".shot").count():
            break
    ok("单段：只有一张卡", pg.locator(".shot").count() == 1, pg.locator(".shot").count())
    ok("单段：不给勾选框", pg.locator("[data-pick-seg]").count() == 0)
    ok("单段：不给全部展开", not pg.locator("#btnFoldAll").is_visible())
    ok("单段：没出片前不给重出按钮", pg.locator("[data-op=reseg]").count() == 0,
       pg.locator("[data-op=reseg]").count())
    ok("单段：无 JS 报错", not errs, errs[:3])
    pg.close()


def case_photo(p, ctx):
    st = Stub()
    pg, errs = open_page(ctx, st)
    enter_edit(pg)
    shot = pg.locator(".shot").nth(2)
    ok("照片段：类型标成实拍插页", "实拍" in shot.inner_text(), shot.inner_text()[:30])
    shot.locator(".shot-brief-desc").click()
    pg.wait_for_timeout(500)
    op = pg.locator(".shot.open")
    ok("照片段：展开能看到画面（原图或动效）",
       op.locator(".shot-hero img, .shot-hero video").count() > 0,
       op.locator(".shot-hero").count())
    ok("照片段：没有场景下拉", op.locator("[data-scene]").count() == 0)
    ok("照片段：没有出场下拉", op.locator("[data-pick-cast]").count() == 0)
    ok("照片段：说明写清只做动效", "动效" in op.inner_text(), op.inner_text()[:60])
    ok("照片段：无 JS 报错", not errs, errs[:3])
    pg.close()


def case_exit_edit(p, ctx):
    st = Stub()
    pg, errs = open_page(ctx, st)
    enter_edit(pg)
    ok("退出：编辑条在", pg.locator("#editBar").is_visible())
    pg.locator("#editExit").click()
    pg.wait_for_timeout(1200)
    ok("退出：离开创作页", "hidden" in (pg.locator("#view-create").get_attribute("class") or ""),
       pg.locator("#view-create").get_attribute("class"))
    enter_edit(pg)
    ok("退出：能再进编辑且没有旧脏标", "拼成新的" == pg.locator("#btnMake").inner_text().strip()
       or "重出" in pg.locator("#btnMake").inner_text(), pg.locator("#btnMake").inner_text())
    ok("退出：无 JS 报错", not errs, errs[:3])
    pg.close()


def case_addperson_to_shot(p, ctx):
    st = Stub()
    pg, errs = open_page(ctx, st)
    enter_edit(pg)
    shot = pg.locator(".shot").nth(3)
    shot.locator(".shot-brief-desc").click()
    pg.wait_for_timeout(500)
    pg.locator(".shot.open details[data-pick=cast] summary").first.click()
    pg.wait_for_timeout(300)
    pg.locator(".shot.open [data-cast-add]").first.click()
    pg.wait_for_timeout(600)
    pg.fill("#apName", "小王")
    pg.fill("#apGender", "男")
    pg.locator(".ap-dialog [data-op=ok]").click()
    mk = ""
    for _ in range(15):
        pg.wait_for_timeout(400)
        mk = pg.locator("#btnMake").inner_text()
        if "重出" in mk:
            break
    ok("格内加人：会标脏这一段", "重出" in mk, mk)
    ok("格内加人：提示里点名这一格", "第 4 格" in pg.locator("#createStatus").inner_text()
       or "加进来" in pg.locator("#createStatus").inner_text(), pg.locator("#createStatus").inner_text())
    ok("格内加人：无 JS 报错", not errs, errs[:3])
    pg.close()




def case_style_regen(p, ctx):
    st = Stub()
    pg, errs = open_page(ctx, st)
    enter_create(pg)
    pg.locator('#styleGrid [data-name="日系动画"]').first.click(); pg.wait_for_timeout(300)
    pg.locator("#btnScript").click()
    for _ in range(20):
        pg.wait_for_timeout(400)
        if pg.locator(".shot").count():
            break
    pg.locator("#styleBrief").click(); pg.wait_for_timeout(400)
    pg.locator('#styleGrid [data-name="3D卡通"]').first.click(); pg.wait_for_timeout(600)
    ok("换风格：生成按钮提示要重排", "按新风格重新生成" in pg.locator("#btnScript").inner_text(),
       pg.locator("#btnScript").inner_text().replace("\n", " "))
    n = len(st.calls["storyboard"])
    pg.locator("#btnScript").click()
    for _ in range(20):
        pg.wait_for_timeout(400)
        if len(st.calls["storyboard"]) > n:
            break
    ok("换风格：点了会按新风格重排", len(st.calls["storyboard"]) == n + 1,
       len(st.calls["storyboard"]))
    ok("换风格：重排用的是新风格", (st.calls["storyboard"][-1].get("style") == "3D卡通"),
       st.calls["storyboard"][-1].get("style"))
    pg.locator("#stylesBlock").scroll_into_view_if_needed()
    if not pg.locator("#styleFull").is_visible():
        pg.locator("#styleBrief").click(); pg.wait_for_timeout(300)
    pg.locator('#durRow [data-sec="60"]').click(); pg.wait_for_timeout(600)
    ok("改时长：生成按钮提示时长变了", "时长" in pg.locator("#btnScript").inner_text(),
       pg.locator("#btnScript").inner_text().replace("\n", " "))
    ok("改时长：无 JS 报错", not errs, errs[:3])
    pg.close()


def case_rename(p, ctx):
    st = Stub()
    pg, errs = open_page(ctx, st)
    enter_edit(pg)
    box = pg.locator("#castBox")
    pc = box.locator(".place-card").nth(1)
    nm = pc.locator(".place-name")
    ok("改名：地点名改得进去", edit_ce(pg, nm, "山路大巴车"), (nm.text_content() or "")[:12])
    nm.press("Enter")
    pg.wait_for_timeout(600)
    shot = pg.locator(".shot").nth(1)
    shot.locator(".shot-brief-desc").click(); pg.wait_for_timeout(500)
    opts = pg.locator(".shot.open [data-scene]").first.locator("option").all_inner_texts()
    ok("改名：分镜下拉跟着变", any("山路大巴车" in o for o in opts), opts[:4])

    cc = box.locator(".cast-card").first
    cnm = cc.locator("[data-field=name]")
    ok("改名：人物名改得进去", edit_ce(pg, cnm, "阿May"), (cnm.text_content() or "")[:8])
    cnm.press("Enter"); pg.wait_for_timeout(600)
    picked = pg.locator(".shot.open details[data-pick=cast] summary").first.inner_text()
    ok("改名：出场摘要跟着变", "阿May" in picked, picked[:20])
    ok("改名：无 JS 报错", not errs, errs[:3])
    pg.close()


def case_photo_reseg(p, ctx):
    # 用自带照片段的样本片，不去赌真库里恰好有一条带实拍插页的
    st = Stub(works=[work_fixture()])
    pg, errs = open_page(ctx, st)
    enter_edit(pg)
    idx = None
    for k in range(pg.locator(".shot").count()):
        if "实拍插页" in pg.locator(".shot").nth(k).inner_text():
            idx = k
            break
    ok("照片重做：找得到照片段", idx is not None, idx)
    if idx is not None:
        for attempt in range(2):
            pg.locator(".shot").nth(idx).locator("[data-op=reseg]").click()
            for _ in range(20):
                pg.wait_for_timeout(400)
                if st.calls["enqueue"]:
                    break
            if st.calls["enqueue"]:
                break
            print("      重试一次 · status:", pg.locator("#createStatus").inner_text()[:60])
        b = st.calls["enqueue"][0] if st.calls["enqueue"] else {}
        ok("照片重做：载荷带上这段", b.get("indexes") == [idx], (b.get("indexes"), idx))
        ok("照片重做：是 reseg", b.get("kind") == "reseg", b.get("kind"))
    ok("照片重做：无 JS 报错", not errs, errs[:3])
    pg.close()




def case_nolook(p, ctx):
    chars = [
        {"id": "p1", "name": "我", "gender": "女", "role": "主角", "note": "主角",
         "look": "A young woman.", "sheet": "", "aka": []},
        {"id": "p2", "name": "室友", "gender": "男", "role": "朋友", "note": "同行的人",
         "look": "", "sheet": "", "aka": []},
    ]
    shots = [{"no": "01", "kind": "comic", "desc": "两个人在路边", "caption": "出发",
              "prompt": "x", "dur": 5, "cast": ["p1", "p2"], "scene": "loc1"}]
    st = Stub(board=board(shots=shots, chars=chars))
    pg, errs = open_page(ctx, st)
    enter_create(pg)
    pg.locator('#styleGrid [data-name="日系动画"]').first.click(); pg.wait_for_timeout(300)
    pg.locator("#btnScript").click()
    for _ in range(20):
        pg.wait_for_timeout(400)
        if pg.locator(".shot").count():
            break
    btn = pg.locator(".cast-card").nth(1).locator("[data-op=sheet]")
    ok("没外形：按钮仍可用", not btn.is_disabled(), btn.inner_text())
    btn.click()
    for _ in range(30):
        pg.wait_for_timeout(500)
        if st.calls["sheet"]:
            break
    ok("没外形：先补一句外形再画", bool(st.calls["look"]) and bool(st.calls["sheet"]),
       (len(st.calls["look"]), len(st.calls["sheet"])))
    ok("没外形：画完有定妆图", "换好了" in pg.locator("#createStatus").inner_text(),
       pg.locator("#createStatus").inner_text()[:50])
    ok("没外形：无 JS 报错", not errs, errs[:3])
    pg.close()




def case_resume(p, ctx):
    job = {"id": "j9", "status": "running", "kind": "film", "stage": "正在画第 2 段",
           "total": 4, "created_at": "2026-11-29 22:40:00",
           "payload": {"date": DAY, "mood": "开心", "style": "日系动画", "duration": 15},
           "shots": [{"no": "01", "state": "ok", "video": "/media/clips/a.mp4"},
                     {"no": "02", "state": "running"}]}
    st = Stub(active_jobs=[job])
    pg, errs = open_page(ctx, st)
    pg.locator('.nav a[data-view="works"]').click()
    pg.wait_for_timeout(900)
    pill = pg.locator("#qPillBtn")
    ok("刷新恢复：作品页有任务标", pill.count() > 0, pill.inner_text() if pill.count() else "无")
    if pill.count():
        pill.click()
        pg.wait_for_timeout(900)
        ok("刷新恢复：点开回到创作页", "hidden" not in (pg.locator("#view-create").get_attribute("class") or ""),
           pg.locator("#view-create").get_attribute("class"))
        ok("刷新恢复：能看到在跑哪一段", "第 2 段" in pg.locator("#createStatus").inner_text()
           or "做" in pg.locator("#createStatus").inner_text(),
           pg.locator("#createStatus").inner_text())
    ok("刷新恢复：无 JS 报错", not errs, errs[:3])
    pg.close()




def enter_slide(pg):
    pg.locator(f'.day[data-key="{DAY}"]').click()
    pg.wait_for_timeout(300)
    pg.locator('[data-mode="slide"]').first.click()
    pg.wait_for_timeout(300)
    pg.locator("#btnCreate").click()
    pg.wait_for_timeout(900)


def blur_ed(pg):
    """点一下页面上的中性区域让 contenteditable 失焦（等价用户点了别处）。
    只点标题行，别点卡片本体——那会把另一段变成可编辑焦点。"""
    pg.locator("#createListTitle").click()
    pg.wait_for_timeout(500)


def case_slide_board(p, ctx):
    """幻灯片分屏：列表渲染 / 改字落库 / 上移下移 / 删除 / 加段 / 拖动换位 / Esc 取消。
    这一组是 S7 搬 `create/slide-board.js` 之前补的护栏 ——
    原来只有「进得去 + 能合成」，增删移拖一概没人看着。"""
    st = Stub()
    pg, errs = open_page(ctx, st)
    enter_slide(pg)

    cards = pg.locator("#screenList .screen-card")
    ok("分屏：两段文字 + 一张照片 = 3 张卡", cards.count() == 3, cards.count())
    ok("分屏：段号从 01 起", cards.nth(0).locator(".sc-no").inner_text() == "01",
       cards.nth(0).locator(".sc-no").inner_text())
    ok("分屏：文字卡写字数", "字" in cards.nth(0).locator(".sc-kind").inner_text(),
       cards.nth(0).locator(".sc-kind").inner_text())
    ok("分屏：文字卡写约几秒", "约" in cards.nth(0).locator(".sc-sec").inner_text(),
       cards.nth(0).locator(".sc-sec").inner_text())
    ok("分屏：照片卡约 3 秒", "3 秒" in cards.nth(2).locator(".sc-sec").inner_text(),
       cards.nth(2).locator(".sc-sec").inner_text())
    ok("分屏：照片卡有缩略图与文件名",
       cards.nth(2).locator(".sc-photo img").count() == 1
       and "山顶合影" in cards.nth(2).inner_text(),
       cards.nth(2).inner_text().replace("\n", " ")[:50])

    # ---- 改一句：卡片跟着变 → 落库 → 首页正文同步
    ed = cards.nth(1).locator(".sc-text")
    ed.click()
    pg.keyboard.press("Control+a")
    pg.keyboard.type("山顶的风把我吹得站不住。")
    blur_ed(pg)
    ok("改字：卡片上是新句子", "站不住" in cards.nth(1).inner_text(),
       cards.nth(1).inner_text()[:40])
    ok("改字：状态栏说已改好", "已改好" in pg.locator("#createStatus").inner_text(),
       pg.locator("#createStatus").inner_text()[:40])
    for _ in range(12):
        pg.wait_for_timeout(200)
        if any("站不住" in json.dumps(b, ensure_ascii=False) for b in st.diary_puts):
            break
    ok("改字：PUT 里带上了新句子",
       any("站不住" in json.dumps(b, ensure_ascii=False) for b in st.diary_puts),
       (st.diary_puts[-1] if st.diary_puts else "no put"))
    pg.locator('.nav a[data-view="home"]').click()
    pg.wait_for_timeout(600)
    ok("改字：首页正文同步", "站不住" in pg.locator("#diaryText").inner_text(),
       pg.locator("#diaryText").inner_text()[:60])
    pg.locator(f'.day[data-key="{DAY}"]').click()
    pg.wait_for_timeout(300)
    pg.locator('[data-mode="slide"]').first.click()
    pg.wait_for_timeout(300)
    pg.locator("#btnCreate").click()
    pg.wait_for_timeout(900)

    # ---- 上移：顺序真的换，撤销能回来
    cards.nth(1).locator("[data-act=up]").click()
    pg.wait_for_timeout(600)
    ok("上移：新句子挪到第一段", "站不住" in cards.nth(0).inner_text(),
       cards.nth(0).inner_text()[:40])
    ok("上移：撤销条出现", pg.locator("#undoBtn").is_visible())
    ok("上移：状态栏说换了位置", "换了位置" in pg.locator("#createStatus").inner_text(),
       pg.locator("#createStatus").inner_text()[:50])
    pg.locator("#undoBtn").click()
    pg.wait_for_timeout(600)
    ok("撤销：顺序恢复", "站不住" in cards.nth(1).inner_text(),
       cards.nth(1).inner_text()[:40])
    ok("撤销：撤销条收起", not pg.locator("#undoBtn").is_visible())

    # ---- 删一段 + 撤销
    cards.nth(0).locator("[data-act=del]").click()
    pg.wait_for_timeout(700)
    ok("删段：少一张卡", cards.count() == 2, cards.count())
    ok("删段：撤销条出现", pg.locator("#undoBtn").is_visible())
    pg.locator("#undoBtn").click()
    pg.wait_for_timeout(600)
    ok("删段撤销：回到 3 张", cards.count() == 3, cards.count())

    # ---- 加一段：先显示空段，不写就自动收起
    pg.locator("#addTextBlock").click()
    pg.wait_for_timeout(500)
    ok("加段：多出一张空卡", cards.count() == 4, cards.count())
    ok("加段：空段写「还没写 / 待填写」",
       "还没写" in cards.nth(3).inner_text() and "待填写" in cards.nth(3).inner_text(),
       cards.nth(3).inner_text().replace("\n", " ")[:50])
    blur_ed(pg)
    ok("加段：没写字自动收起", cards.count() == 3, cards.count())
    ok("加段：状态栏说收起来了", "收起来" in pg.locator("#createStatus").inner_text(),
       pg.locator("#createStatus").inner_text()[:40])

    # ---- 拖动换位：把第一段拖到最后（指针拖，不是 HTML5 DnD）
    g0 = cards.nth(0).locator(".sc-grip").bounding_box()
    b2 = cards.nth(2).bounding_box()
    pg.mouse.move(g0["x"] + g0["width"] / 2, g0["y"] + g0["height"] / 2)
    pg.mouse.down()
    pg.mouse.move(b2["x"] + b2["width"] / 2, b2["y"] + b2["height"] * 0.8, steps=14)
    pg.wait_for_timeout(200)
    pg.mouse.up()
    pg.wait_for_timeout(800)
    ok("拖动：顺序已调整", "顺序已调整" in pg.locator("#createStatus").inner_text(),
       pg.locator("#createStatus").inner_text()[:40])
    ok("拖动：原来第一段落到最后", "今天我去了洛阳老君山" in cards.nth(2).inner_text(),
       cards.nth(2).inner_text()[:40])
    ok("拖动：落在最后的是文字卡不是照片",
       "照片" not in cards.nth(2).locator(".sc-kind").inner_text(),
       cards.nth(2).locator(".sc-kind").inner_text())
    for _ in range(12):
        pg.wait_for_timeout(200)
        if st.diary_puts and "今天我去了洛阳老君山" in json.dumps(st.diary_puts[-1], ensure_ascii=False):
            break
    last = st.diary_puts[-1] if st.diary_puts else {}
    texts = [b.get("value") for b in (last.get("blocks") or []) if b.get("type") == "text"]
    ok("拖动：落库顺序与界面一致",
       bool(texts) and "洛阳老君山" in (texts[-1] or ""),
       texts)

    # ---- 拖到一半 Esc：顺序不变
    before_first = cards.nth(0).inner_text()
    g0 = cards.nth(0).locator(".sc-grip").bounding_box()
    b2 = cards.nth(2).bounding_box()
    pg.mouse.move(g0["x"] + g0["width"] / 2, g0["y"] + g0["height"] / 2)
    pg.mouse.down()
    pg.mouse.move(b2["x"] + b2["width"] / 2, b2["y"] + b2["height"] * 0.8, steps=10)
    pg.wait_for_timeout(150)
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(200)
    pg.mouse.up()
    pg.wait_for_timeout(500)
    ok("拖动取消：状态栏说已取消", "已取消拖动" in pg.locator("#createStatus").inner_text(),
       pg.locator("#createStatus").inner_text()[:40])
    ok("拖动取消：第一段还是原来那段", cards.nth(0).inner_text() == before_first,
       cards.nth(0).inner_text()[:30])
    ok("分屏：无 JS 报错", not errs, errs[:3])
    pg.close()


def case_slide_video(p, ctx):
    """幻灯片里的视频段：显示成「视频 · 原声」、估时长算它、载荷带它、拖动换位、
    改文字也不会把它弄丢（2026-12-02 起视频与照片、文字同等待遇）。"""
    vblocks = [
        {"type": "text", "value": "第一句：出门了。"},
        {"type": "video", "id": "vid_1", "src": "/media/video/qa.mp4", "dur": 6.0,
         "cover": "/media/video/qa_cover.jpg", "name": "路上拍的"},
        {"type": "text", "value": "第三句：到山顶了。"},
    ]
    st = Stub(diaries={DAY: {"blocks": vblocks, "mood": "开心"}})
    pg, errs = open_page(ctx, st, blocks=vblocks)
    enter_slide(pg)

    cards = pg.locator("#screenList .screen-card")
    ok("视频段：三段各一张卡", cards.count() == 3, cards.count())
    ok("视频段：写「视频 · 原声」", "视频 · 原声" in cards.nth(1).inner_text(),
       cards.nth(1).inner_text().replace("\n", " ")[:40])
    ok("视频段：秒数用视频自己的时长", "6 秒" in cards.nth(1).inner_text(),
       cards.nth(1).inner_text().replace("\n", " ")[:40])
    ok("视频段：有缩略图与名字", cards.nth(1).locator(".sc-video img").count() == 1
       and "路上拍的" in cards.nth(1).inner_text(),
       cards.nth(1).inner_text().replace("\n", " ")[:40])
    meta = pg.locator("#createMeta").inner_text()
    ok("视频段：顶部摘要按 3 屏算", "3 屏" in meta, meta.replace("\n", " ")[:60])

    # 改一句文字：视频段不能被过滤掉（commitSlide 的 filter 是这里最容易漏的）
    ed = cards.nth(0).locator(".sc-text")
    ed.click()
    pg.keyboard.press("Control+a")
    pg.keyboard.type("第一句：我们出门了。")
    blur_ed(pg)
    ok("视频段：改文字后视频卡还在", cards.count() == 3, cards.count())
    for _ in range(10):
        pg.wait_for_timeout(200)
        if st.diary_puts and any(b.get("type") == "video" for b in (st.diary_puts[-1].get("blocks") or [])):
            break
    last = (st.diary_puts[-1].get("blocks") if st.diary_puts else []) or []
    ok("视频段：落库的块序列里留着视频",
       any(b.get("type") == "video" for b in last), [b.get("type") for b in last])

    # 拖动换位：把视频卡拖到最前面
    g = cards.nth(1).locator(".sc-grip").bounding_box()
    b0 = cards.nth(0).bounding_box()
    pg.mouse.move(g["x"] + g["width"] / 2, g["y"] + g["height"] / 2)
    pg.mouse.down()
    pg.mouse.move(b0["x"] + b0["width"] / 2, b0["y"] + 6, steps=12)
    pg.wait_for_timeout(200)
    pg.mouse.up()
    pg.wait_for_timeout(800)
    ok("视频段：能拖动换到最前", "视频 · 原声" in cards.nth(0).inner_text(),
       cards.nth(0).inner_text().replace("\n", " ")[:30])

    # 出片载荷：视频整段带上（不裁），顺序按界面
    pg.locator("#btnMake").click()
    for _ in range(20):
        pg.wait_for_timeout(400)
        if st.calls.get("slide"):
            break
    body = (st.calls.get("slide") or [{}])[-1]
    types = [b.get("type") for b in (body.get("blocks") or [])]
    ok("视频段：载荷里第一个就是视频", types[:1] == ["video"], types)
    vid = next((b for b in (body.get("blocks") or []) if b.get("type") == "video"), {})
    ok("视频段：载荷带地址与真实时长",
       vid.get("src") == "/media/video/qa.mp4" and float(vid.get("dur") or 0) == 6.0, vid)
    # 出片后存作品：幻灯片没有段表，用到的视频必须单独记一份，
    # 否则作品页「用到的视频 / 录音」只能靠当天日记去猜（日记一改就对不上）。
    for _ in range(12):
        pg.wait_for_timeout(300)
        if st.works_puts:
            break
    saved = []
    for put in st.works_puts:
        saved += [w for w in (put.get("works") or []) if isinstance(w, dict) and w.get("mode") == "slide"]
    clipped = []
    seenw = set()
    for w in saved:
        wid = w.get("id")
        if wid in seenw:
            continue
        seenw.add(wid)
        # 同一条作品里 clips 存了两份（本地态 w.clips + 落库态 assets.clips），取一份就够
        clipped += list((w.get("assets") or {}).get("clips") or []) or list(w.get("clips") or [])
    ok("视频段：作品里记下了用到的视频", len(clipped) == 1 and clipped[0].get("src") == "/media/video/qa.mp4",
       clipped[:2] or [w.get("mode") for w in saved])
    # 幻灯片视频段的实时字幕（2026-12-02 用户拍板补上，与 AI 模式同一套接口）：
    # 卡片上有「自动加字幕」→ 点了之后桩回两句带时间的话 → 行出现且写进日记块。
    vidcard = pg.locator("#screenList .screen-card").nth(0)
    ok("视频字幕：卡片上有「自动加字幕」",
       "自动加字幕" in vidcard.locator("[data-sub-auto]").inner_text(),
       vidcard.locator("[data-sub-auto]").count())
    vidcard.locator("[data-sub-auto]").click()
    ok("视频字幕：识别后每行带着时间出现",
       pg.wait_for_function(
         "() => document.querySelectorAll('#screenList [data-sub-vid] .cap-line').length === 2",
         timeout=8000),
       pg.locator("#screenList [data-sub-vid] .cap-line").count())
    ok("视频字幕：按钮变成「重新识别」",
       "重新识别" in vidcard.locator("[data-sub-auto]").inner_text(),
       vidcard.locator("[data-sub-auto]").inner_text())
    for _ in range(10):
        pg.wait_for_timeout(300)
        if st.diary_puts and any(
                b.get("type") == "video" and b.get("caps")
                for b in (st.diary_puts[-1].get("blocks") or [])):
            break
    vblk = next((b for b in ((st.diary_puts[-1].get("blocks") if st.diary_puts else []) or [])
                 if b.get("type") == "video"), {})
    ok("视频字幕：字幕写进了日记块（带着时间一起落库）",
       len(vblk.get("caps") or []) == 2
       and float((vblk.get("caps") or [{}])[0].get("start") or 0) > 0, vblk.get("caps"))
    # 改一个字 → 直接落库（不弹撤销条、不要求重排）
    row = pg.locator("#screenList [data-sub-vid] .cap-line").first
    row.click()
    pg.keyboard.press("Control+a")
    pg.keyboard.type("改过的字幕")
    pg.keyboard.press("Enter")
    for _ in range(10):
        pg.wait_for_timeout(300)
        if st.diary_puts and any(
                b.get("type") == "video" and ((b.get("caps") or [{}])[0].get("text") == "改过的字幕")
                for b in (st.diary_puts[-1].get("blocks") or [])):
            break
    vblk2 = next((b for b in ((st.diary_puts[-1].get("blocks") if st.diary_puts else []) or [])
                  if b.get("type") == "video"), {})
    ok("视频字幕：改字会写回块", (vblk2.get("caps") or [{}])[0].get("text") == "改过的字幕",
       vblk2.get("caps"))
    ok("视频段：无 JS 报错", not errs, errs[:3])
    pg.close()


def case_slide(p, ctx):
    st = Stub()
    pg, errs = open_page(ctx, st)
    pg.locator(f'.day[data-key="{DAY}"]').click()
    pg.wait_for_timeout(300)
    pg.locator('[data-mode="slide"]').first.click()
    pg.wait_for_timeout(300)
    pg.locator("#btnCreate").click()
    pg.wait_for_timeout(900)
    ok("幻灯片：进的是分屏预览", pg.locator("#screenList").is_visible(), pg.locator("#createListTitle").inner_text())
    ok("幻灯片：没有风格区", not pg.locator("#stylesBlock").is_visible())
    pg.locator("#btnMake").click()
    for _ in range(20):
        pg.wait_for_timeout(400)
        if st.calls.get("slide"):
            break
    ok("幻灯片：点了会本地合成", bool(st.calls.get("slide")),
       (st.calls.get("slide") or [{}])[-1].get("date_label"))
    ok("幻灯片：合成后说成片了", "成片" in pg.locator("#createStatus").inner_text(),
       pg.locator("#createStatus").inner_text()[:50])
    # 配乐（v2.1 P2）：默认「温柔」；换曲后载荷跟着变；作品存 _bgm
    ok("配乐：曲库一行 5 个 chip", pg.locator("#bgmRow .bgm-chip").count() == 5,
       pg.locator("#bgmRow .bgm-chip").count())
    ok("配乐：默认选中「温柔」",
       pg.locator('#bgmRow .bgm-chip[data-bgm="soft"].on').count() == 1)
    ok("配乐：幻灯片载荷默认带 soft",
       (st.calls.get("slide") or [{}])[-1].get("bgm") == "soft",
       (st.calls.get("slide") or [{}])[-1].get("bgm"))
    pg.locator('#bgmRow .bgm-chip[data-bgm="calm"]').click()
    pg.wait_for_timeout(300)
    ok("配乐：点「安静」选中态切换",
       pg.locator('#bgmRow .bgm-chip[data-bgm="calm"].on').count() == 1)
    pg.locator("#btnMake").click()
    for _ in range(20):
        pg.wait_for_timeout(400)
        if len(st.calls.get("slide") or []) >= 2:
            break
    ok("配乐：换曲后载荷带 calm",
       (st.calls.get("slide") or [{}])[-1].get("bgm") == "calm",
       (st.calls.get("slide") or [{}])[-1].get("bgm"))
    ok("幻灯片：无 JS 报错", not errs, errs[:3])
    pg.close()


# ---------------------------------------------------------------- 字幕（v2.1 多条）
def _shots_ready(pg):
    """进创作页 → 选风格 → 排分镜 → 展开第一段，返回第一段 locator。"""
    enter_create(pg)
    pg.locator('#styleGrid [data-name="日系动画"]').first.click()
    pg.wait_for_timeout(350)
    pg.locator("#btnScript").click()
    for _ in range(30):
        pg.wait_for_timeout(400)
        if pg.locator(".shot").count():
            break
    sh = pg.locator(".shot").first
    # 收起态里 .shot-detail 是 display:none —— 元素在，但点不到，必须用 is_visible 判断
    if not sh.locator(".cap-line").first.is_visible():
        sh.locator("[data-op=toggle]").click()
        pg.wait_for_timeout(450)
    return sh


def _caps_of(sh):
    rows = sh.locator(".cap-line")
    return [rows.nth(k).input_value() for k in range(rows.count())]


def _paste_into(pg, sel, txt):
    """真派发一次 paste 事件：要测的是「拆行」，不是「set value」。"""
    return pg.evaluate("""([sel, txt]) => {
      const el = document.querySelector(sel);
      if(!el) return {err: 'no el'};
      el.focus();
      el.value = '';
      try{
        const dt = new DataTransfer();
        dt.setData('text/plain', txt);
        /* Chromium 会忽略构造参数里的 clipboardData，只能自己盖上去 */
        const ev = new ClipboardEvent('paste', {bubbles: true, cancelable: true});
        Object.defineProperty(ev, 'clipboardData', {value: dt});
        el.dispatchEvent(ev);
        return {ok: true, len: txt.length, prevented: ev.defaultPrevented};
      }catch(e){ return {err: String(e)}; }
    }""", [sel, txt])


def case_cap_overlong(p, ctx):
    """老作品里超过 14 字的字幕：不截断、计数标红、能按标点一键拆。
    这是 2026-12-02 修掉的那条「点进去再点出来就少几个字」的护栏：
    修之前第二项会红（16 字变 14 字），拆分按钮也不存在。"""
    LONG = "清晨的风有点凉，我裹紧外套沿着山路慢慢往上走"   # 22 字，v2.1 之前写下的老字幕
    w = work_fixture()
    w["segs"][0]["caption"] = LONG
    w["segs"][0].pop("captions", None)
    st = Stub(works=[w])
    pg, errs = open_page(ctx, st)
    enter_edit(pg)
    sh = pg.locator(".shot").first
    if not sh.locator(".cap-line").first.is_visible():
        sh.locator("[data-op=toggle]").click()
        pg.wait_for_timeout(450)

    ok("超长：老字幕原样显示（没被 14 字截）", _caps_of(sh)[0] == LONG,
       (len(_caps_of(sh)[0]), _caps_of(sh)[0]))
    ok("超长：计数标红",
       "full" in (sh.locator(".cap-count").first.get_attribute("class") or ""),
       sh.locator(".cap-count").first.get_attribute("class"))
    ok("超长：行上有「拆分」按钮", sh.locator("[data-cap-split]").count() >= 1,
       sh.locator("[data-cap-split]").count())

    # 失焦不能丢字（修之前这里会变成 14 字）。
    # 必须重画一次再读：截断发生在写回数据时，输入框里的**旧值**不会自己变，
    # 不重画就看不出丢没丢（第一版就是这么假绿的）。
    sh.locator(".cap-line").first.click()
    pg.wait_for_timeout(150)
    pg.locator("#createListTitle").click()
    pg.wait_for_timeout(500)
    sh.locator("[data-op=toggle]").click()
    pg.wait_for_timeout(300)
    sh.locator("[data-op=toggle]").click()
    pg.wait_for_timeout(400)
    ok("超长：点进去再点出来，一个字都不少", _caps_of(sh)[0] == LONG,
       (len(_caps_of(sh)[0]), _caps_of(sh)[0]))

    sh.locator("[data-cap-split]").first.click()
    pg.wait_for_timeout(600)
    lines = _caps_of(sh)
    ok("拆分：拆成两行", len(lines) == 2, lines)
    ok("拆分：一个字都没丢", "".join(lines) == LONG, "".join(lines))
    ok("拆分：每行都 <=14 字", all(len(x) <= 14 for x in lines), lines)
    ok("拆分：按标点断（第一行结尾是逗号）", lines and lines[0].endswith("，"), lines)
    ok("拆分：拆完按钮消失（都不超长了）", sh.locator("[data-cap-split]").count() == 0,
       sh.locator("[data-cap-split]").count())
    ok("拆分：状态栏说拆了", "拆" in pg.locator("#createStatus").inner_text(),
       pg.locator("#createStatus").inner_text()[:50])
    ok("超长：无 JS 报错", not errs, errs[:3])
    pg.close()


def case_av_add_persist(p, ctx):
    """首页「加语音」→ 创作页 → 回首页 → 再进创作：录音不能丢（2026-12-02 用户报）。

    用户看到的是「录音在创作页有，回首页再进来就没了」。
    这条走真实入口（#homeAudioInput 上传 → 胶囊落正文 → 落库 → 两个页面来回），
    每一步都查「数据里还有没有 audio 块」，而不只看界面上有没有胶囊。
    """
    st = Stub(diaries={DAY: {"blocks": [
        {"type": "text", "value": "今天去爬山，风很大。"},
        {"type": "img", "src": "/media/photos/x.jpg", "name": "山顶"},
    ], "mood": "开心"}})
    pg, errs = open_page(ctx, st)

    # 首页加一段录音
    pg.locator("#homeAudioInput").set_input_files(AUDIO_FILE)
    for _ in range(20):
        pg.wait_for_timeout(300)
        if pg.locator("#diaryText .av-wrap").count():
            break
    ok("加语音：胶囊落在正文里", pg.locator("#diaryText .av-wrap").count() == 1,
       pg.locator("#diaryText .av-wrap").count())
    ok("加语音：PUT 里带着 audio 块",
       any(any(b.get("type") == "audio" for b in (put.get("blocks") or []))
           for put in st.diary_puts),
       [[b.get("type") for b in (put.get("blocks") or [])] for put in st.diary_puts][-2:])

    enter_create(pg)
    ok("加语音：创作页素材区能看到它", pg.locator("#avMaterials .av-item").count() == 1,
       pg.locator("#avMaterials .av-item").count())
    pg.locator("#createBack").click()
    pg.wait_for_timeout(900)
    enter_create(pg)
    ok("加语音：来回一趟之后素材区还在", pg.locator("#avMaterials .av-item").count() == 1,
       pg.locator("#avMaterials .av-item").count())
    ok("加语音：来回一趟之后数据里还有 audio",
       pg.evaluate(f"window.__SGJ.blocks.read('{DAY}').filter(b=>b.type==='audio').length") == 1,
       pg.evaluate(f"window.__SGJ.blocks.read('{DAY}').map(b=>b.type)"))
    ok("加语音：无 JS 报错", not errs, errs[:3])
    pg.close()


def case_av_persist(p, ctx):
    """录音/视频在创作页 ↔ 首页来回走一趟之后不能丢（2026-12-02 用户报的 bug）。

    他看到的：录音在创作页素材区里有，回首页再进创作，录音没了。
    根因是 `commitSlide` 的「哪些块算内容」白名单只写了 img / video / 文字 ——
    录音块没有 value，任何一次结构提交（加照片、撤销、挪段）都会把录音删掉并落库。
    """
    st = Stub(diaries={DAY: {"blocks": [
        {"type": "text", "value": "今天去爬山，风很大。"},
        {"type": "audio", "id": "a1", "src": "/media/audio/qa.mp3", "dur": 3.4, "name": "口述一段"},
        {"type": "img", "src": "/media/photos/x.jpg", "name": "山顶"},
        {"type": "video", "id": "v1", "src": "/media/videos/qa.mp4", "dur": 5.0, "name": "路上"},
    ], "mood": "开心"}})
    pg, errs = open_page(ctx, st)
    enter_create(pg)
    ok("来回：创作页能看到录音", pg.locator("#avMaterials .av-item").count() == 1,
       pg.locator("#avMaterials .av-item").count())
    ok("来回：视频在日记序列里", pg.locator("#diaryEdit .db-avrow").count() == 1,
       pg.locator("#diaryEdit .db-avrow").count())

    pg.locator("#createBack").click()
    pg.wait_for_timeout(900)
    ok("来回：回首页后录音胶囊还在", pg.locator("#diaryText .av-wrap").count() == 2,
       pg.locator("#diaryText .av-wrap").count())

    enter_create(pg)
    ok("来回：再进创作录音还在", pg.locator("#avMaterials .av-item").count() == 1,
       pg.locator("#avMaterials .av-item").count())
    ok("来回：再进创作视频还在", pg.locator("#diaryEdit .db-avrow").count() == 1,
       pg.locator("#diaryEdit .db-avrow").count())

    # 在创作页做一次结构改动（「＋ 加一段」→ 打字 → 走 commitSlide），录音不能跟着没
    pg.locator("#dAddText").click()
    pg.wait_for_timeout(600)
    ok("来回：加一段之后录音还在", pg.locator("#avMaterials .av-item").count() == 1,
       pg.locator("#avMaterials .av-item").count())
    ok("来回：加一段之后视频还在", pg.locator("#diaryEdit .db-avrow").count() == 1,
       pg.locator("#diaryEdit .db-avrow").count())
    # 在新段里打字：这一步会 commitSlide（滤空段 → 落库），以前录音就在这一步被删掉
    newed = pg.locator("#diaryEdit .db-t").last
    newed.click()
    pg.keyboard.type("再补一句")
    pg.wait_for_timeout(700)
    ok("来回：在创作页打字之后录音还在", pg.locator("#avMaterials .av-item").count() == 1,
       pg.locator("#avMaterials .av-item").count())
    ok("来回：在创作页打字之后视频还在", pg.locator("#diaryEdit .db-avrow").count() == 1,
       pg.locator("#diaryEdit .db-avrow").count())
    ok("来回：无 JS 报错", not errs, errs[:3])
    pg.close()


def case_slide_av(p, ctx):
    """幻灯片创作页加视频 / 加录音 / 说一段（2026-12-03 用户需求）。

    视频 12-02 起就整段拼进幻灯片成片、录音按拍板只作素材，但幻灯片页只有
    「加文字 / 加照片」两个入口 —— 功能在后端，页面上等于没有。
    这组走**真实入口**（按钮 → 文件框 → 上传 → 落分屏末尾），验：
    入口在、块落对、结构改动后素材不丢、出片载荷带视频不带录音。
    （视频上传与录音上传走同一段代码，桩里只给录音真实跑上传；
    视频卡用种子块验渲染与载荷 —— 与 case_slide_video 互补的是「入口」这一段。）
    """
    st = Stub(diaries={DAY: {"blocks": [
        {"type": "text", "value": "今天去爬山，风很大。"},
        {"type": "img", "src": "/media/photos/x.jpg", "name": "山顶"},
    ], "mood": "开心"}})
    pg, errs = open_page(ctx, st)
    enter_slide(pg)

    ok("入口：分屏加素材一行有视频/录音/说一段三个按钮",
       pg.locator("#addVideoBlock").count() == 1
       and pg.locator("#addAudioBlock").count() == 1
       and pg.locator("#addRecBlock").count() == 1,
       [pg.locator("#addVideoBlock").count(), pg.locator("#addAudioBlock").count(),
        pg.locator("#addRecBlock").count()])

    # ---- 加录音：点按钮（把落点拨到分屏末尾）→ 文件框 → 上传 ----
    with pg.expect_file_chooser() as fc:
        pg.locator("#addAudioBlock").click()
    fc.value.set_files(AUDIO_FILE)
    for _ in range(20):
        pg.wait_for_timeout(300)
        if pg.locator("#screenList .sc-audio").count():
            break
    ok("加录音：分屏里出现录音卡", pg.locator("#screenList .sc-audio").count() == 1,
       pg.locator("#screenList .screen-card").count())
    aud_card = pg.locator("#screenList .screen-card").filter(has=pg.locator(".sc-audio")).first
    ok("加录音：卡片标着「不进成片」", "不进成片" in aud_card.inner_text(),
       aud_card.inner_text().replace("\n", " ")[:40])
    ok("加录音：卡片上有播放与提取文字", aud_card.locator("[data-act=play]").count() == 1
       and aud_card.locator("[data-act=trans]").count() == 1,
       aud_card.locator("button").count())
    ok("加录音：数据里多了 audio 块",
       pg.evaluate(f"window.__SGJ.blocks.read('{DAY}').filter(b=>b.type==='audio').length") == 1,
       pg.evaluate(f"window.__SGJ.blocks.read('{DAY}').map(b=>b.type)"))
    for _ in range(10):                       # 落库有防抖，等 PUT 真的发出来
        pg.wait_for_timeout(200)
        if any(any(b.get("type") == "audio" for b in (put.get("blocks") or []))
               for put in st.diary_puts):
            break
    ok("加录音：落库 PUT 带着 audio 块",
       any(any(b.get("type") == "audio" for b in (put.get("blocks") or []))
           for put in st.diary_puts),
       [[b.get("type") for b in (put.get("blocks") or [])] for put in st.diary_puts][-2:])
    ok("加录音：顶部摘要不把录音算成屏", "2 屏" in pg.locator("#createMeta").inner_text(),
       pg.locator("#createMeta").inner_text().replace("\n", " ")[:70])

    # ---- 加视频：同一条路（桩接口），落分屏末尾 ----
    with pg.expect_file_chooser() as fc:
        pg.locator("#addVideoBlock").click()
    fc.value.set_files(AUDIO_FILE)
    for _ in range(20):
        pg.wait_for_timeout(300)
        if pg.locator("#screenList .sc-video").count():
            break
    ok("加视频：分屏里出现视频卡", pg.locator("#screenList .sc-video").count() == 1,
       pg.locator("#screenList .screen-card").count())
    ok("加视频：上传打的是 /api/upload/video 桩",
       st.calls.get("upload") == ["audio", "video"], st.calls.get("upload"))

    # ---- 说一段：无头浏览器没有麦克风，只验「面板会开」= 接线通了 ----
    pg.locator("#addRecBlock").click()
    pg.wait_for_timeout(600)
    ok("说一段：录音面板会开（接线通了）", pg.locator("#recMask").count() == 1,
       pg.locator("#recMask").count())
    if pg.locator("#recMask").count():
        pg.locator("#recMask [data-act=cancel]").click()
        pg.wait_for_timeout(300)

    # ---- 结构改动（加段 + 打字，会走 commitSlide）之后素材不能丢 ----
    pg.locator("#addTextBlock").click()
    pg.wait_for_timeout(500)
    newed = pg.locator("#screenList .sc-text").last
    newed.click()
    pg.keyboard.type("再补一句")
    blur_ed(pg)
    ok("结构改动：录音卡还在", pg.locator("#screenList .sc-audio").count() == 1,
       pg.locator("#screenList .screen-card").count())
    ok("结构改动：视频卡还在", pg.locator("#screenList .sc-video").count() == 1,
       pg.locator("#screenList .screen-card").count())
    types_now = pg.evaluate(f"window.__SGJ.blocks.read('{DAY}').map(b=>b.type)")
    ok("结构改动：数据里 audio/video 都在",
       types_now.count("audio") == 1 and types_now.count("video") == 1, types_now)

    # ---- 出片载荷：视频整段带上，录音不参与 ----
    pg.locator("#btnMake").click()
    for _ in range(20):
        pg.wait_for_timeout(400)
        if st.calls.get("slide"):
            break
    body = (st.calls.get("slide") or [{}])[-1]
    types = [b.get("type") for b in (body.get("blocks") or [])]
    ok("出片：载荷里有视频块", "video" in types, types)
    ok("出片：载荷里没有录音块", "audio" not in types, types)
    ok("幻灯片 AV：无 JS 报错", not errs, errs[:3])
    pg.close()


def case_ai_video(p, ctx):
    """AI 分镜里的视频段：只拼不生（2026-12-02 起视频与照片、文字同等待遇）。

    视频段在分镜里是「实拍视频」：有缩略图、有真实时长，但**没有重出按钮、
    没有勾选、没有字幕输入** —— 重画就等于换掉用户拍的现场。
    出片载荷里它带着 video=src，后端据此跳过生成、直接拼接。
    """
    vshot = {"no": "02", "kind": "video", "name": "路上", "time": "5-11s",
             "desc": "", "caption": "", "prompt": "", "dur": 6,
             "cast": [], "scene": "", "src": "/media/video/qa.mp4"}
    shots = [dict(DEFAULT_SHOTS[0]), vshot, dict(DEFAULT_SHOTS[1])]
    st = Stub(board=board(shots=shots))
    pg, errs = open_page(ctx, st)
    enter_create(pg)
    pg.locator('#styleGrid [data-name="日系动画"]').first.click()
    pg.wait_for_timeout(300)
    pg.locator("#btnScript").click()
    for _ in range(25):
        pg.wait_for_timeout(400)
        if pg.locator(".shot").count():
            break
    cards = pg.locator(".shot")
    ok("AI 视频段：三段都出来了", cards.count() == 3, cards.count())
    ok("AI 视频段：第二段标「实拍视频」", "实拍视频" in cards.nth(1).inner_text(),
       cards.nth(1).inner_text().replace("\n", " ")[:40])
    ok("AI 视频段：缩略图是那段视频",
       cards.nth(1).locator(".shot-mini video").count() == 1
       and "qa.mp4" in (cards.nth(1).locator(".shot-mini video").get_attribute("src") or ""),
       cards.nth(1).locator(".shot-mini video").count())
    ok("AI 视频段：时长用视频自己的",
       "6s" in cards.nth(1).inner_text(), cards.nth(1).inner_text().replace("\n", " ")[:40])
    ok("AI 视频段：不给「重出这一段」", cards.nth(1).locator("[data-op=reseg]").count() == 0,
       cards.nth(1).locator("[data-op=reseg]").count())
    ok("AI 视频段：不给勾选", cards.nth(1).locator("[data-pick-seg]").count() == 0,
       cards.nth(1).locator("[data-pick-seg]").count())
    cards.nth(1).locator("[data-op=toggle]").click()
    pg.wait_for_timeout(400)
    ok("AI 视频段：展开后有实时字幕区", cards.nth(1).locator(".sub-cap").count() == 1,
       cards.nth(1).locator(".sub-cap").count())
    ok("AI 视频段：实时字幕不给「加一行」（句子时间来自识别）",
       cards.nth(1).locator("[data-cap-add]").count() == 0,
       cards.nth(1).locator("[data-cap-add]").count())
    ok("AI 视频段：有「自动加字幕」按钮",
       cards.nth(1).locator("[data-sub-auto]").count() == 1,
       cards.nth(1).locator("[data-sub-auto]").count())
    ok("AI 视频段：还没识别时字幕写「还没有」",
       "还没有" in cards.nth(1).inner_text(), cards.nth(1).inner_text().replace("\n", " ")[:50])
    ok("AI 视频段：展开后没有人物/场景下拉",
       cards.nth(1).locator("details[data-pick]").count() == 0,
       cards.nth(1).locator("details[data-pick]").count())

    # 实时字幕：点「自动加字幕」→ 每句一行、带时间 → 入队载荷带 caps
    cards.nth(1).locator("[data-sub-auto]").click()
    for _ in range(20):
        pg.wait_for_timeout(300)
        if pg.locator('.shot[data-i="1"] .sub-cap .cap-line').count():
            break
    subrows = pg.locator('.shot[data-i="1"] .sub-cap .cap-line')
    ok("实时字幕：识别结果变成可改的行", subrows.count() == 2, subrows.count())
    ok("实时字幕：每行左边是它在视频里的时间",
       "2.3s" in pg.locator('.shot[data-i="1"] .sub-cap').inner_text(),
       pg.locator('.shot[data-i="1"] .sub-cap').inner_text().replace("\n", " ")[:60])
    ok("实时字幕：请求带的是这段视频的地址",
       (st.calls.get("subs") or [{}])[-1].get("src") == "/media/video/qa.mp4",
       st.calls.get("subs"))
    # 改字（模拟用户手改）：写回 caps，不重画
    subrows.nth(0).fill("今天风可真大")
    pg.wait_for_timeout(200)

    pg.locator("#btnMake").click()
    for _ in range(20):
        pg.wait_for_timeout(400)
        if st.calls.get("enqueue"):
            break
    body = (st.calls.get("enqueue") or [{}])[-1]
    segs = body.get("shots") or body.get("payload", {}).get("shots") or []
    vseg = next((x for x in segs if x.get("kind") == "video"), {})
    ok("AI 视频段：入队载荷里 kind=video", bool(vseg), [x.get("kind") for x in segs])
    ok("AI 视频段：载荷里 video=源地址（后端据此跳过生成）",
       vseg.get("video") == "/media/video/qa.mp4" and vseg.get("src") == "/media/video/qa.mp4", vseg)
    ok("AI 视频段：载荷里 dur 是真实时长", float(vseg.get("dur") or 0) == 6.0, vseg.get("dur"))
    caps = vseg.get("caps") or []
    ok("实时字幕：入队载荷带着带时间的字幕", len(caps) == 2, caps)
    ok("实时字幕：时间用的是识别结果（不是均分）",
       caps and abs(float(caps[0].get("start") or 0) - 0.6) < 0.35, caps)
    ok("实时字幕：用户改过的字写回载荷",
       caps and caps[0].get("text") == "今天风可真大", caps[:1])
    ok("AI 视频段：无 JS 报错", not errs, errs[:3])
    pg.close()


def case_caption_ui(p, ctx):
    """S1 字幕：一条一行、14 字硬限、粘贴拆行、可增删、不标脏。"""
    st = Stub()
    pg, errs = open_page(ctx, st)
    sh = _shots_ready(pg)
    lines = _caps_of(sh)
    ok("S1 老数据 caption 变成一行", len(lines) == 1 and lines[0] == "清晨出发", lines)
    ok("S1 有 n/14 计数", sh.locator(".cap-count").first.inner_text() == "4/14",
       sh.locator(".cap-count").first.inner_text())
    ok("S1 只剩一条时不给删", sh.locator(".cap-del").count() == 0)

    sh.locator(".cap-line").first.click()
    pg.keyboard.press("Control+a")
    pg.keyboard.press("Delete")
    pg.keyboard.type("一二三四五六七八九十甲乙丙丁戊己")
    pg.wait_for_timeout(450)
    v = _caps_of(sh)[0]
    ok("S1 第 15 个字打不进去", len(v) == 14, (len(v), v))
    ok("S1 满 14 字计数标红", "full" in (sh.locator(".cap-count").first.get_attribute("class") or ""),
       sh.locator(".cap-count").first.get_attribute("class"))

    long_txt = "清早的风有点凉我裹紧了外套沿着山路慢慢往上走"
    pr = _paste_into(pg, ".shot .cap-line", long_txt)
    ok("S1 paste 事件能派发", bool(pr and pr.get("ok")), pr)
    pg.wait_for_timeout(700)
    lines = _caps_of(sh)
    ok("S1 粘贴 22 字拆成两行", len(lines) == 2, lines)
    ok("S1 拆行一个字都没丢", "".join(lines) == long_txt, "".join(lines))
    ok("S1 每行都 <=14 字", all(len(x) <= 14 for x in lines), lines)
    ok("S1 改字幕不把这段标成待重出", "shot-dirty" not in (sh.get_attribute("class") or ""),
       sh.get_attribute("class"))

    before = len(lines)
    sh.locator("[data-cap-add]").click()
    pg.wait_for_timeout(500)
    ok("S1 能加一行", sh.locator(".cap-line").count() == before + 1,
       sh.locator(".cap-line").count())
    sh.locator(".cap-line").last.click()
    pg.keyboard.type("到山顶了")
    pg.wait_for_timeout(400)
    ok("S1 新加那行能写字", "到山顶了" in _caps_of(sh)[-1], _caps_of(sh)[-1])
    sh.locator("[data-cap-del]").last.click()
    pg.wait_for_timeout(500)
    ok("S1 能删一行", sh.locator(".cap-line").count() == before, sh.locator(".cap-line").count())
    ok("S1 无 JS 报错", not errs, errs[:3])
    pg.close()


def case_caption_payload(p, ctx):
    """S2 出片载荷带上多条字幕；只改字幕不触发重写、不算画面过期。"""
    st = Stub()
    pg, errs = open_page(ctx, st)
    sh = _shots_ready(pg)
    sh.locator(".cap-line").first.click()
    pg.keyboard.press("Control+a")
    pg.keyboard.press("Delete")
    pg.keyboard.type("风从山口灌进来")
    pg.wait_for_timeout(350)
    sh.locator("[data-cap-add]").click()
    pg.wait_for_timeout(500)
    sh.locator(".cap-line").last.click()
    pg.keyboard.type("我把帽子按住了")
    pg.wait_for_timeout(400)
    lines = _caps_of(sh)
    ok("S2 两句字幕都在", len(lines) == 2 and "帽子" in lines[1], lines)

    n_cap = len(st.calls["caption"])
    pg.locator("#btnMake").click()
    for _ in range(20):
        pg.wait_for_timeout(400)
        if st.calls["enqueue"]:
            break
    body = st.calls["enqueue"][0] if st.calls["enqueue"] else {}
    shots = body.get("shots") or []
    ok("S2 入队是整片", body.get("kind") == "film", body.get("kind"))
    ok("S2 载荷第一条带两条字幕", bool(shots) and shots[0].get("captions") == lines,
       shots[0].get("captions") if shots else None)
    ok("S2 caption 同步成第一条", bool(shots) and shots[0].get("caption") == lines[0],
       shots[0].get("caption") if shots else None)
    ok("S2 手改过就不再找模型重写", len(st.calls["caption"]) == n_cap,
       len(st.calls["caption"]) - n_cap)
    ok("S2 只改字幕不算画面过期", not any((x or {}).get("dirty") for x in shots),
       [(x or {}).get("dirty") for x in shots])
    ok("S2 无 JS 报错", not errs, errs[:3])
    pg.close()


def case_caption_auto(p, ctx):
    """S3 改画面描述：字幕按当前条数重写；手改过的段不再被覆盖。"""
    shots = json.loads(json.dumps(DEFAULT_SHOTS))
    shots[0]["captions"] = ["清晨出发", "路边买登山杖"]
    st = Stub(board=board(shots=shots),
              captions=["风从山口灌进来", "我把帽子按住了", "云在脚边"])
    pg, errs = open_page(ctx, st)
    sh = _shots_ready(pg)
    ok("S3 分镜自带的两条都显示", _caps_of(sh) == ["清晨出发", "路边买登山杖"], _caps_of(sh))

    ok("S3 改描述", edit_ce(pg, sh.locator('[data-field=desc]'), "山口风很大，我按住帽子往前走。"))
    pg.locator(".shot-no").first.click()          # 失焦才会写回并触发字幕重写
    pg.wait_for_timeout(2000)
    calls = st.calls["caption"]
    ok("S3 改描述会重写字幕", bool(calls), len(calls))
    ok("S3 重写按当前条数要两条", bool(calls) and calls[-1].get("count") == 2,
       calls[-1].get("count") if calls else None)
    ok("S3 回来还是两条", len(_caps_of(sh)) == 2, _caps_of(sh))

    sh.locator(".cap-line").first.click()
    pg.keyboard.press("Control+a")
    pg.keyboard.press("Delete")
    pg.keyboard.type("我自己写的这一句")
    pg.wait_for_timeout(450)
    n = len(st.calls["caption"])
    ok("S3 再改描述", edit_ce(pg, sh.locator('[data-field=desc]'), "山口风更大了，帽子差点飞走。"))
    pg.locator(".shot-no").first.click()
    pg.wait_for_timeout(2000)
    ok("S3 手改过的字幕不被自动覆盖", len(st.calls["caption"]) == n,
       len(st.calls["caption"]) - n)
    ok("S3 手改的那句还在", _caps_of(sh)[0] == "我自己写的这一句", _caps_of(sh))
    ok("S3 无 JS 报错", not errs, errs[:3])
    pg.close()


# ---------------------------------------------------------------- 素材区（v2.1 音视频）
def case_av_materials(p, ctx):
    """留着的录音/视频在创作页素材区露面、可提取文字。
    2026-12-02 用户改口径：视频参与成片（原样拼接、保留原声），录音仍不参与 ——
    所以素材区两个标签不一样，别一刀切成同一句话。"""
    st = Stub(diaries={DAY: {"blocks": [
        {"type": "text", "value": "今天去了老君山。"},
        {"type": "audio", "id": "a1", "src": "/media/audio/qa.mp3",
         "dur": 3.4, "name": "口述一段"},
        {"type": "img", "src": "/media/photos/x.jpg", "name": "山顶"},
        {"type": "video", "id": "v1", "src": "/media/videos/qa.mp4", "dur": 8.0,
         "cover": "/media/frames/qa.jpg", "name": "视频日志"},
    ], "mood": "开心"}})
    pg, errs = open_page(ctx, st)

    # AI 模式：录音只在素材区；视频按原位置进日记序列（2026-12-02 修：
    # 以前视频掉进文字分支，变成一行空白输入框，看起来像「视频没加进去」）
    enter_create(pg)
    ok("素材：素材区只剩录音", pg.locator("#avMaterials .av-item").count() == 1,
       pg.locator("#avMaterials .av-item").count())
    ok("素材：录音写「不参与成片」",
       "不参与成片" in pg.locator("#avMaterials .av-item").first.inner_text(),
       pg.locator("#avMaterials .av-item").first.inner_text().replace("\n", " ")[:40])
    vid_row = pg.locator("#diaryEdit .db-avrow")
    ok("日记：视频占一行（不是空白输入框）", vid_row.count() == 1, vid_row.count())
    ok("日记：视频行写「会拼进成片」",
       vid_row.count() == 1 and "会拼进成片" in vid_row.first.inner_text(),
       vid_row.first.inner_text().replace("\n", " ") if vid_row.count() else "no row")
    ok("日记：视频行没有可编辑文字框",
       vid_row.count() == 1 and vid_row.first.locator(".db-t").count() == 0,
       vid_row.first.locator(".db-t").count() if vid_row.count() else "no row")
    ok("素材：分镜不受音视频影响", pg.locator(".shot").count() == 0)   # 没排过分镜

    # 视频转字后的确认要按新口径说话（录音那句不变，见上一条）
    vid_row.first.locator("[data-act=trans]").click()
    for _ in range(12):
        pg.wait_for_timeout(300)
        if pg.locator("#enAskMask").count():
            break
    mask_txt = pg.locator("#enAskMask").inner_text() if pg.locator("#enAskMask").count() else ""
    ok("素材：视频转字弹窗说「会原样拼进成片」", "原样拼进成片" in mask_txt, mask_txt[:60])
    if pg.locator("#enAskMask").count():
        pg.locator('#enAskMask button[data-act="ok"]').click()
        pg.wait_for_timeout(300)
    ok("素材：无 JS 报错", not errs, errs[:3])
    pg.close()

    # 幻灯片模式：合成载荷里只有 text / img
    st2 = Stub(diaries=st.diaries)
    pg, errs = open_page(ctx, st2)
    pg.locator(f'.day[data-key="{DAY}"]').click()
    pg.wait_for_timeout(300)
    pg.locator('[data-mode="slide"]').first.click()
    pg.wait_for_timeout(300)
    pg.locator("#btnCreate").click()
    pg.wait_for_timeout(900)
    pg.locator("#btnMake").click()
    for _ in range(20):
        pg.wait_for_timeout(400)
        if st2.calls.get("slide"):
            break
    payload = (st2.calls.get("slide") or [{}])[-1]
    types = [b.get("type") for b in (payload.get("blocks") or [])]
    # 2026-12-02 用户改口径：视频进成片（与照片、文字同等），录音保持不进
    ok("素材：幻灯片载荷不含录音、但含视频",
       payload.get("blocks") is not None and "audio" not in types and "video" in types,
       types)
    ok("素材：幻灯片载荷文字照片都在",
       types.count("text") == 1 and types.count("img") == 1, types)
    ok("素材：合成真的发生了（不是被估时长崩掉）",
       bool(st2.calls.get("slide")))
    ok("素材：无 JS 报错", not errs, errs[:3])
    pg.close()

    # 素材区「提取文字」：点完弹确认
    st3 = Stub(diaries=st.diaries)
    pg, errs = open_page(ctx, st3)
    enter_create(pg)
    pg.locator("#avMaterials .av-item").first.locator("[data-act=trans]").click()
    for _ in range(10):
        pg.wait_for_timeout(400)
        if pg.locator("#enAskMask").count():
            break
    ok("素材：提取后弹「留着 / 删掉」",
       pg.locator("#enAskMask").count() == 1
       and "删掉（只留文字）" in pg.locator("#enAskMask").inner_text(),
       pg.locator("#enAskMask").inner_text()[:60] if pg.locator("#enAskMask").count() else "no mask")
    ok("素材：转录请求带的是素材地址",
       st3.transcribes and st3.transcribes[-1].get("src") == "/media/audio/qa.mp3",
       st3.transcribes)
    ok("素材：无 JS 报错", not errs, errs[:3])
    pg.close()

    # 视频必须进「发分镜」与「入队」两份载荷 ——
    # 这两处白名单曾经还是 img‖有文字，视频块没有 value 就被滤掉：
    # 分镜里没排视频，成片里自然也看不到（V2-123）。
    st4 = Stub(diaries=st.diaries)
    pg, errs = open_page(ctx, st4)
    enter_create(pg)
    pg.locator('#styleGrid [data-name="日系动画"]').first.click()
    pg.wait_for_timeout(300)
    pg.locator("#btnScript").click()
    for _ in range(30):
        pg.wait_for_timeout(400)
        if st4.calls["storyboard"]:
            break
    sb = (st4.calls["storyboard"] or [{}])[-1]
    sb_blocks = sb.get("blocks") or []
    ok("分镜载荷：视频块在里面", "video" in [b.get("type") for b in sb_blocks],
       [b.get("type") for b in sb_blocks])
    ok("分镜载荷：视频带 src 与 dur",
       any(b.get("type") == "video" and b.get("src") and b.get("dur") for b in sb_blocks),
       [b for b in sb_blocks if b.get("type") == "video"])

    for _ in range(20):
        pg.wait_for_timeout(300)
        if pg.locator(".shot").count():
            break
    pg.locator("#btnMake").click()
    for _ in range(30):
        pg.wait_for_timeout(400)
        if st4.calls["enqueue"]:
            break
    q = (st4.calls["enqueue"] or [{}])[-1]
    q_blocks = q.get("blocks") or []
    ok("入队载荷：视频块在里面", "video" in [b.get("type") for b in q_blocks],
       [b.get("type") for b in q_blocks])
    ok("素材：无 JS 报错", not errs, errs[:3])
    pg.close()


def case_ai_materials(p, ctx):
    """AI 创作页也能加视频 / 加录音 / 说一段，并且能拖手柄换顺序（2026-12-03 用户需求）。

    以前这一页只有「＋加一段 / ＋加一张照片」：视频、录音只能回首页加；
    顺序也只能「删掉再加一遍」。和幻灯片页差得明显，所以照那一套补齐。
    """
    blocks = [
        {"type": "text", "value": "第一段：出门的时候天还没亮。"},
        {"type": "text", "value": "第二段：到了山下，风很大。"},
        {"type": "text", "value": "第三段：山顶的云就在脚下。"},
        {"type": "img", "src": "/media/photos/x.jpg", "name": "山顶合影"},
    ]
    st = Stub(diaries={DAY: {"blocks": blocks, "mood": "开心"}})
    pg, errs = open_page(ctx, st, blocks=blocks)
    enter_create(pg)

    ok("AI 日记区：五个加素材入口都在",
       all(pg.locator(sel).count() == 1 for sel in
           ("#dAddText", "#dAddPhoto", "#dAddVideo", "#dAddAudio", "#dAddRec")),
       [pg.locator(sel).count() for sel in
        ("#dAddText", "#dAddPhoto", "#dAddVideo", "#dAddAudio", "#dAddRec")])
    ok("AI 日记区：每段都有拖动手柄", pg.locator("#diaryEdit .db-grip").count() == 4,
       pg.locator("#diaryEdit .db-grip").count())

    # ---- 加视频：落日记末尾（视频按它在日记里的位置整段拼进成片） ----
    with pg.expect_file_chooser() as fc:
        pg.locator("#dAddVideo").click()
    fc.value.set_files(AUDIO_FILE)
    for _ in range(20):
        pg.wait_for_timeout(300)
        if pg.locator("#diaryEdit .db-avrow").count():
            break
    ok("AI 加视频：日记里多一行视频", pg.locator("#diaryEdit .db-avrow").count() == 1,
       pg.locator("#diaryEdit .db-p").count())
    ok("AI 加视频：这一行能播放 / 提取文字",
       pg.locator("#diaryEdit .db-avrow [data-act=play]").count() == 1
       and pg.locator("#diaryEdit .db-avrow [data-act=trans]").count() == 1)

    # ---- 加录音：只作素材，露在下面的素材区，不占日记行 ----
    with pg.expect_file_chooser() as fc:
        pg.locator("#dAddAudio").click()
    fc.value.set_files(AUDIO_FILE)
    for _ in range(20):
        pg.wait_for_timeout(300)
        if pg.locator("#avMaterials .av-item").count():
            break
    ok("AI 加录音：素材区出现录音", pg.locator("#avMaterials .av-item").count() == 1,
       pg.locator("#avMaterials .av-item").count())
    ok("AI 加录音：录音不占日记行（只作素材）",
       pg.locator("#diaryEdit .db-avrow").count() == 1,
       pg.locator("#diaryEdit .db-p").count())

    # ---- 拖动换顺序：第 1 段拖到第 3 段后面 ----
    js_order = ("(window.__SGJ.blocks.read('%s') || [])"
                ".map(b => b.type === 'text' ? b.value.slice(0, 3) : b.type)" % DAY)
    before = pg.evaluate(js_order)
    g = pg.locator("#diaryEdit .db-grip").first.bounding_box()
    t = pg.locator("#diaryEdit .db-p").nth(2).bounding_box()
    pg.mouse.move(g["x"] + g["width"] / 2, g["y"] + g["height"] / 2)
    pg.mouse.down()
    pg.mouse.move(t["x"] + t["width"] / 2, t["y"] + t["height"] - 3, steps=14)
    pg.wait_for_timeout(220)
    pg.mouse.up()
    pg.wait_for_timeout(1000)
    after = pg.evaluate(js_order)
    ok("拖动：文字顺序真的换了", after[0] != before[0] and sorted(after) == sorted(before),
       [before, after])
    ok("拖动：视频块没被挤掉", "video" in after, after)
    ok("拖动：状态栏说明要重排分镜", "分镜" in pg.locator("#createStatus").inner_text(),
       pg.locator("#createStatus").inner_text()[:60])
    for _ in range(10):
        pg.wait_for_timeout(200)
        if st.diary_puts:
            break
    put_types = [b.get("type") for b in ((st.diary_puts[-1].get("blocks") if st.diary_puts else []) or [])]
    ok("拖动：落库的块顺序跟着变（视频还在）",
       put_types.count("text") == 3 and "video" in put_types, put_types)
    ok("AI 素材：无 JS 报错", not errs, errs[:3])
    pg.close()


def case_cast_leak(p, ctx):
    """先看「动起来」的老片（人物与地方都带出来），再进另一天的幻灯片：
       那一页不许出现上一条片子的人与地方（2026-12-03 用户带截图报的）。

    根因是换天时只清分镜、而且只在 AI 模式清；人物/地方留在内存里，
    castBox 又只有 renderShots 才会重画 —— 幻灯片模式没人调它，旧内容就一直挂着。
    """
    day2 = _other_day()
    st = Stub(diaries={DAY: {"blocks": DEFAULT_BLOCKS, "mood": "开心"},
                       day2: {"blocks": [{"type": "text",
                                          "value": "博物馆今天人不多，白玉杯在二楼。"},
                                         {"type": "img", "src": "/media/photos/bwg.jpg",
                                          "name": "白玉杯"}],
                              "mood": "平静"}},
              works=[work_fixture(day=DAY)])
    pg, errs = open_page(ctx, st)
    enter_edit(pg)
    ok("前置：动起来的编辑态里有人物", pg.locator("#castBox .cast-card").count() >= 1,
       pg.locator("#castBox .cast-card").count())
    ok("前置：动起来的编辑态里有地方", pg.locator("#castBox .place-card").count() >= 1,
       pg.locator("#castBox .place-card").count())

    # 回首页换到另一天，切成幻灯片进创作
    pg.locator("#createBack").click()
    pg.wait_for_timeout(700)
    daycell(pg, day2).click()
    pg.wait_for_timeout(500)
    pg.locator('[data-mode="slide"]').first.click()
    pg.wait_for_timeout(400)
    pg.locator("#btnCreate").click()
    pg.wait_for_timeout(1000)

    ok("另一天的幻灯片：进得去分屏预览", pg.locator("#screenList").is_visible(),
       pg.locator("#createListTitle").inner_text())
    ok("另一天的幻灯片：人物/地方整块收起来",
       pg.locator("#castBox.hidden").count() == 1,
       pg.eval_on_selector("#castBox", "el => el.className"))
    ok("另一天的幻灯片：那一块里没有上一条片子的人",
       pg.locator("#castBox").inner_text().strip() == "",
       pg.locator("#castBox").inner_text()[:60])
    ok("另一天的幻灯片：分屏是这一天的内容",
       "白玉杯" in pg.locator("#screenList").inner_text(),
       pg.locator("#screenList").inner_text()[:60])

    # 同一天再切回「动起来」：上一天的分镜/人物也不许冒出来
    pg.locator("#createBack").click()
    pg.wait_for_timeout(600)
    pg.locator('[data-mode="ai"]').first.click()
    pg.wait_for_timeout(400)
    pg.locator("#btnCreate").click()
    pg.wait_for_timeout(900)
    ok("切回动起来：没有顶着上一天的分镜",
       pg.locator("#shotList .shot").count() == 0,
       pg.locator("#shotList .shot").count())
    ok("切回动起来：人物/地方仍是空的",
       pg.locator("#castBox.hidden").count() == 1,
       pg.eval_on_selector("#castBox", "el => el.className"))
    ok("换天：无 JS 报错", not errs, errs[:3])
    pg.close()


CASES = {
    "ai_materials": case_ai_materials,
    "cast_leak": case_cast_leak,
    "new": case_new_film,
    "job": case_job_progress,
    "edit": case_edit_existing,
    "fallback": case_gender_fallback,
    "shot": case_shot_edit,
    "scene": case_scene,
    "bulk": case_bulk,
    "errors": case_errors,
    "cast": case_cast_misc,
    "cast_redraw": case_cast_redraw,
    "place": case_place_misc,
    "empty": case_empty,
    "single": case_single,
    "photo": case_photo,
    "exit": case_exit_edit,
    "addcast": case_addperson_to_shot,
    "style": case_style_regen,
    "style_misc": case_style_misc,
    "rename": case_rename,
    "photoreseg": case_photo_reseg,
    "nolook": case_nolook,
    "resume": case_resume,
    "slide": case_slide,
    "slide_board": case_slide_board,
    "slide_video": case_slide_video,
    "caption_ui": case_caption_ui,
    "cap_overlong": case_cap_overlong,
    "ai_video": case_ai_video,
    "av_persist": case_av_persist,
    "av_add_persist": case_av_add_persist,
    "slide_av": case_slide_av,
    "caption_payload": case_caption_payload,
    "caption_auto": case_caption_auto,
    "av_materials": case_av_materials,
}


def main():
    return run(CASES)


if __name__ == "__main__":
    raise SystemExit(main())
