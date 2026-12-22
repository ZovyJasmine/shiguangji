# -*- coding: utf-8 -*-
"""
走查骨架（qa harness）
=====================
六份走查脚本以前各写一套：启动 Chromium、加口令 cookie、每组建 context、
`ok()` 计数、跑完打印「合计 N 项，失败 M 项」。骨架复制六份，加个参数要改六处
（V2-91 漏 cookie、V2-94 跨月假红，都是这类复制出来的坑）。

这里只放**跟被测功能无关**的东西：

  ok() / reset() / report()      断言记账与收尾（含失败明细、退出码）
  run(cases, argv)               跑用例：每组一个新 context（或共用一个）、
                                 崩了记一条「用例崩溃」继续跑
  daycell(pg, key)               日历上某一天的格子（找不到就翻上个月，V2-99）
  past_day(n)                    「今天 - n 天」的日期串

**各脚本自己的打桩（Stub）留在脚本里** —— 那是业务知识，不该进公共骨架。

用法：

    from tests.harness import BASE, ok, report, run, daycell, past_day

    CASES = {"home_base": case_home_base, ...}

    if __name__ == "__main__":
        raise SystemExit(run(CASES))
"""
import json
import sys
import traceback
from datetime import date, timedelta

from playwright.sync_api import sync_playwright

from app.config import CFG

BASE = "http://127.0.0.1:8000"
COOKIE = CFG["ACCESS_CODE"]
VIEWPORT = (1340, 1000)

RESULTS = []


# ---------------------------------------------------------------- 断言记账
def ok(name, cond, extra=""):
    """记一条断言。name 要能一眼看出「哪个功能 + 断言什么」。"""
    RESULTS.append((name, bool(cond), str(extra)))
    print(("PASS  " if cond else "FAIL  ") + name + ("  | " + str(extra) if extra else ""))


def reset():
    """清空记账（脚本里要跑第二轮时用）。"""
    RESULTS.clear()


def report(prefix="合计"):
    """打印收尾并返回退出码：0 = 全过，1 = 有失败。"""
    bad = [r for r in RESULTS if not r[1]]
    print("\n%s %d 项，失败 %d 项" % (prefix, len(RESULTS), len(bad)))
    for name, _passed, extra in bad:
        print("  × " + name + "  " + extra[:140])
    return 1 if bad else 0


# ---------------------------------------------------------------- 日期
def past_day(n):
    """今天 - n 天（ISO 串）。走查里所有「昨天/三天前」都从这儿来，别写死日期。"""
    return (date.today() - timedelta(days=int(n))).isoformat()


def daycell(pg, key, months_back=3):
    """日历上某一天的格子。

    种子日期按「今天 - N 天」算，月初会落到上个月 —— 那时日历上根本没有这一格，
    用例会干等 30 秒再假红。这里当月找不到就往前翻月，翻到为止（V2-99）。
    """
    cell = pg.locator('.day[data-key="%s"]' % key)
    for _ in range(months_back):
        if cell.count():
            return cell
        prev = pg.locator("#calPrev")
        if not prev.count():
            break
        prev.click()
        pg.wait_for_timeout(450)
    return cell


# ---------------------------------------------------------------- 浏览器
def _launch(p, mic=False):
    args = []
    if mic:
        # headless 下没有假麦克风，录音面板（MediaRecorder）走不通
        args = ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"]
    return p.chromium.launch(channel="msedge", headless=True, args=args)


# 会真调模型的接口。默认在浏览器层拦掉：用例自己注册的桩会后注册、优先生效；
# 没打桩就走这里，直接 503，绝不把请求放到后端去花钱。
# 要真调模型必须先得到用户明确同意，再临时删掉对应一条 —— 不要加「默认放行」开关。
_MODEL_PATHS = (
    "**/api/storyboard",
    "**/api/photo/plan",
    "**/api/video/t2v",
    "**/api/video/i2v",
    "**/api/video/task/**",
    "**/api/sheet",
    "**/api/character/look",
    "**/api/scene/anchor",
    "**/api/shot/caption",
    "**/api/transcribe",
    "**/api/subtitle/auto",
    "**/api/queue/enqueue",      # 入队后 worker 会去调模型
)


def _guard_models(ctx):
    """浏览器层兜底：测试里漏打的模型接口一律拒绝，页面自检也不许真探。"""
    def reply(body, status=200):
        return lambda route: route.fulfill(
            status=status, content_type="application/json",
            body=json.dumps(body, ensure_ascii=False))

    # 页面启动会自动 GET /api/check；它内部会真发一条对话 + 一个视频探测请求。
    # 这里返回「正常」的假结果，既不让状态灯变红，也不花钱。
    ctx.route("**/api/check", reply({"chat": "ok", "video": "auth-ok",
                                     "detail": "qa harness：未调用模型"}))
    for pat in _MODEL_PATHS:
        ctx.route(pat, reply({"ok": False,
                              "error": "QA 禁止调用模型：这条接口没有打桩"}, 503))


def _context(b, *, viewport=VIEWPORT, mic=False, ignore_https=False, cookies=None, base=BASE):
    ctx = b.new_context(viewport={"width": viewport[0], "height": viewport[1]},
                        ignore_https_errors=ignore_https)
    ctx.add_cookies(cookies if cookies is not None
                    else [{"name": "sgj_auth", "value": COOKIE, "url": base}])
    _guard_models(ctx)
    if mic:
        try:
            ctx.grant_permissions(["microphone"], origin=base)
        except Exception:
            pass
    return ctx


def run(cases, argv=None, *, viewport=VIEWPORT, mic=False, ignore_https=False,
        cookies=None, per_case=True, before_case=None, base=BASE):
    """跑指定的用例组，返回退出码。

    cases        {组名: fn(p, ctx)}
    argv         None = 用命令行参数；空列表 = 全跑
    per_case     True = 每组一个新 context（互不串味）；False = 共用一个
    before_case  每组开始前的回调（刷新日期之类），参数是组名
    """
    want = list(sys.argv[1:] if argv is None else argv) or list(cases)
    unknown = [w for w in want if w not in cases]
    if unknown:
        print("没有这几组：" + "、".join(unknown))
        print("可选：" + "、".join(cases))
        return 2

    with sync_playwright() as p:
        browser = _launch(p, mic=mic)
        shared = None
        try:
            if not per_case:
                shared = _context(browser, viewport=viewport, mic=mic,
                                  ignore_https=ignore_https, cookies=cookies, base=base)
            for name in want:
                print("\n===== " + name + " =====")
                if before_case:
                    before_case(name)
                ctx = shared or _context(browser, viewport=viewport, mic=mic,
                                         ignore_https=ignore_https, cookies=cookies, base=base)
                try:
                    cases[name](p, ctx)
                except Exception:
                    traceback.print_exc()
                    ok(name + "：用例崩溃", False, "")
                finally:
                    if not per_case:
                        # 共用一个 context 时只清页面，不销毁（下组还要用同一份登录态）
                        try:
                            for pg in list(ctx.pages):
                                pg.close()
                        except Exception:
                            pass
                    else:
                        ctx.close()
        finally:
            if shared:
                try:
                    shared.close()
                except Exception:
                    pass
            browser.close()
    return report()
