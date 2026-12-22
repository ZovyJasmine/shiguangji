# -*- coding: utf-8 -*-
"""
人物锚 / 场景锚 / 单格画面句：让全片是同一个人、同一个地方
==========================================================
三个概念，别混：

  · 人物锚（ANCHOR_HEAD 开头）：这一镜出场的人「长什么样」，出片前强制前置到 prompt，
    幂等 —— 已经加过就不再加，重试不会越拼越长。
  · 场景锚（SCENE_HEAD 开头）：这一格在「哪个地方」，同样每次按当前场景表重算。
  · 单格画面句（_shot_prompt_core）：用户改了中文描述后，按当前描述重写英文画面句，
    **明确禁止写地点** —— 地点只由场景锚在句尾给出。

依赖：app/domain/prompts.py（画风）+ app/clients/llm.py（重写画面句）。
"""

import re

from app.clients.llm import llm_chat
from app.domain.prompts import STYLE_DEFAULT, style_hint

# ------------------------------------------- 人物锚：让全片是同一个人
# 问题：每一格的英文 prompt 由编剧逐段写，模型每段都重新"理解"主角长相，
# 走 t2v 的段落更是从零画一个人 —— 于是 57 秒的片子里出现四张脸。
# 做法：编剧先定一句 character（外形/服装/配色），服务端在出片前把它
# 强制前置到每一段 prompt，并写进每一段的 shot 字段，重出/编辑也带得上。
# 幂等：已有锚（以 ANCHOR_HEAD 开头）就不再重复加，避免重试时越拼越长。
ANCHOR_HEAD = "Same protagonist throughout the whole film: "

# 一镜最多几个人。再多模型就开始糊脸（实测 4 人以上基本认不出谁是谁），
# 而且多出来的参考图会互相污染 —— 两张定妆图一起喂，容易出现"混血脸"。
MAX_CAST = 3


def _cast_anchor(cast: list) -> str:
    """把这一镜的出场人物写成一句英文锚。

    单人时就是老句式（Same protagonist throughout...），多人时在同一个句子里
    追加 "Also appearing…"。为什么不换一个开头：锚的幂等判断靠 ANCHOR_HEAD，
    换开头会让「已经加过锚」的段落被重复加一遍。
    """
    looks: list[str] = []
    for c in cast or []:
        look = str((c or {}).get("look") or "").strip().rstrip(". ")
        if look and look not in looks:
            looks.append(look)
    if not looks:
        return ""
    main, others = looks[0], looks[1:MAX_CAST]
    out = f"{ANCHOR_HEAD}{main}."
    if others:
        out += (" Also appearing, and identical in every shot they are in: "
                + "; ".join(others) + ".")
        out += (" Every shot shows these exact same people — identical faces, "
                "hairstyles, body and outfits.")
    else:
        out += (" Every shot shows this exact same person — identical face, "
                "hairstyle, body and outfit.")
    return out


def _strip_anchor(p: str) -> str:
    """剥掉 prompt 开头那句旧锚。

    为什么要剥：锚是出片时按当前人物表现算的，而 prompt 是分镜时写死存下来的。
    用户在界面上把「短发」改成「长发」之后，旧锚还压在开头，
    出片端看到 ANCHOR_HEAD 就会以为「已经有锚了」而跳过 —— 改了半天没生效。
    先剥再加，锚永远等于当前人物表。
    """
    out = p
    if out.startswith(ANCHOR_HEAD):
        for tail in ("outfits.", "outfit."):
            i = out.find(tail)
            if i >= 0:
                out = out[i + len(tail):].strip()
                break
    # 场景锚也是每次按当前地方重算的，旧的必须剥掉。
    # 不剥就会变成「…Setting: inside a cable car. Setting: a mountain road.」——
    # 模型会听先出现的那句，用户改了场景却还是原来那个地方。
    at = out.rfind(SCENE_HEAD)
    if at > 0:
        out = out[:at].strip()
    return out


def _with_anchor(prompt: str, character) -> str:
    """character 可以是一句字符串（老调用），也可以是 cast 列表。"""
    p = _strip_anchor((prompt or "").strip())
    if isinstance(character, (list, tuple)):
        c = _cast_anchor(list(character))
    else:
        c = (character or "").strip()
        if c:
            c = (f"{ANCHOR_HEAD}{c.rstrip('. ')}. Every shot shows this exact same "
                 f"person — identical face, hairstyle, body and outfit.")
    if not c:
        return p
    return f"{c} {p}".strip()


def _characters_of(payload: dict) -> list:
    """这部片子的人物表。老数据没有它，返回空列表，下面几个取值函数会走兜底。"""
    return [c for c in (payload.get("characters") or []) if isinstance(c, dict)]


def _cast_of(payload: dict, shot: dict) -> list:
    """这一镜出场的人。

    查的是 payload 里的人物快照，不是库 —— 片子的长相以出片那一刻为准，
    之后用户在库里改人物、删人物，都不该影响已经做完的片子重新拼接。
    """
    chars = _characters_of(payload)
    keys = shot.get("cast")
    if isinstance(keys, list) and keys:
        by_key = {str(c.get("id") or c.get("key") or ""): c for c in chars}
        out = [by_key[str(k)] for k in keys if str(k) in by_key]
        if out:
            return out[:MAX_CAST]
    # 老分镜：整片只有一个 character 字符串
    one = str(shot.get("character") or payload.get("character")
              or payload.get("world") or "").strip()
    return [{"id": "", "name": "", "look": one, "sheet": ""}] if one else []


def _character_of(payload: dict, shot: dict) -> str:
    """只要主角那一个人的外形（老接口用）。"""
    cast = _cast_of(payload, shot)
    return str(cast[0].get("look") or "").strip() if cast else ""


# ------------------------------------------- 场景锚：同一个地方每次都是同一个地方
# 「场景锚」是这套流程里唯一**不会被 i2v 抹掉**的东西（见 STYLE_HINTS 上面的注释）。
# 所以它必须来自场景库、按名字复用，而不是每镜让模型自由写一句 ——
# 自由写的结果是同一个厨房每段长一个样，观众会以为换了三个地方。
SCENE_HEAD = "Setting: "

def _scenes_of(payload: dict) -> list:
    return [s for s in (payload.get("scenes") or []) if isinstance(s, dict)]


def _scene_of(payload: dict, shot: dict) -> str:
    """这一镜的场景锚。找不到就退回整片的 world（老分镜只有它）。"""
    key = str(shot.get("scene") or "").strip()
    if key:
        for s in _scenes_of(payload):
            if str(s.get("id") or s.get("key") or "") == key:
                return str(s.get("anchor") or s.get("desc") or "").strip()
    return str(payload.get("world") or shot.get("world") or "").strip()


def _with_scene(prompt: str, anchor: str) -> str:
    """把场景锚挂到 prompt 末尾。幂等：同一个锚已经在里面就不再重复加。"""
    a = (anchor or "").strip().rstrip(". ")
    if not a:
        return prompt
    if a in prompt:
        return prompt
    return f"{prompt.strip()} {SCENE_HEAD}{a}."


# 出图提示词里不该出现的「地点 / 机位」痕迹。
# 用户换了场景，这些词要是还留在句子里，模型就照着旧地方画 ——
# 「我把场景改成公路了，画出来还在缆车上」十次里有九次是这句旧地点没清掉。
_PLACE_BITS = re.compile(
    r"(\b(?:inside|in|outside|aboard|on\s+board|at|near)\s+(?:the|a|an)?\s*"
    r"(?:bus|coach|train|cable\s?-?car|car|van|vehicle|carriage|room|shop|store|"
    r"house|street|road)\b"
    r"|\bthrough\s+the\s+\w+\b"
    r"|\bwindow(?:s)?\b"
    r"|\baerial\b|\bbird'?s[\s-]?eye\b|\bfrom\s+above\b|\bpanoramic\b"
    r"|\blooking\s+down\b|\bhigh\s+above\b|\bbackground\b|\bsetting\b)",
    re.I)


def _drop_place_bits(txt: str) -> str:
    """把重写结果里残留的地点小句整段删掉（按逗号切，删掉命中的那一小句）。

    为什么不整句舍弃：这一格的人和动作是对的，脏的只是
    「medium shot from inside the bus」这种半句。按小句删，留下的仍是一句能出图的话。
    """
    parts = [p.strip() for p in (txt or "").split(",")]
    kept = [p for p in parts if p and not _PLACE_BITS.search(p)]
    out = ", ".join(kept).strip(" .")
    return out if len(out) >= 12 else (txt or "").strip()


def _shot_prompt_core(payload: dict, shot: dict) -> str:
    """把这一格的**中文描述**写成英文画面句 —— 只写人和动作，不写地点。

    为什么要有这一步：用户在界面上改的是中文描述和场景（只有这两样是他看得懂的）。
    但真正喂给出图模型的是分镜时写死的那句英文 prompt —— 它里面往往写着
    「sitting inside a cable car」。用户把场景换成「去老君山的公路上」以后，
    出片端只会在句尾追加一句新的 Setting，句子主体还是缆车，画出来当然还是缆车。

    所以凡是「用户改过」的段落（dirty），出片前都按**当前**的中文描述重写一遍，
    并且**禁止模型写地点** —— 地点只由 scene.anchor 在句尾给出。这样：
      改描述 → 画面跟着变；改场景 → 真的换地方；两者都不改 → 不动（沿用原 prompt）。
    """
    desc = str(shot.get("desc") or "").strip()
    if not desc:
        return ""
    hint = style_hint(payload.get("style") or STYLE_DEFAULT)
    cast = _cast_of(payload, shot)
    who = "、".join(
        str(c.get("name") or "") + (f"（{c['gender']}）" if str(c.get("gender") or "").strip() else "")
        for c in cast if str(c.get("name") or "")) or "没有人（空镜）"
    where = _scene_of(payload, shot)
    system = (
        "你在给一部动画短片写单格画面提示词（英文）。"
        "只写：这一格里的人在做什么、表情与动作、手里的道具、机位景别、光线。"
        "**绝对不要写地点**：不要出现房间、车厢、座位、窗外、山、街道、店铺、"
        "背景等任何环境描写，也不要写 from inside the bus / through the window / "
        "aerial view / looking down 这类机位地点语 ——"
        "地点由系统在出片时单独拼在句尾，你写了就会和它打架（用户改了场景也白改）。"
        "人物只写上面给的这几位，用 the woman / the man / both of them 这类说法；"
        "不要猜年龄、发色、衣服，也不要添人减人（长相由系统另一句锚负责）。"
        "如果描述里没写他们具体在做什么，就补一个自然的小动作（望着窗外、靠着椅背、"
        "回头看向同伴），别让人物空站着。"
        "画面里不要出现文字。只输出一句英文，不加引号。"
    )
    user = (
        f"这一格的画面描述（中文，用户可能刚改过）：{desc}\n"
        f"出场人物（就这几个）：{who}\n"
        f"这一格所在的地方（只帮你判断动作合不合理，**不要写进提示词**）：{where or '未指定'}\n"
        f"风格关键词（提示词要以它开头）：{hint}\n"
        "请写一句英文画面提示词，以风格关键词开头，只描述这一格里**人和动作**。"
    )
    out = ""
    try:
        out = llm_chat(user, system, max_tokens=300).strip().strip('"').strip()
    except Exception:
        out = ""
    out = " ".join(out.split())
    # 模型经常「忍不住」补一句机位（medium shot from inside the bus）——
    # 那半句正是旧场景借尸还魂的地方，删掉，地名只留句尾的 scene.anchor 那一句。
    out = _drop_place_bits(out)
    return out[:600]

