# -*- coding: utf-8 -*-
"""
出片编排（唯一一份）
===================
「整片出片 / 重出一段或几段 / 只拼接」三条路都在这，共用 `_sheets_for` 与 `_produce`：
**这两个曾经各写一遍**（V2-97：批量重出串行跑十几分钟，就是复制出来时忘了并发）。

本模块只管**顺序与并发**：先备定妆图 → 并发跑段 → 收口报错 → 拼接存作品。
「怎么画一段」「怎么拼接」「怎么排分镜」都不在这 —— 由 server.py 在导入时 **bind** 进来
（和 jobq.bind 一个套路，避免循环依赖）。

    bind(gen_segment=..., stitch=..., ensure_sheets=..., concurrency=lambda: SEG_CONCURRENCY)

为什么要 bind 而不是直接 import：这几件事都要用 server 里的 API Key、媒体层和提示词，
直接 import 会绕成环。bind 传进来的是 lambda，调用时才去 server 里取名字 ——
所以走查脚本 patch `server._gen_segment` 依然有效（这一点很关键）。
"""
import jobq
import db

from app.domain.prompts import style_canon

# 由 server.py 在导入时注入（见文件头）。缺一个就在调用处直接 NameError，不会静默跑错。
gen_segment = None
stitch = None
ensure_sheets = None
cast_of = None
characters_of = None
sheet_ok = None
storyboard_core = None
concurrency = None


def bind(**kw) -> None:
    """把「怎么做一段 / 怎么拼」注进来。命名与文件头部一致。"""
    g = globals()
    for k, v in (kw or {}).items():
        if k in g and callable(v):
            g[k] = v


def _need_cast(p: dict, shots: list, todo: list) -> list:
    """这些段里要出场的人。照片段不画定妆图，漫画段才要。"""
    need: list = []
    for i in todo:
        if (shots[i].get("kind") or "comic") != "comic":
            continue
        for c in cast_of(p, shots[i]):
            cid = str(c.get("id") or "")
            if cid and cid not in need:
                need.append(cid)
    return need


def _sheets_for(p: dict, ctx, shots: list, todo: list, note: str, start: int = 0) -> dict:
    """这次要出的人，定妆图备齐：有的直接复用（不重复花钱），缺的才画（内部并发）。

    为什么复用而不是重画：那正是「同一个『我』每部片子都长一样」的原因。
    画不出来就退回纯文字描述继续，不让整条片停在定妆图上。
    """
    need = _need_cast(p, shots, todo)
    sheets = {str(c.get("id")): str(c.get("sheet"))
              for c in characters_of(p)
              if str(c.get("id")) in need and sheet_ok(c.get("sheet"))}
    missing = [k for k in need if k not in sheets]
    if missing:
        ctx.stage(f"正在给 {len(missing)} 个人出定妆图（{note}）", start)
        try:
            sheets.update({k: v for k, v in ensure_sheets(p, missing, ctx).items() if v})
        except Exception as e:                        # 定妆图失败不该让整条片停下
            ctx.stage(f"定妆图没出来（{str(e)[:24]}）· 退回纯文字描述继续", start)
        db.update_job(ctx.id, payload=p)
    return sheets


def _produce(p: dict, ctx, shots: list, todo: list, sheets: dict, *,
             start: int = 0, ok_text: str = "✓ 已出片", ok_extra: dict | None = None,
             fail_tail: str = "其余已出的都留着，重试只补这几段") -> None:
    """并发把 todo 这些段做出来。**整片出片和批量重出共用这一份**，不再各写一遍。

    段与段互不依赖（每段都从定妆图派生自己的首帧，不抽上一段的末帧），
    所以同时跑的时间是「最慢那一段」，不是六段相加。上限认 SEG_CONCURRENCY，
    撞 429 把它调小就行。某段失败不打断其他段 —— 钱已经花了，让剩下的跑完，
    最后如实报是哪几段没出来。
    """
    todo = list(todo or [])
    if not todo:
        return
    cap = max(1, min(concurrency(), len(todo)))
    ctx.stage(f"{ctx.label} · 共 {len(todo)} 段 · 同时跑 {cap} 段", start)
    got = jobq.run_parallel(
        ctx, todo,
        lambda i: jobq.attempt(
            ctx, i, lambda k, _i=i: gen_segment(p, shots, _i, ctx, k, sheets)),
        concurrency(),
    )
    extra = dict(ok_extra or {})
    for i, url in (got or {}).items():
        ctx.patch_shot(i, video=url, state="ok", stateText=ok_text, dirty=False, **extra)
    if ctx.failures:
        who = "、".join(str(x + 1) for x in sorted(ctx.failures))
        raise jobq.SegError(f"第 {who} 段没出来（{fail_tail}）", "retry")


def _with_user_videos(p: dict, ctx, shots: list) -> list:
    """把日记里「还没进段表」的视频块补回段表，插在它原来的位置。

    为什么需要：视频是排在分镜之后才加进日记的，前端手里的 shots 还是上一版，
    里面没有这一段 —— 出片/拼接都按 shots 走，成片里就看不到用户拍的视频。
    定位靠照片：照片段和 img 块是 1:1 且顺序一致，拿「这一块前面有几张照片」
    就能把它插回原位；一张照片都没有就放在片头。
    已经出好片的段一个都不动（不重新花钱），只是把漏掉的那几段补进来。
    """
    blocks = [b for b in (p.get("blocks") or []) if isinstance(b, dict)]
    vids = [b for b in blocks if b.get("type") == "video" and b.get("src")]
    if not vids:
        return shots

    have = set()
    for s in shots:
        if isinstance(s, dict):
            have.add(str(s.get("video") or ""))
            have.add(str(s.get("src") or ""))
    missing = [b for b in vids if str(b.get("src")) not in have]
    if not missing:
        return shots

    photos = [i for i, s in enumerate(shots)
              if isinstance(s, dict) and (s.get("kind") or "") == "photo"]
    # 每条视频插在「它前面最后一张照片」那条之后；没有前置照片就插在片头
    anchor: dict[int, list] = {}
    for b in missing:
        before = 0
        for x in blocks:
            if x is b:
                break
            if x.get("type") == "img":
                before += 1
        at = photos[before - 1] + 1 if before and before <= len(photos) else 0
        anchor.setdefault(at, []).append({
            "kind": "video",
            "src": str(b.get("src")),
            "video": str(b.get("src")),
            "videoName": b.get("name") or "",
            "dur": float(b.get("dur") or 0) or 5.0,
            "desc": "这一段是你自己拍的视频，原样拼进成片",
            "caption": "", "captions": [], "cast": [], "scene": "", "prompt": "",
            "state": "keep", "stateText": "✓ 你自己拍的视频，原样拼进成片", "dirty": False,
        })

    out: list = []
    for i, s in enumerate(shots):
        out.extend(anchor.get(i, []))
        out.append(s)
    out.extend(anchor.get(len(shots), []))       # 尾部的视频接在最后一段后面

    # 段号跟着新顺序重排：序号是烧在画面上的（01/02…），重号会看出来
    t = 0.0
    for i, s in enumerate(out):
        if not isinstance(s, dict):
            continue
        s["no"] = f"{i + 1:02d}"
        d = float(s.get("dur") or 5)
        s["dur"] = d
        s["time"] = f"{int(t)}-{int(t + d)}s"
        t += d
    if ctx is not None:
        ctx.set_shots(out)
    return out


def run_film(job: dict, ctx) -> None:
    """整条任务的编排：分镜（没排就先排）→ 逐段（沿用的跳过）→ 拼接 → 存作品。"""
    p = dict(job.get("payload") or {})
    shots = list(ctx.shots or [])
    if not shots:
        ctx.stage("正在读日记、排分镜…", 0)
        data = storyboard_core(p.get("blocks") or [], style_canon(p.get("style") or ""),
                              p.get("mood") or "治愈", int(p.get("duration") or 15),
                              p.get("light") or "", p.get("characters") or [],
                              p.get("scenes") or [])
        # 视频段一出来就有「片」了（就是用户拍的那段）：给它 video=src，
        # 后面「有 video 且没标脏」那一支会自动沿用，不会去调模型重画
        shots = []
        for s in (data.get("shots") or []):
            s = dict(s)
            s["video"] = (s.get("src") or "") if s.get("kind") == "video" else ""
            shots.append(s)
        if not shots:
            raise jobq.SegError("分镜没排出来 —— 日记再写两句吧", "fatal")
        p["world"] = p.get("world") or data.get("world") or ""
        p["characters"] = data.get("characters") or []
        p["scenes"] = data.get("scenes") or []
        ctx.set_shots(shots)
        ctx.stage(f"分镜排好了 · {len(shots)} 段 · 开始逐段出片", 0)

    # 分镜是加视频之前排的：shots 里没有视频段，补进来（已出的段不动，不花钱）
    before = len(shots)
    shots = _with_user_videos(p, ctx, shots)
    if len(shots) != before:
        ctx.total = len(shots)

    n = len(shots)
    ctx.total = n
    todo: list = []
    for i, s in enumerate(shots):
        if s.get("video") and not s.get("dirty"):
            ctx.patch_shot(i, state="keep", stateText="✓ 沿用上一版（不重新生成）")
            ctx.tick_done()
            continue
        ctx.patch_shot(i, state="run", stateText="排队中…")
        todo.append(i)

    ctx.check_cancel()

    # 定妆图 → 并发逐段。两段都交给共用的那两份代码（重出也走同一份），
    # 这里只管「这次要做哪几段、进度从几开始」。
    sheets = _sheets_for(p, ctx, shots, todo, "全片只定这一次，之后每段都按它画",
                         start=n - len(todo))
    _produce(p, ctx, shots, todo, sheets, start=n - len(todo),
             ok_text="✓ 已出片", fail_tail="其余已出的都留着，重试只补这几段")

    ctx.check_cancel()
    ctx.stage("正在拼成一条（本地，不花钱）", n)
    work = stitch(p, ctx.shots)
    db.update_job(ctx.id, work_id=work["id"], video_url=(work["videos"] or [""])[0])


def run_reseg(job: dict, ctx) -> None:
    """重出一段或几段：不拼、不存作品，把新片子的地址还给前端。

    单段（「重出这一段」）照旧一路做，进度写「正在重出第 N 段」。
    **多段（勾了几段一起重出）并发跑**，和整片出片同一口径（SEG_CONCURRENCY，
    默认 6）：6 段串行一段一两个分钟，用户就是干等十几分钟；并发后整批只花
    「最慢那一段」的时间。某一段失败不打断其他段 —— 钱已经花了，让剩下的跑完，
    失败的那几段如实标出来给用户单独补。
    """
    p = dict(job.get("payload") or {})
    shots = list(ctx.shots or [])
    raw = p.get("indexes")
    if isinstance(raw, list) and raw:
        want = []
        for x in raw:
            try:
                k = int(x)
            except (TypeError, ValueError):
                continue
            if k not in want:
                want.append(k)
    else:
        want = [int(p.get("index") or 0)]
    want = [i for i in want if 0 <= i < len(shots)]
    if not want:
        raise jobq.SegError("要重出的那一段不存在", "fatal")
    many = len(want) > 1
    ctx.total = len(want)

    # 重出这些段：首帧也重画（用户多半就是因为画面不对才点重出的），
    # 但人物仍从同一张定妆图派生，不会换脸。开工前一次性清干净，
    # 并发时各段各管各的，不会互相抹掉对方刚画好的首帧。
    for i in want:
        if isinstance(shots[i], dict):
            shots[i]["frame"] = ""
    db.update_job(ctx.id, shots=shots)

    # 定妆图、并发出片：和「第一次创作」是同一份代码（_sheets_for / _produce），
    # 不另写一遍 —— 那边改了这里自动跟着改。
    sheets = _sheets_for(p, ctx, shots, want, "人物仍沿用同一张脸")

    def one(i: int) -> str:
        return jobq.attempt(ctx, i,
                            lambda k, _i=i: gen_segment(p, shots, _i, ctx, k, sheets))

    try:
        if not many:
            # 单段（「重出这一段」）：进度文案保持原样，不走并发那套
            i = want[0]
            ctx.stage(f"正在重出第 {i + 1} 段", 0)
            try:
                url = one(i)
            except jobq.SegError as e:
                ctx.mark_failed(i)
                ctx.patch_shot(i, state="fail", stateText=f"这一段没出来：{e.msg[:40]}")
                raise jobq.SegError(
                    f"第 {i + 1} 段没出来（其余已重出的都留着，点这几段再重出一次）", "retry")
            ctx.patch_shot(i, video=url, state="ok", stateText="✓ 已重新出片", dirty=False,
                           revised=int(p.get("revised") or 0))
            return
        # 多段：并发跑，和整片出片同一口径（SEG_CONCURRENCY）
        ctx.label = "并发重出中"
        _produce(p, ctx, shots, want, sheets, start=0, ok_text="✓ 已重新出片",
                 ok_extra={"revised": int(p.get("revised") or 0)},
                 fail_tail="其余已重出的都留着，点这几段再重出一次")
    finally:
        # 不管成功、失败还是被停止，都把这批里最后出好的一条记到 video_url 上
        done = [i for i in want if isinstance(shots[i], dict) and shots[i].get("video")]
        if done:
            db.update_job(ctx.id, video_url=shots[max(done)]["video"])


def run_stitch(job: dict, ctx) -> None:
    """只拼接：各段都齐了，直接拼成一条存成作品（「再改一版」的最后一步）。"""
    p = dict(job.get("payload") or {})
    shots = list(ctx.shots or [])
    if not shots:
        raise jobq.SegError("没有可拼接的片段", "fatal")
    # 「拼成新的」之前刚往日记里加了视频：补进段表，否则拼出来的成片里没有它
    shots = _with_user_videos(p, ctx, shots)
    ctx.total = len(shots)
    ctx.stage("正在拼成一条（本地，不花钱）", len(shots))
    work = stitch(p, shots)
    db.update_job(ctx.id, work_id=work["id"], video_url=(work["videos"] or [""])[0])


