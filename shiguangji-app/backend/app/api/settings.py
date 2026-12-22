# -*- coding: utf-8 -*-
"""
设置接口（首页「设置」面板的后端）
==================================
把 `backend/.env` 里那几行搬到页面上，省得为了换个 Key 去翻文件、改完还要重启。

- `GET  /api/settings` 读当前配置。**Key 只回掩码**，原文永远不出服务端。
- `POST /api/settings` 改 Key / 模型名：先校验，再写回 `.env`，最后立即生效。

只有**主人**能用（分享码进来的人不行）：这里能换 Key，等于能把账挂到别人头上。
写盘与热更新在 `app/config.py`（`save_env` / `apply_runtime`），这里只管校验与组装。

改完怎么确认真的通了：前端会顺手打一次 `GET /api/check`（分别探对话与视频两路鉴权）。
"""
import re

from fastapi import APIRouter, HTTPException, Request

from app.config import CFG, API_KEY, apply_runtime, mask_key, save_env

router = APIRouter()

# 面板上能改的模型项：(键, 中文名, 一句说明)
MODEL_FIELDS = (
    ("LLM_MODEL", "编剧模型", "日记 → 分镜脚本（对话模型）"),
    ("VLM_MODEL", "看图模型", "给照片写运镜（视觉模型）"),
    ("T2V_MODEL", "文生视频", "纯文字生成片段"),
    ("I2V_MODEL", "图生视频", "照片动起来走这一条"),
    ("T2I_MODEL_SHEET", "定妆图模型", "只吃文字，画风要正"),
    ("T2I_MODEL_FRAME", "首帧图模型", "要认参考图、能重新构图"),
    ("T2I_MODEL", "兜底生图模型", "上面两个不可用时退到它"),
)

_MODEL_KEYS = tuple(k for k, _, _ in MODEL_FIELDS)
_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-]{7,199}$")
_MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:\-]{0,63}$")


def _is_owner(request: Request) -> bool:
    code = str(CFG.get("ACCESS_CODE") or "")
    return (not code) or request.cookies.get("sgj_auth") == code


def _need_owner(request: Request) -> None:
    if not _is_owner(request):
        raise HTTPException(403, "只有这台电脑的主人能改配置")


def _payload() -> dict:
    return {
        "ok": True,
        "key": {
            "masked": mask_key(API_KEY),
            "ready": bool(API_KEY),
            "source": CFG.get("_KEY_SOURCE", "未配置"),
        },
        "models": {k: CFG.get(k, "") for k in _MODEL_KEYS},
        "fields": [{"key": k, "label": lb, "hint": h} for k, lb, h in MODEL_FIELDS],
    }


@router.get("/api/settings")
def get_settings(request: Request):
    _need_owner(request)
    return _payload()


@router.post("/api/settings")
async def save_settings(request: Request):
    """改 Key 与模型名。

    `api_key` 留空 = 不改这一项（面板上就不回显原文，空着代表「保持原样」）。
    模型名同理：只更新传上来的键。
    """
    _need_owner(request)
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(400, "请求体不是合法 JSON")
    if not isinstance(body, dict):
        raise HTTPException(400, "请求体格式不对")

    updates: dict = {}

    raw_key = str(body.get("api_key") or "").strip()
    if raw_key:
        if not _KEY_RE.match(raw_key):
            raise HTTPException(400, "Key 格式不像百炼的：只允许字母、数字和 . _ -，长度 8 位以上")
        updates["DASHSCOPE_API_KEY"] = raw_key

    models = body.get("models") or {}
    if not isinstance(models, dict):
        raise HTTPException(400, "models 应该是对象")
    for k, v in models.items():
        if k not in _MODEL_KEYS:
            continue                      # 不认识的键直接忽略，别写进 .env 造成误解
        name = str(v or "").strip()
        if not name:
            raise HTTPException(400, f"{k} 不能留空")
        if not _MODEL_RE.match(name):
            raise HTTPException(400, f"{k} 的模型名不合法：只允许字母、数字和 . _ - :")
        if name != CFG.get(k):
            updates[k] = name

    if not updates:
        return dict(_payload(), changed=False, note="没有改动")

    try:
        save_env(updates)
    except Exception as e:
        raise HTTPException(500, f"写 backend/.env 失败：{e}")
    apply_runtime(updates)

    return dict(_payload(), changed=True, changed_keys=sorted(updates.keys()),
                note="已保存，立即生效")
