# -*- coding: utf-8 -*-
"""
百炼 HTTP 客户端（唯一一处拼 headers / 发请求 / 分类错误）
==========================================================
以前每个调用点各写一遍：

    headers={"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"},
    requests.post(url, json=body, timeout=120)  →  if r.status_code != 200: ...

三套（文本 / 生图 / 视频）各自判死，于是「429 该退避」「403 该换模型」「400 可能是审核」
这类判断散在十几处，改一次漏一次。

这里只提供**传输层**：拼地址、拼头、请求、429 退避、错误分类。
**业务判断（用哪个模型、prompt 怎么写、失败怎么降级）留在 domain 里。**
"""
import requests

from app.config import API_KEY, BASE


def url(path: str) -> str:
    """支持传完整地址，也支持传 /api/... 这种相对路径。"""
    return path if path.startswith("http") else BASE + path


def headers(key: str | None = None, async_mode: bool = False) -> dict:
    """标准鉴权头。async_mode=True 表示提交异步任务（万相 t2v/i2v）。"""
    h = {
        "Authorization": "Bearer %s" % (key or API_KEY),
        "Content-Type": "application/json",
    }
    if async_mode:
        h["X-DashScope-Async"] = "enable"
    return h


def anthropic_headers(key: str | None = None) -> dict:
    """Anthropic 兼容端点（本机 sk-ws-* 应用 Key 只认这个）。"""
    k = key or API_KEY
    return {
        "x-api-key": k,
        "authorization": "Bearer %s" % k,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }


def post(path: str, body: dict, *, timeout: int = 120, async_mode: bool = False,
         key: str | None = None, auth: str = "bearer", retries: int = 0,
         on_429_delay=None, extra: dict | None = None):
    """POST 一个 JSON。

    retries>0 时只对 429 退避重试（2/4/8/16 秒）—— 生图最容易撞限流，
    外层「段级重试」只等 3/10 秒，对它不够。`on_429_delay(n)` 可注入等待实现。
    extra 是少量调用点才需要的额外头（例如 ASR 同步调用要 `X-DashScope-SSE: disable`
    才回一次性结果），默认不加，老调用点行为不变。
    """
    hd = anthropic_headers(key) if auth == "anthropic" else headers(key, async_mode)
    if extra:
        hd = dict(hd, **extra)
    r = None
    for n in range(max(1, retries)):
        r = requests.post(url(path), headers=hd, json=body, timeout=timeout)
        if r.status_code != 429:
            return r
        if n + 1 >= max(1, retries):
            break
        if on_429_delay:
            on_429_delay(n)
    return r


def get(path: str, *, timeout: int = 30, key: str | None = None, stream: bool = False):
    """GET 一个 JSON（任务轮询用）。stream=True 时用于下载媒体，不带鉴权头。"""
    if stream:
        return requests.get(url(path), timeout=timeout, stream=True)
    return requests.get(url(path), headers=headers(key), timeout=timeout)


def err_kind(status: int, text: str) -> str:
    """把一次失败分成三类：还能重试 / 只能收敛 prompt 再试 / 别试了。

    retry   —— 429 / 5xx / 超时：等一会儿原样重试
    content —— 审核或参数问题：原样重发大概率再撞，只能收敛 prompt 试一次
    fatal   —— 没 Key、没权限、欠费：重试也没用
    """
    low = (text or "").lower()
    if status in (401, 403):
        return "fatal"
    if "arrearage" in low or "欠费" in low or "balance" in low or "quota" in low:
        return "fatal"
    if status == 429 or status >= 500:
        return "retry"
    if any(k in low for k in ("sensitive", "risk", "audit", "policy", "violat",
                              "审核", "违规", "敏感", "内容不合规", "invalidparameter")):
        return "content"
    if status == 400:
        return "content"
    return "retry"
