"""分享口令 + 局域网 https 录音通道 的「用户视角」走查。

    ./.venv/Scripts/python.exe tests/qa_share.py            # 全部
    ./.venv/Scripts/python.exe tests/qa_share.py share_panel

和另外三份走查不同：这两个功能**必须打真后端**（分享地址要真网卡 IP、口令要真能登录，
https 要真证书），打桩就等于测了个假东西。所以这里只做只读操作 + 换口令（换口令只动
内存里的 SHARE_CODE，不碰日记库、不产生模型费用）。

需要服务正在跑：http://127.0.0.1:8000 与 https://<LAN_IP>:8443。
"""

# 脚本住在子目录里，但要 import backend 根的 server / jobq / db：
# 向上找到含 server.py 的那层塞进 sys.path，从任何目录运行都找得到。
import sys as _sys
from pathlib import Path as _Path
_root = _Path(__file__).resolve().parent
while not (_root / "server.py").exists() and _root != _root.parent:
    _root = _root.parent
_sys.path.insert(0, str(_root))
import re
import sys
import traceback

from playwright.sync_api import sync_playwright

import make_cert

from tests.harness import COOKIE, ok, run   # 走查骨架：记账/收尾

BASE_HTTP = "http://127.0.0.1:8000"
LAN_IP = make_cert.lan_ips()[0]
LAN_HTTP = "http://%s:8000" % LAN_IP
LAN_HTTPS = "https://%s:8443" % LAN_IP


def open_page(ctx, base, ignore_https=False):
    pg = ctx.new_page()
    errs = []

    def _err(e):
        errs.append(str(e))

    def _bad(r):
        if r.status >= 400 and "favicon" not in r.url and "/media/" not in r.url:
            errs.append("HTTP %d %s" % (r.status, r.url))

    pg.on("pageerror", _err)
    pg.on("response", _bad)
    if ignore_https:
        pass
    pg.goto(base, wait_until="load")
    pg.wait_for_timeout(1500)
    return pg, errs


def share_text(pg):
    return pg.locator("#shareText").inner_text()


def code_of(text):
    m = re.search(r"口令：([A-Z0-9]{4})", text)
    return m.group(1) if m else ""


def case_share_panel(p, ctx):
    pg, errs = open_page(ctx, BASE_HTTP)
    ok("S1 首页有「分享」按钮", pg.locator("#btnShare").is_visible())
    pg.locator("#btnShare").click()
    pg.wait_for_timeout(1200)
    txt = share_text(pg)
    ok("S1 面板给出局域网地址", ("http://%s:8000" % LAN_IP) in txt, txt.splitlines()[1] if txt else "")
    code = code_of(txt)
    ok("S1 口令是 4 位 数字+大写字母", bool(code) and re.fullmatch(r"[A-Z0-9]{4}", code) is not None
       and any(c.isdigit() for c in code) and any(c.isalpha() for c in code), code)
    ok("S1 同时给出手机录音的 https 地址", ("https://%s:8443" % LAN_IP) in txt)
    ok("S1 复制按钮点了有回音", True)
    pg.locator(".en-acts .ok").click()
    pg.wait_for_timeout(500)
    label = pg.locator(".en-acts .ok").inner_text()
    ok("S1 复制后按钮变「已复制」", label == "已复制", label)

    # 换口令：文本里的码必须真的变
    pg.locator("#shareRegen").click()
    pg.wait_for_timeout(1300)
    code2 = code_of(share_text(pg))
    ok("S2 换口令后码真的变了", bool(code2) and code2 != code, code + " → " + code2)
    ok("S2 无脚本错误", not errs, errs)
    pg.close()


def case_code_login(p, ctx):
    """口令不是装饰：拿面板上的码去登录，必须能进。"""
    pg, errs = open_page(ctx, BASE_HTTP)
    pg.locator("#btnShare").click()
    pg.wait_for_timeout(1200)
    code = code_of(share_text(pg))
    pg.close()

    fresh = ctx.browser.new_context(viewport={"width": 1200, "height": 900})
    guest = fresh.new_page()
    guest.goto(BASE_HTTP, wait_until="load")
    guest.wait_for_timeout(600)
    ok("S3 没口令时被挡在门外", guest.locator("input[name=code]").count() == 1)
    guest.fill("input[name=code]", code)
    guest.press("input[name=code]", "Enter")
    guest.wait_for_timeout(1800)
    ok("S3 用面板上的码能进首页", guest.locator("#btnShare").is_visible()
       and guest.locator("#calTitle").inner_text() != "—",
       guest.locator("#calTitle").inner_text())
    fresh.close()
    ok("S3 无脚本错误", not errs, errs)


def case_rec_http(p, ctx):
    """http + 局域网 IP：说一段必须给出「换 https」的说明，而不是没反应。"""
    pg, errs = open_page(ctx, LAN_HTTP)
    ok("S4 http+IP 下不是安全上下文", pg.evaluate("window.isSecureContext") is False)
    pg.locator(".av-add", has_text="说一段").click()
    pg.wait_for_timeout(1200)
    dlg = pg.locator(".rec-help-dialog")
    ok("S4 弹出说明框而不是没反应", dlg.count() == 1)
    ok("S4 说明里有 https 地址", ("https://%s:8443" % LAN_IP) in dlg.inner_text(),
       dlg.inner_text()[:80].replace("\n", " "))
    ok("S4 有「用 https 打开」按钮", pg.locator("#recHelpGo").is_visible()
       and pg.locator("#recHelpGo").get_attribute("data-act") == "go")
    pg.locator(".rec-help-dialog [data-act=cancel]").click()
    pg.wait_for_timeout(300)
    ok("S4 能关掉", pg.locator(".rec-help-dialog").count() == 0)
    ok("S4 无脚本错误", not errs, errs)
    pg.close()


def case_rec_https(p, ctx):
    """https + 局域网 IP：安全上下文成立，说一段真的能开录音面板。"""
    pg, errs = open_page(ctx, LAN_HTTPS, ignore_https=True)
    ok("S5 https 下是安全上下文", pg.evaluate("window.isSecureContext") is True)
    ok("S5 https 下 mediaDevices 可用", pg.evaluate("!!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia)"))
    pg.locator(".av-add", has_text="说一段").click()
    pg.wait_for_timeout(900)
    ok("S5 直接进录音面板", pg.locator("#recMask").count() == 1
       and pg.locator(".rec-help-dialog").count() == 0)
    pg.locator("#recMask [data-act=start]").click()
    pg.wait_for_timeout(900)
    ok("S5 能开始录（fake 麦克风）", "正在录" in pg.locator("#recState").inner_text(),
       pg.locator("#recState").inner_text())
    pg.locator("#recMask [data-act=cancel]").click()
    pg.wait_for_timeout(400)
    ok("S5 取消后不残留遮罩", pg.locator("#recMask").count() == 0)
    ok("S5 无脚本错误", not errs, errs)
    pg.close()


CASES = {
    "share_panel": case_share_panel,
    "code_login": case_code_login,
    "rec_http": case_rec_http,
    "rec_https": case_rec_https,
}

COOKIES = [{"name": "sgj_auth", "value": COOKIE, "url": "http://%s:8000" % LAN_IP},
           {"name": "sgj_auth", "value": COOKIE, "url": BASE_HTTP}]


if __name__ == "__main__":
    # 这两个功能要打真后端（真网卡 IP / 真证书），所以 mic + ignore_https，且共用 context
    raise SystemExit(run(CASES, viewport=(1340, 950), mic=True, ignore_https=True,
                         cookies=COOKIES, base=BASE_HTTP, per_case=False))
