# -*- coding: utf-8 -*-
"""
生图：定妆图 + 每镜首帧图（唯一一份）
=====================================
两个入口，一条链：

  · `sheet_for()`    给「一个人」画定妆图 —— 纯文字出图，单人、正面、全身、纯色底。
  · `t2i_submit()`   通用生图 —— 定妆图（不带参考图）和首帧图（带 1~N 张定妆图）都走它。

**模型按用途分开，别合并回一个 `T2I_MODEL`**（2026-12-01 实测，见 `_t2i_chain` 注释）：
定妆图要「画风正」，首帧要「会按镜头重新构图」，两个模型各有所长。

    T2I_MODEL_SHEET = wan2.6-t2i      纯文字：唯一「说日系就真给赛璐璐」的
    T2I_MODEL_FRAME = wan2.6-image    带参考图：会重新构图（人走上石阶、换景）
    T2I_MODEL       = qwen-image-2.0  通用兜底：两条路都收，配错模型时靠它自救

依赖方向：本模块只往下（clients / infra / prompts / cast），**不 import server**。
"""
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import requests

import jobq
import media
from app.clients import dashscope as ds
from app.config import API_KEY, BASE, CFG
from app.domain.cast import MAX_CAST, _characters_of
from app.domain.prompts import STYLE_DEFAULT, _style_look
from app.infra.images import image_to_data_url


# ------------------------------------------------- 生图：定妆图 + 每段的首帧图
T2I_URL = f"{BASE}/api/v1/services/aigc/multimodal-generation/generation"

# 生图接口的并发闸门。实测 6 路并发出片时，429 恰好出现在"同时画 6 张首帧图"
# 的那一刻，而视频那 6 路全过了 —— 所以视频可以开到 6 路，生图必须单独限流。
try:
    T2I_CONCURRENCY = max(1, min(4, int(str(CFG.get("T2I_CONCURRENCY") or 2).strip())))
except Exception:
    T2I_CONCURRENCY = 2
_T2I_GATE = threading.BoundedSemaphore(T2I_CONCURRENCY)

# 参考图只说明"这个人长什么样"，不许它把姿势和构图一起搬过来。
# P0 实测：不加这句，prompt 里写"一手扶门"，出来的仍是定妆图那个站姿。
REF_GUARD = (
    "The reference image defines ONLY this character's face, hairstyle and clothing. "
    "Do NOT copy its pose, camera angle, framing or background. "
)

# 多人同框：每个出场人物一张定妆图，按顺序喂。必须说清「第几张是谁」——
# 不说的话模型会把两张脸揉成一张（实测：两个人的发型各取一半）。
REF_GUARD_MULTI = (
    "The reference images each define ONLY the face, hairstyle and clothing of the "
    "character they show, in this order: image 1 = the protagonist, image 2 = the second "
    "person, image 3 = the third person. Keep them as separate people. "
    "Do NOT copy any of their poses, camera angles, framing or backgrounds. "
)


def _t2i_post(body: dict):
    """提交一次生图，429 自己退避（2/4/8/16 秒）。外层重试只等 3/10 秒，对限流不够。"""
    r = None
    for n in range(4):
        try:
            with _T2I_GATE:
                r = ds.post(T2I_URL, body, timeout=180)
        except requests.RequestException as e:
            raise jobq.SegError(f"生图提交失败：{str(e)[:120]}", "retry")
        if r.status_code != 429:
            return r
        time.sleep(2 * (2 ** n))
    return r


# 生图模型的兜底顺序。**只放「能力对得上」的模型**：
# 带参考图的（首帧图）要能吃图，纯文字的（定妆图）要能空着图出图。
# 2026-12-01 全在这把 Key 上逐个实测过，不要再凭猜加名字。
# 写法：T2I_FALLBACK_TEXT=wan2.6-t2i,qwen-image-2.0（逗号分隔，写在 .env 里）
T2I_FALLBACK_REF = ["qwen-image-2.0", "wan2.6-image", "wan2.6-t2i"]   # 带参考图：能吃图的优先
T2I_FALLBACK_TEXT = ["qwen-image-2.0", "wan2.6-t2i", "wan2.6-image"]  # 纯文字：只出文的优先


def _t2i_fallback(has_ref: bool) -> list:
    """兜底链：默认用上面那张表，`.env` 里同名的键可以覆盖（换模型不用改代码）。

    读 CFG 而不是只读模块常量，是为了让「配置」只有一个来源 ——
    走查也能直接改 `CFG["T2I_FALLBACK_TEXT"]` 模拟「整组模型都没开通」。
    """
    key = "T2I_FALLBACK_REF" if has_ref else "T2I_FALLBACK_TEXT"
    raw = CFG.get(key)
    if isinstance(raw, str):
        got = [x.strip() for x in raw.split(",") if x.strip()]
        if got:
            return got
    elif isinstance(raw, (list, tuple)) and raw:
        return [str(x).strip() for x in raw if str(x).strip()]
    return list(T2I_FALLBACK_REF if has_ref else T2I_FALLBACK_TEXT)


def _t2i_chain(has_ref: bool) -> list:
    """这次该按什么顺序试模型：**按用途选主模型**，后面跟能力匹配的兜底。

    为什么要分用途（2026-12-01 实测结论，别合并回一个 T2I_MODEL）：
      · 定妆图（纯文字）用 wan2.6-t2i —— 它是唯一「说日系就真给赛璐璐」的，
        qwen-image-2.0 无论怎么写都出半写实厚涂，人物还显老；
      · 首帧图（带参考图）用 wan2.6-image —— 它会按镜头重新构图（人走上石阶、村景），
        qwen-image-2.0 只会把定妆图的站姿原样搬过来。
    T2I_MODEL 退回「通用兜底」的位置，用户填错或某个模型下线时靠它接住。
    """
    generic = str(CFG.get("T2I_MODEL") or "").strip() or "qwen-image-2.0"
    primary = str(CFG.get("T2I_MODEL_FRAME" if has_ref else "T2I_MODEL_SHEET") or "").strip()
    extra = _t2i_fallback(has_ref)
    out = []
    for m in [primary, generic] + extra:
        if m and m not in out:
            out.append(m)
    return out


def _t2i_model_blocked(r) -> bool:
    """这次失败是「模型没开通 / 没这个模型名」，换模型还有救。

    403 Unpurchased 是账号侧没授权；404 / Model not exist 是名字不对。
    这两种都跟 prompt、内容无关，重试同一个模型永远不会成功。
    """
    if r is None:
        return False
    low = (r.text or "").lower()
    if r.status_code == 403:
        return True
    if r.status_code in (400, 404) and ("model not exist" in low or "unpurchased" in low):
        return True
    return False


def t2i_submit(prompt: str, ref="", size: str = "720*1280", kind: str = "frame") -> str:
    """文生图 / 参考图生图。同步接口，返回本地图片地址（失败抛 SegError）。

    ref 可以是一张图，也可以是一串 —— 多人同框时每个出场人物一张定妆图。
    多图输入不是每个模型版本都收，400 就退成只用第一张（主角），
    其余人靠 prompt 里的外形描述画：宁可「没那么像」，也别整段出不来。

    kind：frame = 每镜首帧（临时图，用完就回收）；sheet = 人物定妆图（长期留着复用）。
    """
    if not API_KEY:
        raise jobq.SegError("未配置 DASHSCOPE_API_KEY", "fatal")
    refs = [ref] if isinstance(ref, str) else [x for x in (ref or []) if x]
    refs = [x for x in refs if x][:MAX_CAST]

    def body_of(rs, model):
        content = [{"image": image_to_data_url(x)} for x in rs]
        content.append({"text": prompt.strip()})
        return {
            "model": model,
            "input": {"messages": [{"role": "user", "content": content}]},
            "parameters": {"size": size, "n": 1, "watermark": False},
        }

    tried = []
    r = None
    last_model = ""
    for model in _t2i_chain(bool(refs)):
        last_model = model
        tried.append(model)
        r = _t2i_post(body_of(refs, model))
        if r is not None and r.status_code == 400 and len(refs) > 1:
            r = _t2i_post(body_of(refs[:1], model))
        if _t2i_model_blocked(r):
            # 这把 Key 没开通 / 没这个模型名 —— 换下一个候选，别整段直接判死。
            # 403 Unpurchased 属于账号侧配置，重试同一模型永远不会成功。
            continue
        break
    if r is None:
        raise jobq.SegError("生图没有响应", "retry")
    if r.status_code == 429:
        raise jobq.SegError("生图被限流（429），退避 30 秒后仍不行", "retry")
    if r.status_code != 200:
        if _t2i_model_blocked(r):
            raise jobq.SegError(
                f"生图模型全部不可用（试过 {'、'.join(tried)}）："
                "当前 API Key 没有这些模型的权限。请到百炼控制台开通，"
                "或在 backend/.env 里把 T2I_MODEL 改成有权限的生图模型", "fatal")
        raise jobq.SegError(f"生图失败 HTTP {r.status_code}（{last_model}）：{r.text[:160]}",
                            ds.err_kind(r.status_code, r.text))
    try:
        remote = r.json()["output"]["choices"][0]["message"]["content"][0]["image"]
    except (KeyError, IndexError, TypeError):
        raise jobq.SegError("生图返回里没有图片地址", "retry")
    try:
        data = requests.get(remote, timeout=180).content
    except requests.RequestException as e:
        raise jobq.SegError(f"下载生成图失败：{str(e)[:120]}", "retry")
    if not data or len(data) < 1024:
        raise jobq.SegError("生成图是空的", "retry")
    # 走媒体层而不是自己拼路径：定妆图要落到 sheets/（长期留），
    # 首帧图落到 frames/（临时）。写错目录，第一次点「清理」人脸就没了。
    got = media.put_bytes(data, ".png", kind)
    return got["url"]


def _sheet_ok(path: str) -> bool:
    """定妆图还在不在。文件被回收站收走了要重画，否则出片端会带着一个坏地址。"""
    p = media.local_of(str(path or "").strip())
    return bool(p and p.is_file())




# ---------------------------------------------------------------------------
# 性别矫正：用户把「女」改成「男」，英文外形里还写着 a young woman ——
# 定妆图和每一格的锚都照旧画成女相。这里做一层兜底改写：
# 真的按性别替换 token（woman→man、she→he、her→his…），
# 外面的 LLM 改写更好（会连发型一起换），失败时就用这层，绝不能画反。
_GENDER_F2M = {
    "woman": "man", "women": "men", "girl": "boy", "girls": "boys",
    "female": "male", "lady": "gentleman", "ladies": "gentlemen",
    "mother": "father", "mom": "dad", "mum": "dad",
    "daughter": "son", "sister": "brother", "wife": "husband",
    "aunt": "uncle", "she": "he", "her": "his", "hers": "his",
    "herself": "himself", "feminine": "masculine",
}
_GENDER_M2F = {v: k for k, v in _GENDER_F2M.items() if v not in ("his", "himself")}
# her→his 与 him→his 之类多对一的反向要单独补，否则 {v:k} 会丢
_GENDER_M2F.update({"his": "her", "him": "her", "himself": "herself",
                    "men": "women", "boys": "girls", "gentlemen": "ladies"})


def _gender_code(gender: str) -> str:
    """把「男 / 女 / male / M / 男生 …」收敛成 m / f / ''。"""
    g = str(gender or "").strip().lower()
    if not g:
        return ""
    if g in ("男", "男性", "男生", "男孩", "m", "male", "man", "boy", "小伙", "男子"):
        return "m"
    if g in ("女", "女性", "女生", "女孩", "f", "female", "woman", "girl", "姑娘", "女子"):
        return "f"
    if "男" in g or "male" in g:
        return "m"
    if "女" in g or "female" in g:
        return "f"
    return ""


def _regender(text: str, gender: str) -> str:
    """按性别替换英文里的性别词，保留大小写。识别不出性别就原样返回。"""
    code = _gender_code(gender)
    src = str(text or "")
    if not code or not src:
        return src
    table = _GENDER_F2M if code == "m" else _GENDER_M2F
    pat = re.compile(r"\b(" + "|".join(sorted(map(re.escape, table), key=len, reverse=True)) + r")\b",
                     re.IGNORECASE)

    def sub(m):
        w = m.group(0)
        rep = table.get(w.lower())
        if not rep:
            return w
        if w.isupper():
            return rep.upper()
        if w[:1].isupper():
            return rep[:1].upper() + rep[1:]
        return rep

    return _hair_for_gender(pat.sub(sub, src), gender)


def _hair_for_gender(text: str, gender: str) -> str:
    """换性别时最常见的残留是发型（shoulder-length / long hair / ponytail）。
    只改最明显的那几种；改不到的交给模型改写那条路。"""
    if _gender_code(gender) != "m":
        return text
    out = re.sub(r"\b(shoulder[- ]length|long|waist[- ]length)\s+(black |brown |dark |blonde |red )?hair\b",
                 lambda m: "short " + (m.group(2) or "") + "hair", text, flags=re.I)
    out = re.sub(r"\b(ponytail|pigtails?|bob cut|hair bun|bun)\b", "short hair", out, flags=re.I)
    out = re.sub(r"\b(skirt|dress|heels|high heels)\b", lambda m: "trousers" if m.group(1).lower() in ("skirt", "dress") else "sneakers",
                 out, flags=re.I)
    return out


def _look_contradicts(look: str, gender: str) -> bool:
    """这句外形和用户填的性别是否明显打架（用于决定要不要先改写再画）。

    必须按整词判断：woman 里含 man，用 in 判断会得出「又是女又是男」，
    结果是该改写的时候不改，定妆图继续画成女的。
    """
    code = _gender_code(gender)
    low = str(look or "")
    if not code or not low.strip():
        return False
    fem = re.search(r"\b(woman|women|girl|girls|female|lady|ladies|mother|she|her|hers)\b", low, re.I)
    mal = re.search(r"\b(man|men|boy|boys|male|gentleman|gentlemen|father|he|his|him)\b", low, re.I)
    if code == "m":
        return bool(fem) and not bool(mal)
    return bool(mal) and not bool(fem)


def _sheet_for(style: str, look: str, gender: str = "") -> str:
    """给一个人画定妆图：单张、单人、正面、全身、纯色背景。

    三视图拼版试过，作废 —— 排版感会被带进镜头，人像变成「设定页」的一格。
    这里只定「这个人长什么样」，不涉及任何镜头。
    """
    # 只要画风那一句：style_hint 的后半句是**场景**（田野/木屋/猫/夏日树影），
    # 那是给镜头用的。定妆图一边说「纯色底」一边列场景，模型会两边都听 ——
    # 2026-12-01 实测 qwen 把整片村景和猫一起画进定妆图，背景会跟着进镜头。
    hint = _style_look(style)
    who = _regender((look or "").strip(), gender) or "the main character of this story"
    gnote = {"m": " The character is male: masculine face, build and styling.",
             "f": " The character is female: feminine face, build and styling."}.get(
        _gender_code(gender), "")
    prompt = (
        f"{hint} Character reference of {who}. Standing straight facing the camera, "
        # 全身要写死，而且要写「含鞋」：不写的话 wan2.6-t2i 会裁到膝盖（实测）
        "front view, full body from head to shoes, entire figure visible, calm neutral expression. "
        # 背景必须写成「棚拍纯色底 + 逐项排除」：只写 plain background，
        # 模型会自己脑补村景/猫/栅栏（实测），而这些会被带进镜头。
        "Background: flat solid pale beige studio backdrop only — no scenery, no landscape, "
        "no house, no trees, no animals, no props. "
        f"Single figure only, one character, no panels, no text, no border.{gnote}"
    )
    return t2i_submit(prompt, kind="sheet")


def _ensure_sheets(payload: dict, keys=None, ctx=None) -> dict:
    """把这部片子要用的定妆图补齐，返回 {人物 id: 图片地址}。

    有定妆图的直接用 —— **这就是「跨片子同一张脸」的全部来源**：
    复用的人不再重新出图，也就不会出现同一个人两副面孔。
    没有的才画，而且并发画：三个人物串行要干等一分多钟，用户会以为卡死了。
    某个人画失败不影响其他人 —— 出图时那个人退成纯文字描述。
    """
    chars = _characters_of(payload)
    want = {str(k) for k in keys} if keys else None
    todo = []
    for c in chars:
        cid = str(c.get("id") or "")
        if not cid or not str(c.get("look") or "").strip():
            continue
        if want is not None and cid not in want:
            continue
        if _sheet_ok(c.get("sheet")):
            continue
        todo.append(c)
    if todo:
        style = payload.get("style") or STYLE_DEFAULT
        if ctx:
            ctx.stage(f"正在给 {len(todo)} 个人出定妆图"
                      f"（已有定妆图的直接复用，不重复花钱）", None)

        def one(c):
            try:
                return str(c.get("id") or ""), _sheet_for(
                    style, str(c.get("look") or ""), str(c.get("gender") or ""))
            except jobq.SegError:
                return str(c.get("id") or ""), ""

        with ThreadPoolExecutor(max_workers=min(len(todo), MAX_CAST),
                                thread_name_prefix="sgj-sheet") as pool:
            for cid, url in list(pool.map(one, todo)):
                if not url:
                    continue
                for c in chars:
                    if str(c.get("id") or "") == cid:
                        c["sheet"] = url
        payload["characters"] = chars
    return {str(c.get("id") or ""): str(c.get("sheet") or "")
            for c in chars if c.get("id")}
