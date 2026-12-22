# -*- coding: utf-8 -*-
"""生图模型兜底链的走查（全打桩，¥0，不联网）。

为什么要有这个脚本：2026-12-01 用户在创作页点生成定妆图，收到
`HTTP 403 {"code":"AccessDenied.Unpurchased"}` —— 模型没开通属于**账号侧**的事，
但它会把整条出片链路一起拖死，且报错是一坨 JSON 没人看得懂。
所以 t2i_submit 现在会按能力顺序换模型，换不动才报一句人话。
这个脚本守住四件事：
  1. 403 / Model not exist → 换下一个模型，不直接判死；
  2. 兜底顺序按「有没有参考图」分别排（能吃图的 / 只出文的）；
  3. 全都不可用 → 报错里写清试过谁、该怎么办；
  4. 内容类 400 不换模型（换模型也救不了 prompt）；
  5. 定妆图与首帧图用不同主模型（画风正 vs 会重构），别被合并回一个。

跑法：cd backend && ./.venv/Scripts/python.exe tests/qa_t2i_fallback.py
"""

# 脚本住在子目录里，但要 import backend 根的 server / jobq / db：
# 向上找到含 server.py 的那层塞进 sys.path，从任何目录运行都找得到。
import sys as _sys
from pathlib import Path as _Path
_root = _Path(__file__).resolve().parent
while not (_root / "server.py").exists() and _root != _root.parent:
    _root = _root.parent
_sys.path.insert(0, str(_root))
import sys

import server as S
from app.domain import sheets   # 被测实现所在模块（S3 从 server 搬出）

FAILS = []


def ok(name, cond, detail=""):
    print(("  PASS " if cond else "  FAIL ") + name + ("" if cond else "  ← %s" % (detail,)))
    if not cond:
        FAILS.append(name)


class FakeResp:
    """够用的假响应：状态码 + 文本 + 200 时的取图结构。"""

    def __init__(self, status, text="", image="https://example.invalid/x.png"):
        self.status_code = status
        self.text = text
        self._image = image

    def json(self):
        return {"output": {"choices": [{"message": {"content": [{"image": self._image}]}}]}}


class FakeGet:
    def __init__(self, content):
        self.content = content


def run(case, script, refs=""):
    """script：按顺序给每一次 _t2i_post 的返回值（或异常字符串）。返回 (结果, 试过的模型)。"""
    tried = []
    queue = list(script)
    real_post, real_get, real_put = sheets._t2i_post, sheets.requests.get, sheets.media.put_bytes
    real_durl = sheets.image_to_data_url

    def fake_post(body):
        model = body["model"]
        tried.append((model, len(body["input"]["messages"][0]["content"]) - 1))
        item = queue.pop(0) if queue else FakeResp(500, "no more")
        if isinstance(item, str):
            raise S.jobq.SegError(item, "retry")
        return item

    sheets._t2i_post = fake_post
    sheets.requests.get = lambda url, timeout=180: FakeGet(b"\x89PNG" + b"0" * 3000)
    sheets.media.put_bytes = lambda data, ext, kind: {"url": "/media/%s/fake.png" % kind}
    sheets.image_to_data_url = lambda u: "data:image/png;base64,AAAA"
    try:
        return sheets.t2i_submit("test prompt", ref=refs, kind="sheet"), tried
    except S.jobq.SegError as e:
        return e, tried
    finally:
        sheets._t2i_post, sheets.requests.get, sheets.media.put_bytes = real_post, real_get, real_put
        sheets.image_to_data_url = real_durl


print("\n[1] 主模型 403 → 自动换下一个，出图成功")
S.CFG["T2I_MODEL_SHEET"] = "wan2.7-image"     # 模拟「配错/未开通」
S.CFG["T2I_MODEL"] = "qwen-image-2.0"
got, tried = run("403", [
    FakeResp(403, '{"code":"AccessDenied.Unpurchased","message":"Access to model denied."}'),
    FakeResp(200, "ok"),
])
ok("换模型后拿到了图", got == "/media/sheet/fake.png", got)
ok("先试的是配置里的定妆图主模型", tried[0][0] == "wan2.7-image", tried)
ok("第二个是通用兜底 qwen-image-2.0", len(tried) > 1 and tried[1][0] == "qwen-image-2.0", tried)

print("\n[2] 模型名不存在（Model not exist）→ 也算可换")
S.CFG["T2I_MODEL_SHEET"] = "not-a-real-model"
got, tried = run("404", [FakeResp(404, '{"code":"InvalidParameter","message":"Model not exist."}'),
                         FakeResp(200, "ok")])
ok("404 也触发兜底", got == "/media/sheet/fake.png", got)

print("\n[3] 定妆图 / 首帧图用不同主模型，兜底也要在")
S.CFG["T2I_MODEL"] = "qwen-image-2.0"
S.CFG["T2I_MODEL_SHEET"] = "wan2.6-t2i"
S.CFG["T2I_MODEL_FRAME"] = "wan2.6-image"
ok("定妆图主模型是 wan2.6-t2i", S._t2i_chain(False)[0] == "wan2.6-t2i", S._t2i_chain(False))
ok("首帧图主模型是 wan2.6-image", S._t2i_chain(True)[0] == "wan2.6-image", S._t2i_chain(True))
ok("两条链都留通用兜底 qwen", "qwen-image-2.0" in S._t2i_chain(False)
   and "qwen-image-2.0" in S._t2i_chain(True))
ok("主模型不重复出现在链里", len(S._t2i_chain(True)) == len(set(S._t2i_chain(True))),
   S._t2i_chain(True))

print("\n[4] 全部不可用 → 报人话，且写清试过谁")
S.CFG["T2I_MODEL_SHEET"] = "wan2.7-image"
S.CFG["T2I_MODEL"] = "wan2.7-image"          # 通用兜底也设成坏的，模拟整组都没权限
S.CFG["T2I_FALLBACK_TEXT"] = ["wan2.7-image-pro", "wan2.7-image-ultra"]
err, tried = run("403x3", [FakeResp(403, '{"code":"AccessDenied.Unpurchased"}')] * 3)
msg = getattr(err, "msg", str(err))
ok("报错里说「全部不可用」", "全部不可用" in msg, msg)
ok("报错里列出试过的模型", "wan2.7-image" in msg and "wan2.7-image-pro" in msg, msg)
ok("报错里给出下一步（开通/改 .env）", ("开通" in msg and ".env" in msg), msg)
ok("确实把三个都试过了", len(tried) == 3, tried)

print("\n[5] 内容类 400 不换模型（换模型救不了 prompt）")
S.CFG["T2I_MODEL_SHEET"] = "qwen-image-2.0"
S.CFG.pop("T2I_FALLBACK_TEXT", None)     # 恢复默认表
err, tried = run("400", [FakeResp(400, '{"code":"DataInspectionFailed","message":"sensitive"}')])
msg = getattr(err, "msg", str(err))
ok("只试了一次", len(tried) == 1, tried)
ok("报错带上模型名", "qwen-image-2.0" in msg, msg)

print("\n[6] 带参考图时 400 会退成只用第一张（既有行为不能被兜底改掉）")
S.CFG["T2I_MODEL_FRAME"] = "qwen-image-2.0"
got, tried = run("multi", [FakeResp(400, '{"code":"InvalidParameter","message":"too many images"}'),
                           FakeResp(200, "ok")], refs=["/media/sheets/a.png", "/media/sheets/b.png"])
ok("多图 400 后退成单图成功", got == "/media/sheet/fake.png", got)
ok("重试时只带 1 张图", tried[-1][1] == 1, tried)

print("\n" + ("全部通过（%d 项）" % (19 - len(FAILS)) if not FAILS else "失败 %d 项：%s" % (len(FAILS), FAILS)))
sys.exit(1 if FAILS else 0)
