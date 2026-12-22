# -*- coding: utf-8 -*-
"""
拾光机 · 配置与路径（全项目唯一一份）
=====================================
以前这些写在 `server.py` 顶部：路径常量、`.env` 默认值、读 Key 的兜底逻辑。
路由、编排、探针脚本都要用，于是谁都能改、谁也不知道改的是哪一份。

这里只做两件事：**算出目录**、**读出配置**。不含任何业务判断。

    from app.config import CFG, API_KEY, BASE, MEDIA_DIR
"""
import json
import secrets
import sys
from pathlib import Path

# ---------------------------------------------------------------- 目录
BACKEND_DIR = Path(__file__).resolve().parent.parent      # backend/
APP_DIR = BACKEND_DIR.parent                             # shiguangji-app/
MEDIA_DIR = APP_DIR / "media"                            # 生成的视频/图/音频
UPLOAD_DIR = MEDIA_DIR / "uploads"                       # 用户上传的照片
TRASH_DIR = APP_DIR / ".trash-media"                     # 媒体回收站（在 media 外，不给静态服务暴露）

# ---------------------------------------------------------------- 默认配置
DEFAULTS = {
    "DASHSCOPE_API_KEY": "",
    "LLM_MODEL": "deepseek-v4-flash-0731",
    "VLM_MODEL": "qwen3-vl-plus",            # 看图写运镜的视觉模型（实测可用）
    "T2V_MODEL": "wan2.5-t2v-preview",
    "I2V_MODEL": "wan2.6-i2v-flash",
    # 生图模型。**按用途分两条**，别合成一个：定妆图是纯文字出图，首帧图要拿定妆图当参考，
    # 两个模型各有一处对方做不到的能力（详见 server.py 的 _t2i_chain 注释）。
    # 2026-12-01 实测这把 Key：wan2.7-image / wan2.7-image-pro 报 403 Unpurchased（未开通）。
    "T2I_MODEL_SHEET": "wan2.6-t2i",         # 定妆图：唯一「说日系就真给赛璐璐」的
    "T2I_MODEL_FRAME": "wan2.6-image",       # 每镜首帧：吃参考图且会按镜头重新构图
    "T2I_MODEL": "qwen-image-2.0",           # 通用兜底：纯文字/带图两条路都收
    "SEG_CONCURRENCY": "6",                  # 同时跑几段；撞 429 就调到 4
    "PORT": "8000",
    "ACCESS_CODE": "",                       # 首次运行生成独立口令，仅保存本机
    "LAN_SHARE": "1",                        # 1 = 允许局域网访问（0 = 只允许本机）
    "HTTPS": "1",                            # 1 = 另开一条 https（8443）给手机录音用
    "HTTPS_PORT": "8443",                    # https 专用端口，http 8000 不受影响
}


def load_env() -> dict:
    """极简 .env 解析（不引额外依赖）+ 本机 Claude 配置兜底。"""
    cfg = dict(DEFAULTS)
    env_file = BACKEND_DIR / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if k in cfg and v:
                cfg[k] = v
    # 新机器首次启动时生成口令并写到本机配置，避免所有部署共用一个固定密码。
    if not cfg["ACCESS_CODE"]:
        cfg["ACCESS_CODE"] = secrets.token_urlsafe(12)
        with env_file.open("a", encoding="utf-8") as f:
            f.write(f"\nACCESS_CODE={cfg['ACCESS_CODE']}\n")
    # 兜底：沿用本机 Claude Code 里配置的百炼 Key（用户已授权的同一把钥匙）
    if not cfg["DASHSCOPE_API_KEY"]:
        try:
            sj = Path.home() / ".claude" / "settings.json"
            data = json.loads(sj.read_text(encoding="utf-8"))
            token = data.get("env", {}).get("ANTHROPIC_AUTH_TOKEN", "")
            if token:
                cfg["DASHSCOPE_API_KEY"] = token
                cfg["_KEY_SOURCE"] = "本机 Claude 配置（~/.claude/settings.json）"
        except Exception:
            pass
    cfg.setdefault("_KEY_SOURCE", ".env" if cfg["DASHSCOPE_API_KEY"] else "未配置")
    return cfg


# 全项目共用这一份 dict（测试会直接改 CFG["T2I_MODEL"] 模拟配错，必须是同一个对象）
CFG = load_env()
API_KEY = CFG["DASHSCOPE_API_KEY"]
BASE = "https://dashscope.aliyuncs.com"


# ---------------------------------------------------------------- 改配置（首页「设置」面板用）
def mask_key(key: str) -> str:
    """只留前 6 位和后 4 位：`sk-abc…wxyz`。空 Key 回空串。

    面板要能让人认出「这是我那一把」，但不能把 Key 原文吐回浏览器 ——
    局域网里谁都能打开这个页面，回显一次就等于泄露一次。
    """
    k = (key or "").strip()
    if not k:
        return ""
    if len(k) <= 12:
        return k[:3] + "****"
    return f"{k[:6]}…{k[-4:]}"


def save_env(updates: dict) -> None:
    """把改动写回 `backend/.env`。

    只动传进来的键：已有的**就地替换值**，没有的追加到末尾。
    注释、空行、顺序一律保持原样 —— 这个文件是给人读的，
    别让面板把它揉成一坨（那才是之后没人敢改它的开始）。
    """
    path = BACKEND_DIR / ".env"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    todo = {str(k): str(v) for k, v in updates.items() if v is not None}
    for i, line in enumerate(lines):
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k = s.split("=", 1)[0].strip()
        if k in todo:
            lines[i] = f"{k}={todo.pop(k)}"
    for k, v in todo.items():
        lines.append(f"{k}={v}")
    path.write_text("\n".join(lines).rstrip("\n") + "\n", encoding="utf-8")


def apply_runtime(updates: dict) -> None:
    """改完立刻生效，不用重启服务。

    ⚠️ 坑：`from app.config import API_KEY` 在各模块里拿到的是**一份字符串副本**
    （dashscope / segments / sheets / queue 都有）。只改 CFG 的话，那些模块里的
    还是旧 Key，非要重启才认新的 —— 面板上「保存成功」却发不出去请求，最难查。
    所以这里把「还等于旧值的那些模块变量」一起换掉。
    """
    global API_KEY
    old = API_KEY
    for k, v in updates.items():
        if k in DEFAULTS:
            CFG[k] = v
    API_KEY = CFG["DASHSCOPE_API_KEY"]
    CFG["_KEY_SOURCE"] = ".env" if API_KEY else "未配置"
    if API_KEY != old:
        for mod in list(sys.modules.values()):
            try:
                if getattr(mod, "API_KEY", None) == old:
                    mod.API_KEY = API_KEY
            except Exception:
                pass
