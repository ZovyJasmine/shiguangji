# -*- coding: utf-8 -*-
"""
看图写运镜：让「一张照片」动得像那张照片
========================================
这道工序的全部意义是**不许模型加戏**：照片里没有的人、动物、物体、场景一律不出现。
所以先让视觉模型把「看得到什么 / 用户想要但画面里没有」列出来，再据此写英文运镜句，
把「没有的东西」当反向提示词传给图生视频 —— 这是「按原样微动」能做到的根本原因。

    from app.domain.photo import photo_plan
    plan = photo_plan("/media/uploads/x.jpg", hint="海边的傍晚")
    plan["prompt"], plan["absent"], plan["visible"], plan["caption"]
"""
import re

from app.clients.llm import vlm_json
from app.infra.images import image_to_data_url


def photo_plan(image: str, hint: str = "") -> dict:
    """看图写运镜的内核（接口和队列共用）。失败直接抛异常，由调用方决定怎么办。"""
    img = image_to_data_url(image)
    instruction = (
        "你在为一支「让照片动起来」的竖屏短视频写运镜提示词。"
        "必须严格按这张照片的真实内容写，不许出现照片里没有的人、动物、物体或场景。\n"
        f"用户想表达：{hint or '（未指定，按画面本身来）'}\n"
        "只输出一个 JSON 对象，不要解释：\n"
        '{"visible": ["照片里确实看得到的元素，3-6 个中文短语"],'
        ' "absent": ["用户想表达但照片里没有的东西，没有就给空数组"],'
        ' "prompt": "English prompt for image-to-video, written entirely in English (no Chinese words). Describe ONLY the visible elements '
        'doing subtle natural motion (wind, light shimmer, clouds, water ripples, breathing, '
        'very slow camera drift). No new subjects, no scene change, no cuts, no text.",'
        ' "caption": "一句不超过 12 字的中文字幕，沿用用户给的字幕，别另编剧情"}'
    )
    plan = vlm_json(img, instruction)

    def _list(v):
        if isinstance(v, str):
            v = [x for x in re.split(r"[、,，;；]", v) if x.strip()]
        return [str(x).strip() for x in (v or []) if str(x).strip()]

    return {
        "prompt": str(plan.get("prompt") or "").strip(),
        "visible": _list(plan.get("visible")),
        "absent": _list(plan.get("absent")),
        "caption": str(plan.get("caption") or "").strip(),
    }
