# -*- coding: utf-8 -*-
"""
画风 / 光影 / 素材忠实度：全是「写进 prompt 的话」，不含任何模型调用。
=====================================================================
这些表是实测筛出来的（10 档砍到 5 档，理由见下面注释），改一个字都会影响出图，
所以单独成文件，别和编排逻辑混在一起。

    from app.domain.prompts import style_hint, style_canon, STYLE_DEFAULT
"""

# ------------------------------------------- 画风（5 档，全部经过实拍筛选）
#
# 原来 10 档，实测之后砍到 5 档。核心发现：
#   **生图守得住的画风，进 i2v 会被按「训练数据密度」重画一遍。**
#   3D 动画密度极高 → 几乎 100% 保住；日式通用动画保住但细节（水彩质感、镜头光斑）被丢；
#   像素/黑白/蜡笔这类脸不可辨的，多镜头里「同一个人」直接崩。
#   实测「吉卜力 / 新海诚 / 治愈淡彩」三档进 i2v 后塌成同一种日式动画 ——
#   用户选了不同风格却看到一样的片子，这比画风漂移更伤信任，所以合并成一档。
#
# 每一档都写成「笔触锚 + 场景锚」两段：
#   - 笔触锚：画风质感。i2v 按训练密度保留，密度低的会被抹平。
#   - 场景锚：该风格该出现的景物。**这个抹不掉** ——
#     笔触被抹平之后，真正把两个风格拉开差异的是它，不是线条粗细。
# 所以改风格时两段一起改，删掉后半段会让档位在视频阶段互相撞脸。
STYLE_HINTS = {
    "日系动画": (
        "Japanese anime style, clean soft linework, gentle hand-painted shading, warm natural "
        "light, a hint of backlit haze. Everyday scenery: fields, old wooden houses, cats, "
        "summer foliage, quiet streets."
    ),
    "3D卡通": (
        "Pixar Disney style 3D animation, soft rounded forms, subsurface skin shading, "
        "gentle warm rim light, big expressive eyes. Cozy interiors, wooden furniture, "
        "childhood objects, warm lamp glow."
    ),
    "绘本手绘": (
        "Children's picture book illustration, colored pencil and soft gouache, visible paper "
        "grain, warm storybook palette, simple clean shapes. Pages, window sills, letters, "
        "small everyday objects."
    ),
}

STYLE_DEFAULT = "日系动画"

# 「日系动画」底下的两个光影包 —— 画风相同，差的是光和氛围。
# 为什么不做成两个独立风格档：实测这两者进 i2v 之后会被抹成同一种画风，
# 只有光线留得住。做成两个档会让用户以为选了不同的画风，其实笔触一样；
# 做成同一档下的光影选项，既保住了区分度，又不会给错承诺。
# 名字里的「暖光 / 逆光」就是区分点，用户看名字就知道差别在哪。
LIGHT_PACKS = {
    "暖光日常": (
        "Soft warm indoor daylight, calm and even illumination, gentle window light "
        "spilling across the scene, quiet everyday atmosphere."
    ),
    "逆光青春": (
        "Strong backlight from a doorway or window behind the character, visible sun "
        "rays and lens flare, floating dust in the light, bright rim light on hair, "
        "youthful nostalgic mood."
    ),
}
LIGHT_DEFAULT = "暖光日常"

# 老风格名顺带记着它原来的光 —— 「吉卜力」是暖光，「新海诚」是逆光。
# 这样老作品重出时，光还能对上原来那部的调子。
LIGHT_ALIAS = {
    "吉卜力": "暖光日常", "治愈淡彩": "暖光日常", "大鱼海棠": "暖光日常",
    "新海诚": "逆光青春", "少女漫画": "逆光青春", "油画厚涂": "逆光青春",
}

# 老作品里存着已下线的风格名（吉卜力 / 新海诚 / 像素风 …）。
# 不做这层映射，历史作品一打开就显示空白，重出更是直接 KeyError。
STYLE_ALIAS = {
    "吉卜力": "日系动画", "新海诚": "日系动画", "治愈淡彩": "日系动画",
    "少女漫画": "日系动画", "蜡笔小新": "日系动画", "像素风": "日系动画",
    "黑白漫画": "日系动画", "美漫硬朗": "日系动画", "国风水墨": "日系动画",
    "大鱼海棠": "日系动画", "国风淡彩": "日系动画",
    # 这两档试过、也出了样片，但没进最终菜单。留着映射，
    # 免得哪天真有作品写进这两个名字时打不开。
    "油画厚涂": "日系动画", "胶片电影感": "日系动画",
}


def style_canon(name: str) -> str:
    """把任意风格名归一成在线风格名。存库、显示、判断「换风格」都用它。"""
    key = str(name or "").strip()
    key = STYLE_ALIAS.get(key, key)
    return key if key in STYLE_HINTS else STYLE_DEFAULT


def light_canon(name: str) -> str:
    """把任意光影名归一成在线光影包名。认不出来的走默认（暖光日常）。"""
    key = str(name or "").strip()
    key = LIGHT_ALIAS.get(key, key)
    return key if key in LIGHT_PACKS else LIGHT_DEFAULT


def style_hint(name: str) -> str:
    """取画风提示词。已下线的老风格名自动落到在线档位，不会 KeyError。

    这里**不带光影包** —— 分镜是提前排好的，光写进 prompt 之后就改不动了：
    用户换光线，旧 prompt 里那段旧光还会盖住新光。光由出图时 _with_light 追加。
    """
    return STYLE_HINTS[style_canon(name)]


def _style_look(name: str) -> str:
    """画风提示词的**前半句**：只留画风，去掉后面的场景词。

    `style_hint` 每个风格都是两句：第一句是画风（线条/上色/光），第二句是场景
    （田野、木屋、猫 / 温馨室内 / 窗台信纸）。场景那句是给**镜头**用的，
    定妆图不能带 —— 它会和「纯色底」打架，模型索性把村景和猫一起画进来，
    而这张图是首帧的参考图，背景会一路带进成片（V2-96）。
    """
    hint = style_hint(name)
    first = hint.split(". ")[0].strip().rstrip(".")
    return (first + ".") if first and first != hint.strip().rstrip(".") else hint


def _with_light(text: str, style: str, light: str) -> str:
    """把光影包挂到 prompt 末尾。只对「日系动画」生效。

    先删掉 text 里已有的光（可能是上一版分镜留下的），再加新的 ——
    这样重复调用不会越拼越长，换光时也能真的换掉。
    3D 卡通和绘本手绘有自己的打光方式，硬塞逆光会把它们的质感打坏，直接跳过。
    """
    if style_canon(style) != STYLE_DEFAULT:
        return text
    for pack in LIGHT_PACKS.values():
        if pack in text:
            text = text.replace(pack, " ")
    return f"{text.strip()} {LIGHT_PACKS[light_canon(light)]}".strip()

# ------------------------------------------- 素材忠实度：不让模型凭空加戏
# 万相 i2v 没有"运动幅度"这类参数，能压住幻觉的只有三处：
#   ① prompt_extend 关掉（否则会先让大模型把提示词扩写一遍，凭空多出人和物）
#   ② negative_prompt 明确排除"新增人物/物体/换场景/切镜"
#   ③ prompt 里把运动范围写死成"只允许这些已有元素微动"
FIDELITY_PRESETS = {
    "strict": {
        "prompt_extend": False,
        "suffix": "strict",
        "negative_prompt": (
            "新增人物, 多余的人, 出现新的人, 新物体, 添加道具, 变换场景, 切换镜头, 分镜, "
            "画面跳变, 人物变形, 脸部扭曲, 五官崩坏, 肢体错位, 多余手指, 画风突变, 卡通化, "
            "夸张动作, 大幅运镜, 文字, 字幕, 水印, 低质量, 模糊, 与原图不一致, "
            "extra person, new object, added props, scene change, camera cut, new shot, "
            "morphing face, distorted limbs, inconsistent composition, text, watermark, low quality"
        ),
    },
    # 首帧串接用：上一段的最后一帧当这一段的开头。
    # 与 strict 的区别 —— 故事要往前走，所以不禁止"出现新东西"，
    # 但仍必须锁住画风、锁住人，否则连起来就是十几秒的走样。
    "continue": {
        "prompt_extend": False,
        "suffix": "continue",
        "negative_prompt": (
            "文字, 字幕, 水印, 画面跳变, 人物变形, 脸部扭曲, 五官崩坏, 肢体错位, 多余手指, "
            "画风突变, 变成真人, 变成照片, 换人, 换脸, 换发型, 换衣服, 改变服装颜色, "
            "低质量, 模糊, 镜头切换, "
            "text, subtitle, watermark, style change, photorealistic, morphing face, "
            "distorted limbs, extra fingers, different person, different face, "
            "changed hairstyle, changed outfit, low quality, blurry"
        ),
    },
    "free": {"prompt_extend": True, "suffix": "", "negative_prompt": ""},
}

# 严格模式下追加到 prompt 末尾的"紧箍咒"
STRICT_MOTION_SUFFIX = (
    " Keep the composition, framing, subjects, colors and lighting exactly as in the "
    "first frame. ONLY subtle natural motion is allowed: gentle wind in hair or leaves, "
    "slowly drifting clouds, soft light shimmer, tiny water ripples, breathing, or a very "
    "slow camera drift. Do NOT introduce any new person, animal, object, text or scene. "
    "Do not change the layout or add anything that is not already visible. "
    "Single continuous shot, no cuts."
)

# 串接模式：允许故事推进，但必须和上一帧是同一个世界、同一个人
CONTINUE_SUFFIX = (
    " This is a continuation of the previous shot in the same animated film. Keep the same "
    "art style, the same character design, the same color palette and the same world. "
    "The motion starts exactly from the first frame and moves forward naturally within one "
    "continuous shot. Do not add subtitles, on-screen text or watermarks. "
    "Do not switch to photorealistic live action. No cuts."
)

_SUFFIXES = {"strict": STRICT_MOTION_SUFFIX, "continue": CONTINUE_SUFFIX}

