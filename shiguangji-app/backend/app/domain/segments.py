# -*- coding: utf-8 -*-
"""
逐段生成：一格画面 → 一段 5 秒的片子
=====================================
一条链上四个环节，全都在这：

    画首帧（t2i，带定妆图当参考） → 提交图生视频（i2v） → 等它跑完并收进媒体库 → 返回本地地址

为什么不沿用「抽上一段末帧」那套：并发时上一段还没出片，帧根本抽不到；
而且那条链的误差会一段段累积。现在每段都从定妆图派生，彼此独立。

三个入口，按段的类型分派（`gen_segment` 是唯一出口，pipeline 只认它）：

    gen_comic   漫画段：画首帧 → 让它动起来
    gen_photo   照片段：看图写运镜 → 让照片动起来（不加任何新东西）
    gen_segment 按 kind 分派

**停止制作**靠 `wait_video(guard=ctx.check_cancel)`：没有 guard 时用户点了停止，
要等这一段跑完最多 10 分钟才生效；有 guard 每 5 秒看一眼，最多 5 秒就退出。

依赖方向：只往下（clients / infra / prompts / cast / sheets / photo），**不 import server**。
"""
import time
import uuid

import requests

import jobq
import media
import render as R
from app.clients import dashscope as ds
from app.config import API_KEY, BASE, CFG, MEDIA_DIR
from app.domain.cast import (_cast_of, _scene_of, _shot_prompt_core, _strip_anchor,
                             _with_anchor, _with_scene)
from app.domain.photo import photo_plan
from app.domain.prompts import (FIDELITY_PRESETS, STYLE_DEFAULT, _SUFFIXES,
                                _with_light, style_hint)
from app.domain.sheets import REF_GUARD, REF_GUARD_MULTI, t2i_submit
from app.infra.images import image_to_data_url

# 一段几秒。分镜预算（build_timeline）与出片共用同一个数 ——
# 两处写两个值就会出现「按 5 秒排的分镜，按 4 秒出片」。
SEG_SEC = 5.0


def _soften_prompt(p: str) -> str:
    """第 2 次重试用的收敛版 prompt。

    失败最常见的原因是撞内容审核，原样重发基本再撞一次。这里把夸张动作、
    冲突类描写摘掉，补上「静态构图、只有轻微运动」，成功率明显更高。
    """
    t = re.sub(r"\b(running|run|jumping|jump|fighting|fight|screaming|scream|crying|"
               r"cry|kissing|dancing|dance|explosion|blood)\b", "", p, flags=re.I)
    t = re.sub(r"(奔跑|追逐|打斗|打架|大哭|大笑|拥抱|亲吻|跳舞|冲刺|爆炸|血腥|挥动)", "", t)
    t = re.sub(r"\s{2,}", " ", t).strip()
    if len(t) > 280:
        t = t[:280].rsplit(" ", 1)[0]
    return (t + " Calm static composition, only very subtle natural motion, "
            "no new characters, no dramatic action, no on-screen text.").strip()


def i2v_submit(image: str, prompt: str, seconds: int = 5,
               fidelity: str = "continue", negative: str = "") -> str:
    """提交万相图生视频，返回 task_id。失败统一抛 jobq.SegError（带重试类别）。"""
    if not API_KEY:
        raise jobq.SegError("未配置 DASHSCOPE_API_KEY", "fatal")
    preset = FIDELITY_PRESETS.get(fidelity, FIDELITY_PRESETS["continue"])
    suffix = _SUFFIXES.get(preset.get("suffix") or "", "")
    text = prompt.strip() + suffix
    neg = "，".join(x for x in (preset["negative_prompt"], (negative or "").strip()) if x)
    try:
        img_url = image_to_data_url(image)
    except HTTPException as e:
        raise jobq.SegError(f"图片不可用：{e.detail}", "fatal")
    body = {
        "model": CFG["I2V_MODEL"],
        "input": {"prompt": text, "img_url": img_url},
        "parameters": {
            "resolution": "720P",
            "duration": max(2, min(15, int(seconds or 5))),
            "prompt_extend": preset["prompt_extend"],
            "shot_type": "single",
            "audio": False,
            "watermark": False,
        },
    }
    if neg:
        body["input"]["negative_prompt"] = neg[:500]
    try:
        r = ds.post("/api/v1/services/aigc/video-generation/video-synthesis",
                body, timeout=120, async_mode=True)
    except requests.RequestException as e:
        raise jobq.SegError(f"提交时网络断了：{str(e)[:120]}", "retry")
    if r.status_code != 200:
        raise jobq.SegError(f"提交失败 HTTP {r.status_code}：{r.text[:160]}",
                            ds.err_kind(r.status_code, r.text))
    return r.json()["output"]["task_id"]


def t2v_submit(prompt: str, seconds: int = 5) -> str:
    if not API_KEY:
        raise jobq.SegError("未配置 DASHSCOPE_API_KEY", "fatal")
    body = {
        "model": CFG["T2V_MODEL"],
        "input": {"prompt": prompt.strip()},
        # D-1：关扩写。万相会先让大模型把 prompt 重写一遍，
        # 人物锚和"同一个人"的约束会在那一步被冲掉，第一段就换脸。
        "parameters": {"size": "720*1280", "duration": max(4, min(10, int(seconds or 5))),
                       "prompt_extend": False},
    }
    try:
        r = ds.post("/api/v1/services/aigc/video-generation/video-synthesis",
                body, timeout=60, async_mode=True)
    except requests.RequestException as e:
        raise jobq.SegError(f"提交时网络断了：{str(e)[:120]}", "retry")
    if r.status_code != 200:
        raise jobq.SegError(f"提交失败 HTTP {r.status_code}：{r.text[:160]}",
                            ds.err_kind(r.status_code, r.text))
    return r.json()["output"]["task_id"]


def wait_video(task_id: str, on_tick=None, timeout: int = 600, guard=None) -> str:
    """等一个万相任务跑完，把片子收进媒体库，返回本地地址。

    guard 是「用户是不是已经点了停止」的检查函数（抛 JobCanceled）：
    没有它，「停止制作」要等这一段跑完最多 10 分钟才生效；
    有了它，每 5 秒轮询前先看一眼，停了就不再往下要片子。
    """
    t0 = time.time()
    fails = 0
    while time.time() - t0 < timeout:
        if guard:
            guard()
        time.sleep(5)
        if guard:
            guard()
        try:
            r = requests.get(f"{BASE}/api/v1/tasks/{task_id}",
                             headers=ds.headers(API_KEY), timeout=30)
        except requests.RequestException:
            fails += 1
            if fails >= 3:
                raise jobq.SegError("轮询连不上（网络抖动）", "retry")
            continue
        if r.status_code != 200:
            fails += 1
            if fails >= 3:
                raise jobq.SegError(f"查询失败 HTTP {r.status_code}", "retry")
            continue
        fails = 0
        out = r.json().get("output", {}) or {}
        st = out.get("task_status")
        if st == "SUCCEEDED":
            remote = out.get("video_url") or ""
            if not remote:
                raise jobq.SegError("任务成功但没给地址", "retry")
            try:
                with requests.get(remote, stream=True, timeout=180) as f:
                    f.raise_for_status()
                    got = media.put_stream(f.iter_content(65536), ".mp4", "clip")
            except Exception as e:
                raise jobq.SegError(f"下载片子失败：{str(e)[:120]}", "retry")
            return got["url"]
        if st == "FAILED":
            msg = str(out.get("message") or out.get("code") or "生成失败")
            raise jobq.SegError(msg[:200], ds.err_kind(0, msg))
        if on_tick:
            on_tick(int(time.time() - t0))
    raise jobq.SegError("等太久了（超过 10 分钟）", "retry")


def grab_frame(src, at: str = "last") -> dict:
    """从一段片子里抽一帧，返回 {url, at, duration}。

    src 是**已经校验过的本地路径**（调用方用 local_media 转，路由还要报 4xx）。
    抽帧是纯本地的，不花钱，所以「重出这一段」不需要重新生成任何东西。

    这里曾经有两份一样的实现（这个函数 + /api/video/frame 路由里手写的一遍），
    改一处忘一处就是「接口抽的帧和成片用的帧不是同一张」——V2-97 同一个毛病。
    """
    dur = R.probe_duration(src)
    if dur <= 0:
        raise jobq.SegError("读不出这段片子的时长", "retry")
    t = 0.0 if at == "first" else max(0.0, dur - 0.12)
    out = MEDIA_DIR / "frames" / f"f_{uuid.uuid4().hex[:10]}.jpg"
    out.parent.mkdir(parents=True, exist_ok=True)
    R._run([R.ffmpeg_exe(), "-y", "-ss", f"{t:.3f}", "-i", str(src),
            "-frames:v", "1", "-q:v", "2", str(out)])
    if not out.is_file():
        raise jobq.SegError("没有产出图片", "retry")
    return {"url": f"/media/frames/{out.name}", "at": round(t, 2),
            "duration": round(dur, 2)}



def gen_frame(payload: dict, shots: list, i: int, sheets: dict | None = None) -> str:
    """给第 i 段画"第一秒"：人物来自定妆图，动作/机位/场景来自这一镜。"""
    if isinstance(sheets, str):       # 兼容老调用：全片一张定妆图的时代
        sheets = {"": sheets}
    s = shots[i]
    style = payload.get("style") or STYLE_DEFAULT
    hint = style_hint(style)
    base = (s.get("prompt") or "").strip()
    if not base:
        base = f"{hint}. {s.get('desc') or s.get('caption') or ''}."
    cast = _cast_of(payload, s)
    base = _with_anchor(base, cast)
    base = _with_scene(base, _scene_of(payload, s))

    refs: list[str] = []
    for c in cast:
        u = str((sheets or {}).get(str(c.get("id") or "")) or c.get("sheet") or "").strip()
        if u and u not in refs:
            refs.append(u)
    prompt = (REF_GUARD_MULTI if len(refs) > 1 else REF_GUARD) if refs else ""
    prompt += base
    prompt += " Vertical 9:16 framing, one single moment, no text, no panels, no border."
    # 光在出图时才挂上去，不写进分镜 —— 否则用户换光线时旧光会跟着旧 prompt 一起留着
    prompt = _with_light(prompt, style, payload.get("light"))
    return t2i_submit(prompt, ref=refs)


def gen_comic(payload: dict, shots: list, i: int, ctx, n: int,
               sheets: dict | None = None) -> str:
    """第 i 段：先用定妆图画出这一格的「第一秒」，再让这张图动起来。

    不再沿用「抽上一段末帧」那套 —— 并发时上一段还没出片，帧根本抽不到；
    而且那条链的误差会一段段累积。现在每段都从定妆图派生，彼此独立。
    """
    s = shots[i]
    style = payload.get("style") or STYLE_DEFAULT
    hint = style_hint(style)
    base = (s.get("prompt") or "").strip()
    # 用户动过这一格（换场景 / 换人 / 改描述）：按**当前**的中文描述重写英文画面句。
    # 不重写就会出现「改了没变」—— 旧句子里写着上一个地方（比如 cable car），
    # 句尾再挂一句新的 Setting，模型听的是前面那句，画出来还是老地方。
    if s.get("dirty") and not s.get("_rebuilt"):
        fresh = _shot_prompt_core(payload, s)
        if fresh:
            base = fresh
        # 不管重写成功没成功，旧首帧都不能再用：它是按老描述画的，
        # 留着就会「用户换了地方，动起来的还是原来那张」。
        # `_rebuilt` 防止重试时反复重画首帧（一次重试又花一次 t2i 的钱）。
        s["frame"] = ""
        s["_rebuilt"] = True
        ctx.patch_shot(i, frame="", **(  {"prompt": fresh} if fresh else {}))
    if not base:
        base = f"{hint}. {s.get('desc') or s.get('caption') or ''}."
    # 剥掉旧锚与旧场景锚，再按**当前**的人物表 / 场景表重算 —— 幂等，重试也安全
    base = _strip_anchor(base)
    base = _with_anchor(base, _cast_of(payload, s))
    base = _with_scene(base, _scene_of(payload, s))
    prompt = base + " Vertical 9:16 framing, single continuous shot, no on-screen text."
    prompt = _with_light(prompt, style, payload.get("light"))
    if n >= 2:
        prompt = _soften_prompt(prompt)

    # 每段自己的首帧：已经画过就复用（重试时不必重画、不必再花一次钱）
    first = (s.get("frame") or "").strip()
    if not first:
        ctx.patch_shot(i, state="run", stateText="正在画这一格的第一秒…")
        first = gen_frame(payload, shots, i, sheets)
        ctx.patch_shot(i, frame=first, stateText="画好了 · 正在让它动起来…")

    def tick(sec):
        # 并发时不能更新全局 stage —— 会互相覆盖总进度
        ctx.patch_shot(i, stateText=f"正在让这一格动起来 · 已等 {sec} 秒")

    tid = i2v_submit(first, prompt, s.get("dur") or SEG_SEC, "continue")
    return wait_video(tid, tick, guard=ctx.check_cancel)


def gen_photo(payload: dict, shots: list, i: int, ctx, n: int) -> str:
    s = shots[i]
    src = s.get("src") or ""
    if not src:
        raise jobq.SegError("这一段没有照片", "fatal")
    prompt, negative = "", ""
    if n < 2:
        ctx.patch_shot(i, state="run", stateText="正在按照片写运镜…")
        try:
            plan = photo_plan(src, f"{s.get('desc') or ''}｜字幕：{s.get('caption') or ''}")
            prompt = plan.get("prompt") or ""
            negative = "，".join(plan.get("absent") or [])
            seen = "、".join((plan.get("visible") or [])[:3])
            ctx.patch_shot(i, stateText=f"照片里看到：{seen}" if seen else "已按照片定制运镜",
                           planSeen=seen)
        except Exception:
            ctx.patch_shot(i, stateText="读图失败，改用通用微动")
    if not prompt or n >= 2:
        prompt = ("Gentle natural motion of the scene exactly as it is, soft light, "
                  "subtle movement, no new subjects.")
        if n >= 2:
            prompt = _soften_prompt(prompt)

    def tick(sec):
        # 并发时不能更新全局 stage —— 会互相覆盖总进度
        ctx.patch_shot(i, stateText=f"照片动起来 · 已等 {sec} 秒")

    tid = i2v_submit(src, prompt, s.get("dur") or SEG_SEC, "strict", negative)
    return wait_video(tid, tick, guard=ctx.check_cancel)


def gen_segment(payload: dict, shots: list, i: int, ctx, n: int,
                 sheets: dict | None = None) -> str:
    """生成第 i 段。n 是第几次尝试（0 起）：两次之后换收敛版 prompt。"""
    s = shots[i] or {}
    if (s.get("kind") or "comic") == "photo":
        return gen_photo(payload, shots, i, ctx, n)
    return gen_comic(payload, shots, i, ctx, n, sheets)
