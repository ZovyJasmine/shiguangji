# -*- coding: utf-8 -*-
"""
文本模型客户端：编剧 agent / 看图写运镜
======================================
以前这两个函数写在 server.py 里，和路由、提示词混在一起。它们只做「发请求 + 取文本」，
属于客户端，所以搬到这里。**统一走 app/clients/dashscope.py**（拼头、超时、错误分类只一份）。

坑（务必保留）：两个模型都是推理模型，**必须显式 enable_thinking=False**。
不关思考，分镜这种长 JSON 会被思考吃掉 token，接口照样 200 但 content 是空串 ——
用户看到的是「分镜里一个人也没有」（见 V2-5x）。
"""
import json
import re

from app.clients import dashscope as ds
from app.config import CFG


def llm_chat(prompt: str, system: str, max_tokens: int = 4000) -> str:
    """调用编剧 agent 的对话模型。

    通道 A：OpenAI 兼容模式（标准百炼 Key）；
    通道 B：Anthropic 兼容端点（本机 sk-ws-* 应用 Key 只认这个端点时兜底）。

    **必须显式关掉「思考」**（`enable_thinking=False`）。
    CFG["LLM_MODEL"] 是推理模型，默认先想再答：分镜这种长 JSON 的任务，
    思考动辄吃掉几千 token，`max_tokens` 一到就把回答挤没了 ——
    接口照样返回 200，但 `content` 是空字符串。
    空字符串一路退化成「模型没有输出 JSON」，用户看到的是
    分镜里一个人也没有、一处场景也没有（V2-5x）。
    """
    # 通道 A：compatible-mode
    try:
        r = ds.post(
            "/compatible-mode/v1/chat/completions",
            {
                "model": CFG["LLM_MODEL"],
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.8,
                "max_tokens": max_tokens,
                "enable_thinking": False,
            },
            timeout=120,
        )
        if r.status_code == 200:
            msg = r.json()["choices"][0]["message"]
            txt = msg.get("content") or ""
            if isinstance(txt, list):          # 少数版本返回分块内容
                txt = "".join(b.get("text", "") for b in txt if isinstance(b, dict))
            if txt.strip():
                return txt
            # 空内容当成失败，下面换通道/重试；别把空串当答案往下传
            last_err = "compatible-mode 返回空内容（思考把 token 吃光了）"
        else:
            last_err = f"compatible-mode HTTP {r.status_code}: {r.text[:300]}"
    except Exception as e:
        last_err = f"compatible-mode 异常: {e}"

    # 通道 B：Anthropic 兼容端点（Claude Code 同款，本机 Key 实测可用）
    try:
        r = ds.post(
            "/apps/anthropic/v1/messages",
            {
                "model": CFG["LLM_MODEL"],
                "max_tokens": max_tokens,
                "system": system,
                "messages": [{"role": "user", "content": prompt}],
            },
            timeout=120,
            auth="anthropic",
        )
        if r.status_code == 200:
            blocks = r.json().get("content", [])
            return "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        last_err += f" | anthropic HTTP {r.status_code}: {r.text[:300]}"
    except Exception as e:
        last_err += f" | anthropic 异常: {e}"
    raise RuntimeError(f"LLM 调用失败：{last_err}")


def extract_json(text: str) -> dict:
    """从模型输出里抠出 JSON（容错：代码块包裹 / 前后废话）。"""
    m = re.search(r"\{[\s\S]*\}", text)
    if not m:
        raise ValueError("模型没有输出 JSON")
    return json.loads(m.group(0))


def vlm_json(image_data_url: str, instruction: str, max_tokens: int = 1000) -> dict:
    """视觉模型看图 → 结构化 JSON（用来"按照片实际内容"写运镜，而不是靠日记想象）。"""
    r = ds.post(
        "/compatible-mode/v1/chat/completions",
        {
            "model": CFG["VLM_MODEL"],
            "max_tokens": max_tokens,
            # 同一个坑：视觉模型也是推理模型，不关思考会把回答挤成空串
            "enable_thinking": False,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": image_data_url}},
                    {"type": "text", "text": instruction},
                ],
            }],
        },
        timeout=120,
    )
    if r.status_code != 200:
        raise RuntimeError(f"视觉模型({CFG['VLM_MODEL']}) HTTP {r.status_code}: {r.text[:300]}")
    msg = r.json()["choices"][0]["message"]
    txt = msg.get("content") or ""
    if isinstance(txt, list):      # 少数版本返回分块内容
        txt = "".join(b.get("text", "") for b in txt if isinstance(b, dict))
    return extract_json(txt)


