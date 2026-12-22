# -*- coding: utf-8 -*-
"""
拾光机 · 后端服务
=================
把「日记 → 分镜 → 动画短视频」接入真实大模型 API（阿里云百炼）：

  ① POST /api/storyboard  编剧 agent：日记+心情+风格 → 分镜脚本 JSON（LLM）
  ② POST /api/video/t2v   文生视频：一段英文 prompt → 万相异步任务
  ③ POST /api/video/i2v   图生视频：一张剧照 + prompt → 万相异步任务（照片路线预留）
  ④ GET  /api/video/task/{task_id}  轮询任务状态，成功后自动下载 MP4 到本地
  ⑤ GET  /api/health      服务与 API Key 状态
  ⑥ GET  /api/check       探测 Key 对「对话 / 视频」两类接口的可用性

运行：
  cd shiguangji-app/backend
  pip install -r requirements.txt
  python server.py          # 打开 http://127.0.0.1:8000

配置（backend/.env）：
  DASHSCOPE_API_KEY=sk-xxxx        # 百炼 API Key（不填则自动尝试读取本机 Claude 配置）
  LLM_MODEL=deepseek-v4-flash-0731 # 编剧 agent 用的对话模型
  T2V_MODEL=wan2.5-t2v-preview     # 文生视频模型
  I2V_MODEL=wan2.6-i2v-flash       # 图生视频模型
"""
import base64
import json
import os
import re
import secrets
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Union

import requests
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import db          # 本地数据层（SQLite），见 backend/db.py
import media       # 媒体层：内容寻址 + 引用回收，见 backend/media.py
import jobq        # 出片队列：单 worker 串行 + 单段自动重试，见 backend/jobq.py
import make_cert   # 自签证书：给局域网 https 用（手机录音需要安全上下文）

# ---------------------------------------------------------------- 路径与配置
# 目录、.env 读取、Key 兜底都收在 app/config.py —— 全项目只此一份。
# 这里只把名字接过来（老的调用点还写 server.CFG / server.MEDIA_DIR，不动它们）。
from app.config import (          # noqa: E402
    API_KEY, APP_DIR, BACKEND_DIR, BASE, CFG, MEDIA_DIR, TRASH_DIR, UPLOAD_DIR,
    load_env,
)
from app.clients import dashscope as ds    # 唯一的 HTTP 客户端（拼头/发请求/错误分类）

MEDIA_DIR.mkdir(exist_ok=True)
UPLOAD_DIR.mkdir(exist_ok=True)
media.ensure_dirs()

from app.clients.llm import extract_json, llm_chat, vlm_json
from app.domain.prompts import (CONTINUE_SUFFIX, FIDELITY_PRESETS, LIGHT_ALIAS,
                                LIGHT_DEFAULT, LIGHT_PACKS, STRICT_MOTION_SUFFIX,
                                STYLE_ALIAS, STYLE_DEFAULT, STYLE_HINTS, _SUFFIXES,
                                _style_look, _with_light, light_canon, style_canon,
                                style_hint)
from app.domain.cast import (MAX_CAST, SCENE_HEAD, ANCHOR_HEAD, _cast_anchor, _cast_of,
                             _character_of, _characters_of, _drop_place_bits, _scene_of,
                             _scenes_of, _shot_prompt_core, _strip_anchor, _with_anchor,
                             _with_scene)

# ---------------------------------------------------------------- HTTP 基础
def _headers(async_mode: bool = False) -> dict:
    """鉴权头。实现只有一份：app/clients/dashscope.py。"""
    return ds.headers(API_KEY, async_mode)


# 图片 → 模型可用的 data URL、/media 路径校验：都在 app/infra/images.py。
# 路由和走查照旧写 image_to_data_url / _local_media（后者是本地名，见下方别名）。
from app.infra.images import (IMG_MIME, MAX_IMG_BYTES, image_to_data_url,   # noqa: F401
                              local_media, normalize_image)
# 老代码里叫 _local_media（带下划线），保留别名，免得回调点全改一遍
_local_media = local_media


# ---------------------------------------------------------------- 应用
app = FastAPI(title="拾光机 API", version="0.6")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
)


class StoryboardReq(BaseModel):
    blocks: list = Field(default_factory=list,
                         description="有序块序列；照片插在哪，成片里就落在哪")
    diary: str = Field("", description="兼容老调用：只给纯文本时按单段日记处理")
    mood: str = "治愈"
    style: str = "日系动画"
    light: str = ""      # 光影包：暖光日常 / 逆光青春（只对日系动画生效）
    duration: int = 15   # 漫画段的时长预算，**不含照片段**（照片会让成片变长）
    # 用户已经定下的人物 / 场景（上一轮改过、或从库里挑的）。
    # 重新排分镜时带上来，编剧沿用它们，而不是重新编一批人。
    characters: list = Field(default_factory=list)
    scenes: list = Field(default_factory=list)


class T2VReq(BaseModel):
    prompt: str
    seconds: int = 5
    size: str = "720*1280"   # 9:16 竖版；横版传 1280*720


class I2VReq(BaseModel):
    prompt: str
    image: str = Field(..., description="照片地址：/media/uploads/xxx.jpg、公网 URL 或 data:image/...;base64,...")
    seconds: int = 4             # 2-15 秒；时长越长越容易"加戏"，严格模式建议 3-5
    resolution: str = "720P"     # 720P / 1080P（wan2.6-i2v-flash 支持）
    fidelity: str = "strict"     # strict = 只用照片里有的东西微动；free = 允许模型自由创作
    negative_prompt: str = ""    # 追加的反向提示词（会拼在预设后面）
    dry_run: bool = False        # True = 只回请求体，不真的下单（免费自测用）


class PhotoPlanReq(BaseModel):
    image: str
    hint: str = ""               # 这镜要表达的情绪/字幕，用来写 caption
    fidelity: str = "strict"


@app.get("/api/health")
def health():
    return {
        "ok": True,
        "key_ready": bool(API_KEY),
        "key_source": CFG.get("_KEY_SOURCE", "未配置"),
        "llm_model": CFG["LLM_MODEL"],
        "t2v_model": CFG["T2V_MODEL"],
        "i2v_model": CFG["I2V_MODEL"],
        # 生图模型也报一下：定妆图出不来时，第一件事就是核对它有没有权限
        "t2i_sheet": CFG["T2I_MODEL_SHEET"],
        "t2i_frame": CFG["T2I_MODEL_FRAME"],
    }


@app.get("/api/check")
def check():
    """探测当前 Key 分别对「对话 / 视频生成」是否可用。"""
    result = {"chat": "unknown", "video": "unknown", "detail": ""}
    # 对话：发一条 1 token 的小请求
    try:
        txt = llm_chat("回复两个字：正常", "你是拾光机的编剧。", max_tokens=600)
        result["chat"] = "ok" if txt else "empty"
    except Exception as e:
        result["chat"] = "fail"
        result["detail"] = str(e)[:300]
    # 视频：故意发一个缺字段请求 —— 401/403 说明 Key 没权限，400/422 说明鉴权通过（只是参数错）
    if API_KEY:
        try:
            r = ds.post("/api/v1/services/aigc/video-generation/video-synthesis",
                        {"model": CFG["T2V_MODEL"], "input": {}},
                        timeout=30, async_mode=True)
            if r.status_code in (401, 403):
                result["video"] = "no-auth"
            elif r.status_code in (400, 422, 200):
                result["video"] = "auth-ok"
            else:
                result["video"] = f"http-{r.status_code}"
        except Exception as e:
            result["video"] = "fail"
            result["detail"] += f" | video probe: {e}"
    else:
        result["video"] = "no-key"
    return result


# ------------------------------------------- 分镜：时间轴由块序定，LLM 只写内容
# v1.4 起「动起来」的成片是一条视频：漫画段 + 照片段拼在一起。
# 于是「第几镜用哪张照片」不能交给大模型去猜 —— 它数不清照片、也会漏。
# 分工改成：
#   系统：按日记块序切出确定的时间轴（文字段 + 照片段，顺序绝对正确）
#   LLM ：只负责每一段「画面描述 / 英文 prompt / 中文字幕」怎么写
# LLM 挂了也不影响位置，只是文案变朴素（退回日记原句）。

SENT_SPLIT = re.compile(r"(?<=[。！？!?…；;])")
MAX_SEGMENTS = 6          # 一段 5 秒，6 段 = 30 秒漫画预算

# 同时跑几段。12 段时 6 路正好两批（约 13 分钟），是速度和限流的平衡点；
# 撞 429 就把 .env 里的 SEG_CONCURRENCY 调到 4（三批，约 20 分钟）。
try:
    SEG_CONCURRENCY = max(1, min(8, int(str(CFG.get("SEG_CONCURRENCY") or 6).strip())))
except Exception:
    SEG_CONCURRENCY = 6


def _sentences(text: str) -> list[str]:
    out = []
    for para in str(text or "").split("\n"):
        para = para.strip()
        if not para:
            continue
        for seg in SENT_SPLIT.split(para):
            seg = seg.strip()
            if seg:
                out.append(seg)
    return out


def _flatten_blocks(blocks: list) -> list[tuple[str, dict | str]]:
    """块序列 → 事件流：文字按句拆开，照片是一个硬边界事件。"""
    events: list[tuple[str, dict | str]] = []
    for b in blocks or []:
        if not isinstance(b, dict):
            continue
        kind = b.get("type")
        if kind == "img" and b.get("src"):
            events.append(("p", {"src": b["src"], "name": b.get("name") or ""}))
        elif kind == "video" and b.get("src"):
            # 用户视频：占一个段位，整段拼进成片（2026-12-02 起与照片、文字同等待遇）
            events.append(("v", {"src": b["src"], "dur": float(b.get("dur") or 0),
                                 "name": b.get("name") or ""}))
        elif kind == "text":
            for s in _sentences(b.get("value") or ""):
                events.append(("s", s))
    return events


def _runs(events: list) -> list[dict]:
    """按照片切成若干「文字 runs」，照片自己占一个位置。"""
    runs: list[dict] = []
    cur: list[str] = []
    for kind, val in events:
        if kind in ("p", "v"):
            if cur:
                runs.append({"text": cur})
                cur = []
            runs.append({"photo" if kind == "p" else "video": val})
        else:
            cur.append(str(val))
    if cur:
        runs.append({"text": cur})
    return runs


def _allocate(runs: list[dict], target: int) -> dict[int, int]:
    """把 target 个漫画段按字数权重分给各个 run，每个 run 至少 1 段。"""
    idx = [i for i, r in enumerate(runs) if "text" in r]
    total = sum(len(runs[i]["text"]) for i in idx)
    if not idx or total == 0:
        return {}
    target = max(1, min(target, total))
    alloc = {i: max(1, round(len(runs[i]["text"]) / total * target)) for i in idx}
    while sum(alloc.values()) > target:
        cand = [k for k in alloc if alloc[k] > 1]
        if not cand:
            break
        k = max(cand, key=lambda k: alloc[k])
        alloc[k] -= 1
    while sum(alloc.values()) < target:
        k = max(alloc, key=lambda k: len(runs[k]["text"]) / alloc[k])
        alloc[k] += 1
    for k in list(alloc):
        alloc[k] = min(alloc[k], len(runs[k]["text"]))
    return alloc


def _chunk(seq: list, k: int) -> list[list]:
    n = len(seq)
    k = max(1, min(k, n))
    out, start = [], 0
    for i in range(k):
        end = start + (n - start) // (k - i)
        out.append(seq[start:end])
        start = end
    return [g for g in out if g]


def build_timeline(blocks: list, duration: int = 15) -> list[dict]:
    """日记块 → 确定的时间轴。照片位置不经过任何模型，所以不可能错位。"""
    runs = _runs(_flatten_blocks(blocks))
    target = max(1, min(MAX_SEGMENTS, int(round((duration or 15) / SEG_SEC)) or 1))
    alloc = _allocate(runs, target)

    segs: list[dict] = []
    for i, r in enumerate(runs):
        if "photo" in r:
            segs.append({"kind": "photo", "src": r["photo"]["src"],
                         "photoName": r["photo"]["name"], "text": ""})
        elif "video" in r:
            v = r["video"]
            segs.append({"kind": "video", "src": v["src"], "text": "",
                         "videoName": v.get("name") or "",
                         "dur": float(v.get("dur") or 0) or SEG_SEC})
        else:
            for group in _chunk(r["text"], alloc.get(i, 1)):
                segs.append({"kind": "comic", "src": "", "photoName": "",
                             "text": "".join(group)})

    t = 0.0
    for i, s in enumerate(segs):
        s["id"] = f"s{i + 1}"
        s["no"] = f"{i + 1:02d}"
        # 视频段按它自己的长度走；漫画/照片段仍是每段 5 秒
        d = float(s.get("dur") or SEG_SEC)
        s["dur"] = d
        s["time"] = f"{int(t)}-{int(t + d)}s"
        t += d
    return segs


def _fallback_caption(seg: dict) -> str:
    """模型没回来时的字幕：取这一段的第一句，太长就截断，别留半截标点。"""
    if seg["kind"] == "photo":
        return "实拍 · 那一刻"
    parts = SENT_SPLIT.split((seg.get("text") or "").strip())
    first = (parts[0] if parts else "").strip()
    if len(first) > 16:
        first = first[:14]
    return first.rstrip("。！？…；;，,、 　")


def _fallback_desc(seg: dict) -> str:
    if seg["kind"] == "photo":
        return "这一格是当时拍下的照片，让它自己轻轻动起来"
    return (seg.get("text") or "").strip()


def _role_name(i: int, n: int) -> str:
    if i == 0:
        return "开场"
    if i >= n - 1:
        return "收尾"
    return "推进"


# ------------------------------------------- 片内人物表 / 场景表：每段文字自己说了算
# 人物库已经下线：不再跨片子复用定妆图，也没有那张全局表。
# 现在的口径是**逐段判定** —— 编剧在分镜阶段给每一格单独标「这一格谁出场、在哪」，
# 因为「这一段写了什么」才是这一格画面的依据，不是整篇日记的世界设定。
#
# 服务端只剩一件事：把同一片里「同一个人的不同写法」并起来。
#   「妈妈」「妈」「我妈妈」→ 一个人；「厨房」「外婆家的厨房」→ 一个地方。
# 为什么必须并：不并就会出现 6 格 6 张脸、一间厨房画成三间屋子 ——
# 观众看到的是「换了演员、换了片场」，而不是同一部片子。
# 并出来的表是**片内**的，随作品快照存（work.assets），不进库、不跨片。
_PERSON_PREFIX = "p"
_PLACE_PREFIX = "loc"
_NAME_PREFIXES = ("我们家的", "我家的", "我们的", "我的", "我家", "我们", "我")


def _norm_name(s: str) -> str:
    """名字归一：去括号注释、空白、标点。只用来判断「是不是同一个人」。"""
    t = str(s or "").strip().lower()
    t = re.sub(r"[（(][^)）]*[)）]", "", t)
    t = re.sub(r"[\s··,，。.、:：;；'\"“”‘’!！?？\-—]+", "", t)
    return t


def _merge_key(name: str) -> str:
    """归并键。键相同 = 同一个人/同一个地方（只在这一次分镜里生效）。

    处理日记里最常见的三种写法：
      「我妈妈」/「我家厨房」   → 去掉「我／我家的」前缀
      「外婆家的厨房」         → 去掉「XX家的」
      「妈妈」「爸爸」         → 叠字压成一个字，和「妈」「爸」并到一起
    名字改得差别很大（「外婆」vs「奶奶」）不会被强行合并 —— 那是两个地方/两个人。
    """
    t = _norm_name(name)
    if not t:
        return ""
    for pre in _NAME_PREFIXES:
        if t.startswith(pre) and len(t) > len(pre):
            t = t[len(pre):]
            break
    t = re.sub(r"^.{1,4}家的", "", t) or t
    if len(t) > 1 and t.endswith("家"):
        t = t[:-1]
    if len(t) >= 2 and len(set(t)) == 1:
        t = t[0]
    return t


def _next_id(prefix: str, rows: list) -> str:
    """片内自增 id。避开用户改过的老 id，别撞。"""
    used = {str(r.get("id") or "") for r in rows}
    n = len(rows) + 1
    while f"{prefix}{n}" in used:
        n += 1
    return f"{prefix}{n}"


def _seed_rows(given: list | None, prefix: str, fields: tuple) -> tuple[list, dict]:
    """把前端带上来的表当底子（用户改过的名字/外形/定妆图都在这儿），建归并索引。

    别名（aka）也要进索引：上一轮用户把两个人并过一次，这次模型又写成「妈」，
    得能命中同一个 id，而不是重新建一个。
    """
    rows: list[dict] = []
    index: dict[str, dict] = {}
    for it in (given or []):
        if not isinstance(it, dict):
            continue
        name = str(it.get("name") or "").strip()
        key = _merge_key(name)
        if not key or key in index:
            continue
        row = {"id": str(it.get("id") or "") or _next_id(prefix, rows), "name": name,
               "aka": [str(a) for a in (it.get("aka") or []) if str(a).strip()]}
        for f in fields:
            row[f] = str(it.get(f) or "").strip()
        rows.append(row)
        index[key] = row
        for a in list(row["aka"]):
            k2 = _merge_key(a)
            if k2 and k2 not in index:
                index[k2] = row
    return rows, index


def _merge_people(shots: list, given: list | None = None) -> tuple[list, dict]:
    """逐段写的出场人物 → 一份片内人物表。

    返回 (人物表, {归并键: 人物})。顺序 = 用户带来的在前 + 新出现的按出场先后，
    所以「主角」通常就是第一个（老接口的 character 字段取它）。
    """
    people, index = _seed_rows(given, _PERSON_PREFIX,
                              ("gender", "role", "note", "look", "sheet"))
    # 前端带上来的（= 用户定过 / 上一轮的）不能再被模型改写：
    # 他可能刚把「女主，负责拍照」改成「女主，晕车」—— 模型这一版写得更长，
    # 按「取最长」就会把用户那句话盖掉。用户的东西只补空，不覆盖。
    user_fixed = {id(r) for r in people}
    for s in shots or []:
        for item in (s.get("_cast_raw") or []):
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            key = _merge_key(name)
            if not key:
                continue
            hit = index.get(key)
            if not hit:
                hit = {"id": _next_id(_PERSON_PREFIX, people), "name": name, "aka": [],
                       "gender": "", "role": "", "note": "", "look": "", "sheet": ""}
                people.append(hit)
                index[key] = hit
            elif name and name != hit["name"] and name not in hit["aka"]:
                hit["aka"].append(name)
            for f in ("gender", "role"):
                v = str(item.get(f) or "").strip()
                if v and not hit.get(f):
                    hit[f] = v
            # 外形和中文简介都取**最长**的那一条：同一个人在不同段落里，
            # 写到的那句长短不一，长的那句信息更多（画定妆图更准、简介更像话）。
            # 用户改过的（given）已经占了位置，模型这句不会盖掉。
            for f in ("look", "note"):
                v = str(item.get(f) or "").strip()
                if not v:
                    continue
                if id(hit) in user_fixed:
                    if not str(hit.get(f) or "").strip():
                        hit[f] = v
                elif len(v) > len(str(hit.get(f) or "")):
                    hit[f] = v
    return people, index


def _merge_places(shots: list, given: list | None = None) -> tuple[list, dict]:
    """同上，场景版。场景锚同样取最长的那句（信息多的那句更稳）。"""
    places, index = _seed_rows(given, _PLACE_PREFIX, ("desc", "anchor"))
    user_fixed = {id(r) for r in places}
    for s in shots or []:
        raw = s.get("_scene_raw") or {}
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or "").strip()
        key = _merge_key(name)
        if not key:
            continue
        hit = index.get(key)
        if not hit:
            hit = {"id": _next_id(_PLACE_PREFIX, places), "name": name, "aka": [],
                   "desc": "", "anchor": ""}
            places.append(hit)
            index[key] = hit
        elif name and name != hit["name"] and name not in hit["aka"]:
            hit["aka"].append(name)
        for f in ("desc", "anchor"):
            v = str(raw.get(f) or "").strip()
            if not v:
                continue
            if id(hit) in user_fixed:
                if not str(hit.get(f) or "").strip():
                    hit[f] = v
            elif len(v) > len(str(hit.get(f) or "")):
                hit[f] = v
    # 没锚只有名字的地方：拿描述/名字兜底，出片端至少知道「在哪」
    for p in places:
        if not p.get("anchor"):
            p["anchor"] = p.get("desc") or p.get("name") or ""
    return places, index


def storyboard_core(blocks: list, style: str = "日系动画", mood: str = "治愈",
                    duration: int = 15, light: str = "",
                    characters: list | None = None, scenes: list | None = None) -> dict:
    """编剧 agent：日记 → 一条成片的时间轴（漫画段 + 照片段）+ 每段怎么写。

    时间轴由 build_timeline 按块序算出来，模型只填 desc/prompt/caption/人物/场景。
    这样「照片插在第几段后面」永远对，模型再糊涂也丢不了照片。

    **人物和场景是按每一段的文字判的**，不是整篇一次定完：
      shot.cast  —— 这一格谁出场（名字/性别/身份/英文外形，都写在段里）
      shot.scene —— 这一格在哪（名字/描述/英文场景锚）
    「这一段写了什么」才是这一格画面的依据 —— 第 3 段只写了妈妈和外婆，
    主角就不该出现在那一格里。

    判完之后在这一片内部归并（`_merge_people` / `_merge_places`）：
    同一个人在不同段被写成「妈妈」「妈」，必须收成一个 id、一张定妆图，
    否则每格换一张脸。归并结果**只属于这一片**，不落库、不跨片。

    characters / scenes 是前端带上来的上一轮结果：用户改过的名字、外形、定妆图
    都在里面，这里当底子用 —— 用户改过的不许被模型重新编一遍盖掉。
    """
    blocks = blocks or []
    if not blocks:
        raise HTTPException(400, "内容为空：先写两句日记吧")

    segs = build_timeline(blocks, duration)
    if not segs:
        raise HTTPException(400, "先写两句日记吧 —— 短片里总得有你的文字")
    if not any(s["kind"] == "comic" for s in segs):
        raise HTTPException(400, "先写两句日记吧 —— 只有照片的话，成片没有故事可讲")

    hint = style_hint(style)
    listing = []
    for s in segs:
        if s["kind"] == "photo":
            listing.append(f'{s["id"]}｜照片段（用户实拍，会做轻微动效，不需要人物和场景）')
        elif s["kind"] == "video":
            listing.append(f'{s["id"]}｜视频段（用户实拍的视频，原样拼进成片，不需要人物和场景）')
        else:
            listing.append(f'{s["id"]}｜文字段：{s["text"]}')

    # 上一轮定过的人/地方：只要求「名字沿用」，不喂外形（外形以已有为准，
    # 免得模型改一版措辞就把用户刚改的长相盖掉）
    known = ""
    if characters or scenes:
        bits = []
        if characters:
            bits.append("人物：" + "、".join(
                str(c.get("name") or "") for c in characters if isinstance(c, dict)))
        if scenes:
            bits.append("地方：" + "、".join(
                str(s.get("name") or "") for s in scenes if isinstance(s, dict)))
        known = ("【上一轮已经定过】" + "；".join(bits)
                 + "（这次如果还是同一人/同一处，请沿用原名字，不要换个叫法）\n\n")

    system = (
        "你是「拾光机」的编剧 agent，把用户的一天改编成动画短片。"
        "镜头顺序已经按日记顺序定好了，你**不要增删段落、不要调换顺序**，只负责把每一段写好。"
        "**做法分三步，按这个顺序想**："
        "① 先逐段读文字，写下这一段出现了谁、在哪（只写这一段里真的有的）；"
        "② 再为每一段写画面（desc / prompt / caption）；"
        "③ 最后回头看一遍整个人物表和场景表，确认每个名字都能在某一段里找到出处 —— "
        "找不到出处的、或者同一个人被写成两个名字的，都要改掉。"
        "**每一段都要给出 cast 和 scene**：cast 至少一个人（通常是「我」）；"
        "没写明地点就沿用上一段的地方，不要为了一段顺手编一个新地方。"
        "**prompt 里不许写地点**：人物动作、机位、光线由你写，地方由 scene 负责，"
        "出片时系统会把场景锚单独拼在句尾 —— 你在 prompt 里写了地方，"
        "用户换场景就会改不动（句子里还留着老地方）。"
        "同一个人在不同段里请用同一个称呼。只输出一个 JSON 对象，不要任何解释文字。"
    )
    user = f"""当天心情：{mood}
选择的动画风格：{style}（视觉关键词：{hint}）

{known}下面是已经排好的段落（顺序不可改，照片段是用户当天的真实照片）：

{chr(10).join(listing)}

请为**每一段**写内容。注意 cast / scene 都是这一格自己的，不要全片共用一套，输出 JSON：
{{
  "analysis": "一句话情绪弧线（中文）",
  "world": "全片共有的氛围，一句话英文：时间、天气、主色调（不要写人物外形，也不要写具体房间）",
  "shots": [
    {{
      "id": "必须原样返回上面的段落 id",
      "name": "开场/推进/收尾 之类的角色名",
      "desc": "这一格让观众看到什么（中文，给用户看、也允许用户改）",
      "prompt": "English, MUST start with: {hint}. Only subject, action, props, camera, light. NEVER name or describe the place (no room / cabin / window / mountain / street) — the system appends the setting itself. Do NOT repeat the character's appearance — the system adds it. No text in image.",
      "caption": "叠在画面上的中文字幕，不超过 14 字，取自这一段的意思",
      "cast": [
        {{
          "name": "这一段文字里怎么称呼就怎么写，写日记的人自己叫「我」；不要加括号注释",
          "gender": "女 / 男 / 不确定",
          "role": "主角 / 妈妈 / 朋友 …（这个人在这段文字里的身份）",
          "note": "中文一句话，给用户看：这个人在这部片子里是谁、做了什么。例如 女主，和朋友一早坐大巴上老君山，路上负责拍照和买登山杖",
          "look": "English, one sentence, specific enough to recognize: gender, approximate age, hairstyle and hair color, top, bottom, main color palette. 例如 a young woman in her late twenties, shoulder-length black hair, cream knit sweater, dark blue jeans, warm amber palette"
        }}
      ],
      "scene": {{
        "name": "这一段发生在哪，例如 外婆家的厨房",
        "desc": "中文一句话：这是什么地方、什么时候、什么天气",
        "anchor": "English, one sentence: indoor or outdoor, what kind of room or street, the main furniture or landmarks, time of day and light"
      }}
    }}
  ],
  "why": "为什么这么排（中文，一句话）"
}}

规则：
- cast 只放**这一段文字里真正出现的人**，一镜最多 3 个，按重要度排（主角在前）。
  写日记的人自己也算在里面（通常就叫「我」）。**每一段都要有人**；
  这一段看着没人（纯景物），就放「我」—— 那也说得过去（我在看这一切）。
- 同一个人在不同段落里如果称呼略有不同（妈妈 / 妈），照原文写，系统会合并；
  但不要凭空给日记里没出现过的人安排镜头。
- 每个人的 note 写他**在这部片子里**的位置和做的事（中文，一句话，别写长相）；
  同一个人的 note 在每段可以不一样，系统会留信息最多的那句。
- prompt 只写人和动作：**不要把地方写进去**（写了用户换场景就改不动）。
- scene 是这一格所在的地方，**每段都要有**。这一段没写明地点，就沿用上一段的那一处；
  只有真的换了地方，才换一套名字和锚 —— 同一次出门不该出现三间不同的厨房。"""

    # 实测这个模型大约有一半的概率不回 JSON 而写一段散文，所以必须重试；
    # 重试失败也不影响时间轴 —— 只是文案退回日记原句。
    data: dict = {}
    last_err = ""
    want = {s["id"] for s in segs}
    for _ in range(3):
        try:
            cand = extract_json(llm_chat(user, system))
        except Exception as e:
            last_err = str(e)[:300]
            continue
        ids = {str(s.get("id")) for s in (cand.get("shots") or []) if isinstance(s, dict)}
        if ids & want:                       # 至少认出一段，说明结构是对的
            data = cand
            last_err = ""
            break
        last_err = "模型返回的段落 id 对不上"
    if not data:
        data = {"_err": last_err or "模型没有返回可用的分镜"}

    got = {}
    for s in (data.get("shots") or []):
        if isinstance(s, dict) and s.get("id"):
            got[str(s["id"])] = s

    world = str(data.get("world") or "").strip()

    # ① 先把每段自己写的人物/场景原样挂上去（还没归并）
    for i, seg in enumerate(segs):
        g = got.get(seg["id"]) or {}
        seg["name"] = str(g.get("name") or _role_name(i, len(segs)))
        seg["desc"] = str(g.get("desc") or _fallback_desc(seg))
        seg["caption"] = str(g.get("caption") or _fallback_caption(seg))
        seg["world"] = world
        seg["why"] = "这一段的文字来自你的日记，人和地方是按这一段单独判的。"
        if seg["kind"] == "photo":
            # 实拍照片不生成，也就不该带人物和场景 —— 带上只会让前端显示一个
            # 改了也没用的选择框
            seg["cast"], seg["scene"], seg["prompt"] = [], "", ""
            continue
        if seg["kind"] == "video":
            # 用户视频：不重画、不挑人、不挑地方，字幕也不烧（原片有自己的画面和声音）
            seg["cast"], seg["scene"], seg["prompt"] = [], "", ""
            seg["desc"] = "这一段是你自己拍的视频，原样拼进成片"
            seg["caption"] = ""
            continue
        seg["_cast_raw"] = [c for c in (g.get("cast") or []) if isinstance(c, dict)]
        raw_scene = g.get("scene")
        seg["_scene_raw"] = raw_scene if isinstance(raw_scene, dict) else {}
        seg["_prompt_raw"] = str(g.get("prompt") or "")

    # ② 片内归并：同一个人的不同写法 → 一个 id
    comic = [s for s in segs if s["kind"] == "comic"]
    chars, pidx = _merge_people(comic, characters)
    places, lidx = _merge_places(comic, scenes)

    # ③ 把 id 写回每一格（照片段上面已经清空）
    for seg in comic:
        ids: list[str] = []
        for c in seg.pop("_cast_raw", []):
            hit = pidx.get(_merge_key(str(c.get("name") or "")))
            cid = str((hit or {}).get("id") or "")
            if cid and cid not in ids:
                ids.append(cid)
        seg["cast"] = ids[:MAX_CAST]
        raw = seg.pop("_scene_raw", {}) or {}
        hit = lidx.get(_merge_key(str(raw.get("name") or "")))
        seg["scene"] = str((hit or {}).get("id") or "")

    # ④ 兜底：模型偶尔漏写某段的场景。空着的那段按前后顺序就近补一处 ——
    # 留空会让出片端退回整片 world，那一格看起来像换了个片场。
    last = ""
    for seg in comic:
        if seg.get("scene"):
            last = seg["scene"]
        elif last:
            seg["scene"] = last
    nxt = ""
    for seg in reversed(comic):
        if seg.get("scene"):
            nxt = seg["scene"]
        elif nxt:
            seg["scene"] = nxt

    # 人物同理：这一段模型给了空 cast，就补主角（写日记的人自己）。
    # 「每一格都要有人」是产品口径 —— 空镜看起来像漏判；
    # 真的想空着，用户可以在那一格的下拉里把人取消掉。
    if chars:
        main = str(chars[0].get("id") or "")
        for seg in comic:
            if main and not seg.get("cast"):
                seg["cast"] = [main]

    # ⑤ 人物锚放在兜底之后算：补进去的人也要出现在锚里
    for seg in comic:
        on_screen = [c for c in chars if str(c.get("id")) in seg["cast"]]
        seg["prompt"] = _with_anchor(seg.pop("_prompt_raw", ""), on_screen)

    # 兼容字段：老前端和老分镜只认「一句主角外形」
    character = str(chars[0].get("look") or "") if chars else ""

    total = sum(s["dur"] for s in segs) - 0.3 * (len(segs) - 1)
    return {
        "analysis": str(data.get("analysis") or ""),
        "why": str(data.get("why") or ""),
        "world": world,
        "character": character,
        "characters": chars,
        "scenes": places,
        "light": light_canon(light) if style_canon(style) == STYLE_DEFAULT else "",
        "shots": segs,
        "segments": len(segs),
        "comic": sum(1 for s in segs if s["kind"] == "comic"),
        "photo": sum(1 for s in segs if s["kind"] == "photo"),
        "estimate": round(total, 1),
        "degraded": bool(data.get("_err")),
        "degrade_reason": data.get("_err", ""),
    }


@app.post("/api/storyboard")
def storyboard(req: StoryboardReq):
    """前端「生成分镜脚本」的入口。核心逻辑在 storyboard_core（队列也要用）。"""
    blocks = req.blocks or ([{"type": "text", "value": req.diary}] if req.diary.strip() else [])
    return {"ok": True, "data": storyboard_core(blocks, req.style, req.mood,
                                                req.duration, req.light,
                                                req.characters, req.scenes)}


@app.post("/api/photo/plan")
def photo_plan(req: PhotoPlanReq):
    """D-1 · 看图写运镜：视觉模型只描述照片里真实存在的东西。

    为什么需要它：编剧 agent 没看过照片，它写的画面描述会"加戏"（凭空补人补物）。
    图生视频以照片当首帧，只要 prompt 提到照片里没有的东西，模型就会真的画出来。
    所以出片前先让 VLM 看一遍，只允许照片里已有的元素做轻微自然运动。

    返回 visible（照片里有的）/ absent（用户想要但照片里没有的）两个清单，
    absent 会作为 negative_prompt 传给万相，同时在界面上告诉用户「照片里没这个」。
    """
    if not API_KEY:
        raise HTTPException(401, "未配置 DASHSCOPE_API_KEY")
    try:
        out = photo_plan(req.image, req.hint)
    except Exception as e:
        return JSONResponse({"ok": False, "error": f"视觉模型调用失败：{str(e)[:400]}"}, status_code=502)
    if not out.get("prompt"):
        return JSONResponse({"ok": False, "error": "视觉模型没有给出 prompt"}, status_code=502)
    return {"ok": True, **out, "model": CFG["VLM_MODEL"]}


# 看图写运镜在 app/domain/photo.py（唯一一份）
from app.domain.photo import photo_plan


@app.post("/api/video/t2v")
def video_t2v(req: T2VReq):
    """文生视频：创建万相异步任务，返回 task_id。"""
    if not API_KEY:
        raise HTTPException(401, "未配置 DASHSCOPE_API_KEY")
    body = {
        "model": CFG["T2V_MODEL"],
        "input": {"prompt": req.prompt},
        "parameters": {
            "size": req.size,
            "duration": max(4, min(10, req.seconds)),
            "prompt_extend": True,
        },
    }
    r = ds.post("/api/v1/services/aigc/video-generation/video-synthesis",
                body, timeout=60, async_mode=True)
    if r.status_code != 200:
        raise HTTPException(r.status_code, f"创建任务失败：{r.text[:400]}")
    task_id = r.json()["output"]["task_id"]
    return {"ok": True, "task_id": task_id}


@app.post("/api/photo")
async def upload_photo(file: UploadFile = File(...)):
    """接收日记当天拍的照片，存进媒体库，返回可直接喂给 i2v 的地址。

    D-17 起按内容寻址：同一张照片传两次（哪怕换了个文件名）只落一份，
    作品再怎么引用都不占第二份空间。
    """
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in IMG_MIME:
        raise HTTPException(400, f"不支持的图片格式 {suffix or '(无后缀)'}，请用 JPG / PNG / WEBP")
    buf = bytearray()
    while True:
        chunk = await file.read(1 << 20)
        if not chunk:
            break
        buf.extend(chunk)
        if len(buf) > MAX_IMG_BYTES:
            raise HTTPException(413, "图片超过 20MB，请压缩后再传")
    if not buf:
        raise HTTPException(400, "空文件：好像没选到照片")
    got = media.put_bytes(bytes(buf), suffix, "upload")
    return {"ok": True, "url": got["url"], "size": got["size"],
            "deduped": got["deduped"]}


# ------------------------------------------- 音频 / 视频上传与转录（v2.1 P1）
# 日记块新增两种类型：{type:'audio',src,dur,name} / {type:'video',src,dur,cover,name}。
# 它们**不参与成片**（_flatten_blocks / _spans 只认 text/img，未知类型自动忽略），
# 只在日记里被保存、可回听、可「提取文字」—— 转出的文字才参与制作。

import subprocess  # noqa: E402  （放这里：上面是旧有导入区，下面集中放音视频新函数）

AUD_EXT = {".mp3", ".m4a", ".wav", ".webm", ".aac", ".ogg", ".flac"}
MAX_AUD_BYTES = 50 * 1024 * 1024       # 录音最长几分钟，50MB 足够宽
MAX_VID_BYTES = 200 * 1024 * 1024      # 方案定的上限：200MB / 10 分钟
ASR_MODEL = "qwen3-asr-flash"          # 实测可用（probe_asr.py，Base64 直传 + URL 都通）
ASR_SEG_SEC = 280                      # 模型单段 ≤5 分钟；留 20 秒余量切段


def _probe_av(path: Path):
    """用 ffmpeg 自己探测（imageio-ffmpeg 不带 ffprobe）：
    返回 (时长秒 | None, 有无音轨, 有无视频轨)。"""
    import render as R
    proc = subprocess.run([R.ffmpeg_exe(), "-i", str(path)],
                          capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    err = proc.stderr or ""
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", err)
    dur = None
    if m:
        dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    return dur, ("Audio:" in err), ("Video:" in err)


def _audio_to_mp3(src: Path, dest: Path, ss: float | None = None,
                  t: float | None = None) -> None:
    """任意格式 → 16k 单声道 mp3：<audio> 播放兼容、ASR 也只认这一种。"""
    import render as R
    args = [R.ffmpeg_exe(), "-y", "-i", str(src)]
    if ss is not None:
        args += ["-ss", f"{ss:.3f}"]
    if t is not None:
        args += ["-t", f"{t:.3f}"]
    args += ["-vn", "-ar", "16000", "-ac", "1", "-b:a", "48k", str(dest)]
    R._run(args)


def _asr_call(audio_uri: str) -> str:
    """qwen3-asr-flash 识别一段 base64/URL 音频。

    请求格式与 probe_asr.py 实测一致：content 项 {"type":"audio","audio":...}；
    响应 output.choices[0].message.content **是数组** [{text:...}]，要拼起来。
    """
    body = {
        "model": ASR_MODEL,
        "input": {"messages": [{"role": "user", "content": [
            {"type": "audio", "audio": audio_uri},
        ]}]},
        "parameters": {"asr_options": {"language": "zh", "enable_itn": True}},
    }
    r = ds.post("/api/v1/services/aigc/multimodal-generation/generation",
                body, timeout=180)
    if r.status_code != 200:
        raise RuntimeError(f"识别失败（HTTP {r.status_code}）：{r.text[:200]}")
    out = r.json()
    content = (((out.get("output") or {}).get("choices") or [{}])[0]
               .get("message") or {}).get("content", "")
    if isinstance(content, list):
        return "".join((x.get("text") or "") for x in content
                       if isinstance(x, dict)).strip()
    return str(content).strip()


@app.post("/api/upload/audio")
async def upload_audio(file: UploadFile = File(...)):
    """上传一段语音：m4a/mp3/wav/webm → 统一 16k 单声道 mp3 存 media/audio/。

    浏览器录音是 webm、iPhone 是 m4a、老设备是 wav —— 后端统一转码，
    前端 <audio>、转录、以后的任何处理都只面对一种格式。
    """
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in AUD_EXT:
        raise HTTPException(400, f"不支持的音频格式 {suffix or '(无后缀)'}，请用 m4a / mp3 / wav / webm")
    buf = bytearray()
    while True:
        chunk = await file.read(1 << 20)
        if not chunk:
            break
        buf.extend(chunk)
        if len(buf) > MAX_AUD_BYTES:
            raise HTTPException(413, "音频超过 50MB，请剪短一点再传")
    if not buf:
        raise HTTPException(400, "空文件：好像没选到录音")
    import render as R
    tmp = MEDIA_DIR / "frames" / f"_aud_{uuid.uuid4().hex[:8]}{suffix}"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_bytes(bytes(buf))
    try:
        dur, has_audio, _ = _probe_av(tmp)
        if not has_audio:
            raise HTTPException(400, "这个文件没有声音，是不是传错了？")
        # 输出不能和输入同名（传 mp3 进来时 with_suffix 会得到同一个路径，
        # ffmpeg 拒绝原地转码）—— 转码产物单独命名
        mp3 = tmp.with_name(tmp.stem + "_conv.mp3")
        _audio_to_mp3(tmp, mp3)
        got = media.put_file(mp3, ".mp3", "audio")
        return {"ok": True, "url": got["url"], "dur": round(dur or 0, 1),
                "deduped": got["deduped"]}
    finally:
        tmp.unlink(missing_ok=True)


@app.post("/api/upload/video")
async def upload_video(file: UploadFile = File(...)):
    """上传一段视频日志：mp4/mov ≤200MB / ≤10 分钟，抽第 1 秒非黑帧当封面。

    视频按原格式存 media/videos/（重编码一分钟的视频要等几十秒，不值得）；
    封面抽出来单独存 —— 块卡片上要显示它，不点开也能认出是哪段。
    """
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in media.VID_EXT:
        raise HTTPException(400, f"不支持的视频格式 {suffix or '(无后缀)'}，请用 mp4 / mov / webm")
    buf = bytearray()
    while True:
        chunk = await file.read(1 << 20)
        if not chunk:
            break
        buf.extend(chunk)
        if len(buf) > MAX_VID_BYTES:
            raise HTTPException(413, "视频超过 200MB，请剪短一点再传")
    if not buf:
        raise HTTPException(400, "空文件：好像没选到视频")
    import render as R
    from PIL import Image
    tmp = MEDIA_DIR / "frames" / f"_vid_{uuid.uuid4().hex[:8]}{suffix}"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_bytes(bytes(buf))
    try:
        dur, has_audio, has_video = _probe_av(tmp)
        if not has_video:
            raise HTTPException(400, "这个文件没有画面，是不是传错了？")
        if dur and dur > 601:
            raise HTTPException(400, "视频超过 10 分钟，请剪短一点再传")
        # 封面：第 1 秒起往后试几个时间点，取第一张不是黑帧的（黑屏开头很常见）
        cover_url = ""
        for t in (1.0, 2.0, 3.0, 5.0, 0.3):
            if dur and t > max(0.0, dur - 0.1):
                continue
            shot = tmp.with_name(tmp.stem + f"_c{int(t * 10)}.jpg")
            try:
                R._run([R.ffmpeg_exe(), "-y", "-ss", f"{t:.3f}", "-i", str(tmp),
                        "-frames:v", "1", "-q:v", "4", str(shot)])
                with Image.open(shot) as im:
                    gray = im.convert("L").resize((16, 16))
                    mean = sum(gray.getdata()) / 256.0
                if mean > 8.0:
                    got = media.put_file(shot, ".jpg", "frame", move=False)
                    cover_url = got["url"]
                    break
            except Exception:
                continue
            finally:
                shot.unlink(missing_ok=True)
        got = media.put_file(tmp, suffix, "video")
        return {"ok": True, "url": got["url"], "dur": round(dur or 0, 1),
                "cover": cover_url, "deduped": got["deduped"]}
    finally:
        tmp.unlink(missing_ok=True)


class TranscribeIn(BaseModel):
    src: str = Field(..., description="/media/... 地址（音频或视频）")


@app.post("/api/transcribe")
def api_transcribe(body: TranscribeIn):
    """语音转文字：抽音轨 → 16k mp3 → qwen3-asr-flash。

    超过 5 分钟按 280 秒切段逐段识别再拼（模型单段上限 5 分钟）。
    没有音轨的文件给出说得通的提示，而不是让它挂死。
    """
    p = media.local_of(body.src)
    if not p or not p.is_file():
        raise HTTPException(404, "找不到这份录音/视频，可能已经被清理了")
    dur, has_audio, _ = _probe_av(p)
    if not has_audio:
        raise HTTPException(400, "这个文件没有声音 —— 没有可识别的内容")
    if dur and dur > 901:
        raise HTTPException(400, "超过 15 分钟，先剪短一点（v1 只支持到 15 分钟）")
    try:
        import render as R
        segs: list[tuple[float, float]] = []
        total = dur or 0
        if total > ASR_SEG_SEC:
            step = ASR_SEG_SEC
            pos = 0.0
            while pos < total - 0.3:
                segs.append((pos, min(step, total - pos)))
                pos += step
        else:
            segs.append((None, None))          # 一次转完
        parts: list[str] = []
        tmpdir = MEDIA_DIR / "frames"
        for i, (ss, t) in enumerate(segs):
            mp3 = tmpdir / f"_asr_{uuid.uuid4().hex[:8]}.mp3"
            try:
                _audio_to_mp3(p, mp3, ss=ss, t=t)
                data_uri = ("data:audio/mpeg;base64,"
                            + base64.b64encode(mp3.read_bytes()).decode())
                parts.append(_asr_call(data_uri))
            finally:
                mp3.unlink(missing_ok=True)
        text = "".join(parts).strip()
        return {"ok": True, "text": text, "dur": round(dur or 0, 1)}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, f"识别没成功：{str(e)[:160]}")


class SubsIn(BaseModel):
    src: str = Field(..., description="/media/videos/xxx.mp4（用户自己拍的那段）")
    force: bool = Field(False, description="True = 忽略缓存重新识别")


@app.post("/api/subtitle/auto")
def api_subtitle_auto(body: SubsIn):
    """视频 → 带时间的字幕行：[{text, start, end}]（秒，相对这段视频）。

    为什么单独一个接口而不是塞进 /api/transcribe：那边只要一段纯文字（写日记用），
    这边要的是**每句话的起止时间**，走的是 `qwen-audio-3.1-asr-flash`（另一个模型）。
    识别结果按「路径 + 大小 + mtime」缓存，改字幕、重拼都不再花钱。
    """
    p = media.local_of(body.src)
    if not p or not p.is_file():
        raise HTTPException(404, "找不到这段视频，可能已经被清理了")
    dur, has_audio, _ = _probe_av(p)
    if not has_audio:
        raise HTTPException(400, "这段视频没有声音 —— 没有可识别的说话内容")
    try:
        from app.domain.subtitles import transcribe_timed
        lines, cached = transcribe_timed(p, dur or 0, force=body.force)
    except ValueError as e:
        raise HTTPException(400, str(e)[:200])
    except Exception as e:
        raise HTTPException(502, f"识别没成功：{str(e)[:160]}")
    return {"ok": True, "lines": lines, "dur": round(dur or 0, 1),
            "cached": cached, "model": "qwen-audio-3.1-asr-flash"}


# ------------------------------------------- 数据：日记与作品（SQLite）# 前端原本把数据全放 localStorage，换浏览器就丢。这里搬到服务端。
# 详见 backend/db.py 的设计取舍。

class DiaryIn(BaseModel):
    blocks: list = Field(default_factory=list, description="有序块序列：[{type:'text',value}, {type:'img',id,src}]")
    mood: str | None = Field(None, description="心情标签，可空")


class WorksIn(BaseModel):
    works: list = Field(default_factory=list, description="作品整表，前端发什么就是什么")


class ImportIn(BaseModel):
    diaries: dict = Field(default_factory=dict, description="{'YYYY-MM-DD': {blocks, mood}}")
    works: list = Field(default_factory=list)


DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _check_date(date: str) -> str:
    """只收 'YYYY-MM-DD'。以前这里是 1..31 的整数，翻个月就撞车。"""
    if not DATE_RE.match(date or ""):
        raise HTTPException(400, "date 必须是 YYYY-MM-DD")
    return date


@app.get("/api/data")
async def get_data():
    """前端启动时一次拉全：日记 + 作品 + 统计。

    做成一个接口而不是两个，是因为前端初始化必须拿到完整状态才能渲染，
    分两次请求只会让「先渲染空的再刷出来」的闪烁更长。
    """
    return {
        "ok": True,
        "diaries": db.all_diaries(),
        "works": db.all_works(),
        "stats": db.stats(),
    }


@app.put("/api/diary/{date}")
async def put_diary(date: str, req: DiaryIn):
    """写入/覆盖某一天。整条替换，不做增量合并。"""
    _check_date(date)
    return {"ok": True, "diary": db.upsert_diary(date, req.blocks, req.mood)}


@app.delete("/api/diary/{date}")
async def del_diary(date: str):
    _check_date(date)
    return {"ok": True, "deleted": db.delete_diary(date)}


@app.put("/api/works")
async def put_works(req: WorksIn):
    """整表替换。单人单机场景，没有并发写，图省事也图不出错。"""
    n = db.replace_works(req.works)
    return {"ok": True, "count": n}


@app.post("/api/import")
async def import_local(req: ImportIn):
    """把浏览器 localStorage 里的旧数据搬到服务端。

    只在库里为空时接受——否则每次打开页面都会重复导入，
    把用户后来在服务端改过的内容覆盖回旧版本。
    """
    if not db.is_empty():
        return {"ok": False, "reason": "服务端已有数据，跳过导入", "stats": db.stats()}
    n = 0
    for k, v in (req.diaries or {}).items():
        k = str(k)
        # 老前端上迁的键是「几号」，按今天的年月补；认不出的键直接跳过
        if not DATE_RE.match(k):
            day = None
            try:
                day = int(k)
            except (TypeError, ValueError):
                continue
            if not 1 <= day <= 31:
                continue
            k = f"{datetime.now():%Y-%m}-{day:02d}"
        if isinstance(v, dict) and isinstance(v.get("blocks"), list):
            db.upsert_diary(k, v["blocks"], v.get("mood"))
            n += 1
    db.replace_works(req.works or [])
    return {"ok": True, "imported": n, "works": len(req.works or []), "stats": db.stats()}


# ------------------------------------------- 幻灯片模式：纯本地合成
MAX_SLIDE_SEC = 120          # 成片时长上限（秒），超过则要求用户精简


class SlideBlock(BaseModel):
    type: str = Field(..., description="text（文字块）/ img（照片块）/ video（用户视频）")
    value: str = Field("", description="text 块的文字内容")
    src: str = Field("", description="img / video 块的地址：/media/uploads/xxx.jpg|mp4")
    caption: str = ""
    # 视频块用：真实时长（秒）与显示名。缺 dur 时渲染端会自己探测
    dur: float = Field(0, description="video 块的时长（秒），0 = 由渲染端探测")
    name: str = Field("", description="video 块的显示名")
    # 视频块用：实时字幕 [{text,start,end}]（秒），按说话时间窗烧白字黑边。
    # 不声明这个字段 pydantic 会静默丢掉它（V2-122 同族）。
    caps: list[dict] = Field(default_factory=list, description="video 块的实时字幕")


class SlideReq(BaseModel):
    blocks: list[SlideBlock] = Field(default_factory=list)
    mood: str = ""
    date_label: str = ""
    photo_sec: float = 3.0
    # v2.1 P2：曲名（""/"none" = 不要）。老调用不带这个字段 → 维持「幻灯片无声」的旧行为；
    # 前端新版本默认发 soft（用户拍板：幻灯片默认开「温柔」）。
    bgm: Union[bool, str] = ""
    dry_run: bool = False        # True = 只算时长，不真渲染（免费自检）


@app.post("/api/render/slide")
def render_slide(req: SlideReq):
    """
    幻灯片模式：日记文字 + 照片 → 竖屏 mp4。
    纯本地渲染，不调用任何生成模型：零费用、零幻觉、20-40 秒出片。
    """
    blocks = [b.model_dump() for b in req.blocks]
    if not blocks:
        raise HTTPException(400, "内容为空：先写两句日记吧")

    texts = [b for b in blocks if b["type"] == "text" and b["value"].strip()]
    if not texts:
        raise HTTPException(400, "先写两句吧 —— 短片里总得有你的文字")

    try:
        import render as slide_render
        est = slide_render.estimate_duration(blocks, req.photo_sec)
    except Exception as e:
        raise HTTPException(500, f"渲染引擎加载失败：{e}")

    if est > MAX_SLIDE_SEC:
        raise HTTPException(
            400, f"内容太长（预计 {est} 秒），最长支持 {MAX_SLIDE_SEC} 秒，请精简日记或减少照片"
        )

    label = req.date_label or time.strftime("%Y.%m.%d")
    if req.dry_run:
        return {"ok": True, "dry_run": True, "estimate": est, "date_label": label,
                "blocks": len(blocks), "text_blocks": len(texts)}

    tmp = MEDIA_DIR / "frames" / f"slide_{int(time.time() * 1000)}.mp4"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    try:
        r = slide_render.render_slides(blocks, tmp, label, req.mood, APP_DIR,
                                       req.photo_sec, bgm_path=_bgm_file(req.bgm))
        got = media.put_file(tmp, ".mp4", "film")
    except Exception as e:
        tmp.unlink(missing_ok=True)
        raise HTTPException(500, f"渲染失败：{e}")

    return {"ok": True, "url": got["url"], "duration": r["duration"],
            "screens": r["screens"], "size_mb": r["size_mb"], "estimate": est,
            "bgm": r.get("bgm", False),
            "deduped": got["deduped"]}


def _save_slide_work(p: dict, r: dict, url: str) -> dict:
    """幻灯片也写一条作品 —— 队列出的片由后端落库，和「动起来」同一口径。

    以前这一步只在前端做（saveWork）：页面一关，片子文件在服务器上、作品表里
    却没有它，用户回来就找不到。现在服务端做完就存，关不关页面都一样。
    """
    date = str(p.get("date") or "")
    blocks = [b for b in (p.get("blocks") or []) if isinstance(b, dict)]
    clips = [{"kind": "video", "src": b.get("src"), "dur": float(b.get("dur") or 0),
              "name": b.get("name") or "你拍的视频"}
             for b in blocks if b.get("type") == "video" and b.get("src")]
    screens = int(r.get("screens") or 0)
    work = {
        "id": f"w-{int(time.time() * 1000):x}",
        "date": date,
        "day": int(date[8:10]) if len(date) == 10 and date[8:10].isdigit() else 0,
        "mode": "slide",
        "style": "",
        "light": "",
        "dur": int(round(r.get("duration") or 0)),
        "mood": p.get("mood") or "",
        "at": _hhmm(),
        "segs": None,
        "videos": [url],
        "snapDiary": p.get("snapDiary"),
        "snapPhotos": p.get("snapPhotos"),
        # 幻灯片没有段表：视频清单与屏数都塞进 assets，读回时原样带出去
        "assets": {"clips": clips, "screens": screens},
        "from": p.get("from") or None,
        "ver": int(p.get("ver") or 1),
    }
    saved = db.add_work(work)
    saved["_size_mb"] = r.get("size_mb")
    saved["_bgm"] = _bgm_key_of(_bgm_file(p.get("bgm", "soft")))
    return saved


def _run_slide_job(job: dict, ctx) -> None:
    """队列里的幻灯片任务（kind=slide，走单独一条通道，不排在 AI 片子后面）。

    永远不调模型：纯本地 ffmpeg。所以它排队再久也不花钱，
    停止/重试和出片是同一套口径（停止时渲染在对下一屏前就收手）。
    """
    import render as slide_render

    p = dict(job.get("payload") or {})
    blocks = [b for b in (p.get("blocks") or []) if isinstance(b, dict)]
    if not blocks:
        raise jobq.SegError("内容为空：先写两句日记吧", "fatal")
    photo_sec = float(p.get("photo_sec") or 3.0)
    try:
        est = slide_render.estimate_duration(blocks, photo_sec)
    except Exception as e:
        raise jobq.SegError(f"渲染引擎加载失败：{str(e)[:120]}", "fatal")
    if est > MAX_SLIDE_SEC:
        raise jobq.SegError(f"内容太长（约 {est} 秒），最长 {MAX_SLIDE_SEC} 秒", "fatal")

    ctx.stage("正在合成幻灯片（本地渲染，不花钱）", 0)

    def step(done: int, total: int) -> None:
        # 先看取消：用户点了停止，就别把剩下的屏白渲了
        ctx.check_cancel()
        if total and int(total) != int(ctx.total or 0):
            db.update_job(ctx.id, total=int(total))     # 队列卡片上的「3/7 屏」靠它
        ctx.total = max(0, int(total or 0))
        ctx.stage(f"正在合成幻灯片 · 第 {min(done + 1, total)}/{total} 屏", done)

    tmp = MEDIA_DIR / "frames" / f"slide_{int(time.time() * 1000)}.mp4"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    try:
        r = slide_render.render_slides(blocks, tmp, p.get("date_label") or "",
                                       p.get("mood") or "", APP_DIR, photo_sec,
                                       bgm_path=_bgm_file(p.get("bgm", "soft")),
                                       on_step=step)
        got = media.put_file(tmp, ".mp4", "film")
    except jobq.JobCanceled:
        tmp.unlink(missing_ok=True)
        raise
    except Exception as e:
        tmp.unlink(missing_ok=True)
        raise jobq.SegError(f"渲染失败：{str(e)[:200]}", "retry")

    ctx.total = int(r.get("screens") or ctx.total or 1)
    ctx.stage("正在存成作品（本地，不花钱）", ctx.total)
    work = _save_slide_work(p, r, got["url"])
    db.update_job(ctx.id, video_url=got["url"], work_id=work["id"],
                  total=ctx.total, progress=ctx.total)


@app.post("/api/video/i2v")
def video_i2v(req: I2VReq):
    """图生视频：照片当首帧，按提示词动起来（万相异步任务）。

    fidelity="strict" 时：不扩写 prompt、带反向提示词、并把运动范围锁死在"已有元素微动"，
    避免模型在照片没拍到的地方凭空补人补物。
    """
    if not API_KEY:
        raise HTTPException(401, "未配置 DASHSCOPE_API_KEY")
    # wan2.6-i2v-flash 只支持 720P / 1080P，本地先挡掉，省得白等一轮才报错
    res = req.resolution.upper()
    if res not in ("720P", "1080P"):
        raise HTTPException(400, f"分辨率 {res} 不支持，可选：720P、1080P")
    preset = FIDELITY_PRESETS.get(req.fidelity, FIDELITY_PRESETS["strict"])
    prompt = req.prompt.strip()
    suffix = _SUFFIXES.get(preset.get("suffix") or "", "")
    if suffix:
        prompt += suffix
    neg = "，".join(x for x in (preset["negative_prompt"], req.negative_prompt.strip()) if x)

    img_url = image_to_data_url(req.image)
    body = {
        "model": CFG["I2V_MODEL"],
        "input": {"prompt": prompt, "img_url": img_url},
        "parameters": {
            "resolution": res,
            "duration": max(2, min(15, req.seconds)),
            "prompt_extend": preset["prompt_extend"],
            "shot_type": "single",      # 单镜头，禁止模型自己切镜换场景
            "audio": False,             # 默认是有声，显式关掉：省钱，也避免冒出无关音效
            "watermark": False,
        },
    }
    if neg:
        body["input"]["negative_prompt"] = neg[:500]
    if req.dry_run:
        # 不消耗额度的自检：只回请求体（base64 打码，避免日志刷屏）
        preview = dict(body)
        preview["input"] = {**body["input"], "img_url": img_url[:48] + f"...({len(img_url)} chars)"}
        return {"ok": True, "dry_run": True, "body": preview}

    r = ds.post("/api/v1/services/aigc/video-generation/video-synthesis",
                body, timeout=120, async_mode=True)
    if r.status_code != 200:
        raise HTTPException(r.status_code, f"创建任务失败：{r.text[:400]}")
    return {"ok": True, "task_id": r.json()["output"]["task_id"]}


@app.get("/api/video/task/{task_id}")
def video_task(task_id: str):
    """轮询任务；成功后把视频下载到本地 media/ 目录，返回本地地址。"""
    if not API_KEY:
        raise HTTPException(401, "未配置 DASHSCOPE_API_KEY")
    r = requests.get(f"{BASE}/api/v1/tasks/{task_id}", headers=_headers(), timeout=30)
    if r.status_code != 200:
        raise HTTPException(r.status_code, f"查询失败：{r.text[:400]}")
    out = r.json().get("output", {})
    status = out.get("task_status", "UNKNOWN")
    resp = {"ok": True, "status": status, "video_url": None, "error": out.get("message", "")}
    if status == "SUCCEEDED":
        remote = out.get("video_url", "")
        if remote:
            try:
                with requests.get(remote, stream=True, timeout=120) as f:
                    f.raise_for_status()
                    got = media.put_stream(f.iter_content(65536), ".mp4", "clip")
                resp["video_url"] = got["url"]
                resp["sha"] = got["sha"]
                resp["deduped"] = got["deduped"]
            except Exception as e:
                # 下载失败就直接回传临时地址（24 小时内有效）
                resp["video_url"] = remote
                resp["error"] = f"本地下载失败，返回原始地址：{e}"
    elif status == "FAILED":
        resp["error"] = out.get("message", "生成失败")
    return resp


# ------------------------------------------- 成片拼装：逐段生成的片子 → 一条
(MEDIA_DIR / "frames").mkdir(exist_ok=True)   # 首帧/中间片都落这儿

# 曲库（v2.1 P2）：make_bgm.py 合成的 4 首自作曲，文件名 = 曲名 key
BGM_KEYS = {"soft": "温柔", "bright": "轻快", "calm": "安静", "memory": "怀旧"}


def _bgm_file(v) -> "Path | None":
    """bgm 参数统一解析。收三种东西：
    · 曲名字符串（soft/bright/calm/memory）→ assets/bgm_<k>.m4a
    · 老客户端的 true → soft（老数据不哑）、false/空/'none' → 不要配乐
    · 认不得的字符串 → 不要配乐（宁可无声也不猜）"""
    if v is True:
        v = "soft"
    if v is False or v is None:
        return None
    k = str(v).strip().lower()
    if k in ("", "none", "off", "无"):
        return None
    if k not in BGM_KEYS:
        return None
    p = BACKEND_DIR / "assets" / f"bgm_{k}.m4a"
    return p if p.is_file() else None


def _bgm_key_of(p) -> str:
    """路径 → 曲名 key（存进作品 _bgm 用），无配乐存 'none'。"""
    if not p:
        return "none"
    m = re.search(r"bgm_([a-z]+)\.m4a$", p.name)
    return m.group(1) if m else "none"

MAX_STITCH_CLIPS = 12          # 12 段 = 60 秒，再长就该劝用户精简了
MAX_STITCH_SEC = 180


class StitchClip(BaseModel):
    src: str = Field(..., description="/media/xxx.mp4")
    kind: str = Field("comic", description="comic（漫画格）或 photo（相纸插页）")
    caption: str = ""
    # 一段可以有多条字幕（一条一行，前端限 14 字）。为空时退回 caption 那一条，
    # 所以老前端、老作品不用改也照常出片。
    captions: list[str] = Field(default_factory=list)
    no: str = ""
    dur: float = 5.0


class StitchReq(BaseModel):
    clips: list[StitchClip] = Field(default_factory=list)
    mood: str = ""
    date_label: str = ""
    # v2.1 P2：曲名（soft/bright/calm/memory，""/"none" = 不要）。
    # 老前端还传 bool：True → soft、False → 不要，老数据照常出片。
    bgm: Union[bool, str] = True
    dry_run: bool = False


class FrameReq(BaseModel):
    src: str = Field(..., description="/media/xxx.mp4")
    at: str = Field("last", description="last = 末帧（串接下一段用）；first = 首帧")


@app.post("/api/video/frame")
def video_frame(req: FrameReq):
    """抽一帧当下一段的首帧 —— 这就是「首帧串接」的全部实现。

    为什么不用上一段的"视频"直接续：万相 i2v 只吃图片首帧。
    抽帧本身在 app/domain/segments.py 的 grab_frame（出片流程共用同一份）。
    """
    src = _local_media(req.src)
    try:
        got = grab_frame(src, req.at)
    except jobq.SegError as e:
        # 「读不出时长」是用户给的片子有问题 → 400；其余是抽帧失败 → 500
        if "时长" in e.msg:
            raise HTTPException(400, e.msg)
        raise HTTPException(500, f"抽帧失败：{e.msg}")
    except Exception as e:
        raise HTTPException(500, f"抽帧失败：{str(e)[:200]}")
    return {"ok": True, "url": got["url"], "at": got["at"], "duration": got["duration"]}


@app.post("/api/video/stitch")
def video_stitch(req: StitchReq):
    """把逐段生成的片子拼成**一条**成片 —— 「动起来」的终点只有这一条片子。

    拼接在本地做，不调用任何生成模型：套边框、叠字幕、转场、混 BGM 都是零成本，
    所以「重试某一镜」只需要重出那一段，再拼一次，不用重烧一遍钱。
    """
    clips = [c.model_dump() for c in req.clips]
    if not clips:
        raise HTTPException(400, "没有可拼接的片段")
    if len(clips) > MAX_STITCH_CLIPS:
        raise HTTPException(400, f"片段太多（{len(clips)} 段），最多 {MAX_STITCH_CLIPS} 段")

    total = sum(float(c.get("dur") or 5) for c in clips)
    if total > MAX_STITCH_SEC:
        raise HTTPException(400, f"成片约 {int(total)} 秒，超过 {MAX_STITCH_SEC} 秒上限，请精简日记")

    if req.dry_run:
        return {"ok": True, "dry_run": True, "segments": len(clips),
                "estimate": round(total - 0.3 * (len(clips) - 1), 1),
                "bgm": _bgm_file(req.bgm) is not None}

    tmp = MEDIA_DIR / "frames" / f"film_{int(time.time() * 1000)}.mp4"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    try:
        import render as R
        r = R.compose_episode(clips, tmp, req.mood, req.date_label,
                              _bgm_file(req.bgm), APP_DIR)
        got = media.put_file(tmp, ".mp4", "film")
    except Exception as e:
        tmp.unlink(missing_ok=True)
        raise HTTPException(500, f"拼接失败：{str(e)[:300]}")

    return {"ok": True, "url": got["url"], "duration": r["duration"],
            "segments": r["segments"], "size_mb": r["size_mb"], "bgm": r["bgm"],
            "deduped": got["deduped"]}


# ================================================================
# D-17 · 出片队列：整条出片 / 单段重出 / 只拼接
# ----------------------------------------------------------------
# 为什么搬到服务端：以前这一整套编排在浏览器里跑（app.js 的 makeAI），
# 一档片子要一两分钟，中途刷新或关页面就全丢 —— 用户看到的就是「我生成的作品不见了」。
# 现在浏览器只做「入队 + 轮询进度」，关不关页面都不影响出片。
# 队列本体在 jobq.py（单 worker 串行 + 单段自动重试），这里放它需要的全部上下文：
# 提交万相任务、抽帧、拼接、写作品。
# ================================================================

def _hhmm() -> str:
    d = datetime.now()
    return f"{d.month}月{d.day}日 {d.strftime('%H:%M')}"


# 生图（定妆图 / 每镜首帧）全部在 app/domain/sheets.py。这里只把名字接过来，
# 调用点（路由、出片、走查）照旧写 t2i_submit / _sheet_for / _ensure_sheets。
# 只留 server 里确实还在用的（其余在 segments/pipeline 内部直接用，不必中转）。
from app.domain.sheets import (_ensure_sheets, _look_contradicts, _regender,
                               _sheet_for, _sheet_ok, _t2i_chain, t2i_submit)

# 逐段生成（画首帧 / 图生视频 / 等任务）全部在 app/domain/segments.py。
# 这里只把名字接过来：pipeline 要 _gen_segment，路由要 i2v_submit / t2v_submit / wait_video。
from app.domain.segments import (SEG_SEC, gen_segment as _gen_segment,
                                 grab_frame, i2v_submit, t2v_submit, wait_video)

def _stitch_and_save(payload: dict, shots: list) -> dict:
    """把各段拼成一条并写进作品表。拼接是纯本地的，不花钱。"""
    import render as R
    clips = []
    for i, s in enumerate(shots):
        src = (s or {}).get("video") or ""
        if not src:
            raise jobq.SegError(f"第 {i + 1} 段还没有片子，先补上这段再拼", "fatal")
        clips.append({
            "src": src,
            "kind": (s.get("kind") or "comic"),
            "caption": s.get("caption") or "",
            # 多条字幕原样带下去：一条一行，渲染时按时间窗依次烧上去
            "captions": [str(x).strip() for x in (s.get("captions") or []) if str(x).strip()],
            # 用户视频的实时字幕：带时间（相对这一段），渲染时按 ASR 的时间窗烧白字黑边
            "caps": [{"text": str((c or {}).get("text") or "").strip(),
                      "start": float((c or {}).get("start") or 0),
                      "end": float((c or {}).get("end") or 0)}
                     for c in (s.get("caps") or []) if str((c or {}).get("text") or "").strip()],
            "no": s.get("no") or f"{i + 1:02d}",
            "dur": float(s.get("dur") or SEG_SEC),
        })
    if not clips:
        raise jobq.SegError("没有可拼接的片段", "fatal")

    tmp = MEDIA_DIR / "frames" / f"film_{int(time.time() * 1000)}.mp4"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    try:
        r = R.compose_episode(clips, tmp, payload.get("mood") or "",
                              payload.get("date_label") or "",
                              # 没带 bgm 字段的老载荷按 true 处理（沿用「温柔」），行为不变
                              _bgm_file(payload.get("bgm", True)), APP_DIR)
        got = media.put_file(tmp, ".mp4", "film")
    except Exception as e:
        tmp.unlink(missing_ok=True)
        raise jobq.SegError(f"拼接失败：{str(e)[:200]}", "fatal")

    date = str(payload.get("date") or "")
    work = {
        "id": payload.get("work_id") or f"w-{int(time.time() * 1000):x}",
        "date": date,
        "day": int(date[8:10]) if len(date) == 10 else 0,
        "mode": "ai",
        "style": payload.get("style") or "",
        "light": payload.get("light") or "",
        "dur": int(round(r["duration"])),
        "mood": payload.get("mood") or "",
        "at": _hhmm(),
        # _rebuilt 是出片期间的内部标记（重试别反复重画首帧），不用存进作品
        "segs": [{k: v for k, v in (s or {}).items() if k != "_rebuilt"} for s in shots],
        "videos": [got["url"]],
        "snapDiary": payload.get("snapDiary"),
        "snapPhotos": payload.get("snapPhotos"),
        # 人物表 / 场景表跟着作品一起存：点「再改一版」时原样带回队列，
        # 否则重出的人没有定妆图可依，脸就变了 —— 这正是最开始要解决的问题。
        "assets": {"characters": payload.get("characters") or [],
                   "scenes": payload.get("scenes") or []},
        "from": payload.get("from") or None,
        "ver": int(payload.get("ver") or 1),
    }
    # 人物库已下线：不再给谁「记一次用过」—— 这张表只属于这一片，
    # 跟着作品快照存就够了。
    saved = db.add_work(work)
    saved["_size_mb"] = r.get("size_mb")
    # 曲名跟着作品走：重出沿用上次的选择（bool true 是老数据，归一成 soft）
    saved["_bgm"] = _bgm_key_of(_bgm_file(payload.get("bgm", True)))
    return saved


# 出片编排全部在 app/domain/pipeline.py（唯一一份）。这里只把「怎么画一段 / 怎么拼接」注进去。
# 注意传的是 lambda：调用时才去 server 里取名字，走查 patch server._gen_segment 才有效。
from app.domain.pipeline import bind as _bind_pipeline
from app.domain.pipeline import run_film, run_reseg, run_stitch   # 队列入口 + 走查脚本要用

_bind_pipeline(
    storyboard_core=lambda *a, **kw: storyboard_core(*a, **kw),
    cast_of=lambda *a, **kw: _cast_of(*a, **kw),
    characters_of=lambda *a, **kw: _characters_of(*a, **kw),
    sheet_ok=lambda *a, **kw: _sheet_ok(*a, **kw),
    ensure_sheets=lambda *a, **kw: _ensure_sheets(*a, **kw),
    gen_segment=lambda *a, **kw: _gen_segment(*a, **kw),
    stitch=lambda *a, **kw: _stitch_and_save(*a, **kw),
    concurrency=lambda: SEG_CONCURRENCY,
)

jobq.bind({"film": run_film, "reseg": run_reseg, "stitch": run_stitch,
           # 幻灯片走单独一条通道（纯本地渲染，不排在 AI 片子后面）
           "slide": _run_slide_job})


_startup_lock = threading.Lock()
_startup_done = False


@app.on_event("startup")
def _startup():
    """起服务时把队列拉起来，并顺手打一行媒体占用 —— 只读，不删任何文件。

    「进行中」的任务在 db.revive_jobs 里被标成失败：进程都没了，不能装作还在跑。

    ⚠️ 必须防重入：https（8443）是另一个 uvicorn 实例，它的 lifespan 也会触发一次
    这个钩子。两条服务同时跑 `jobq.start() → db.revive_jobs()`，在**全新拷贝的库**
    上会同时去建 WAL 文件，慢的那条拿到 `attempt to write a readonly database`，
    整个进程 startup 失败退出（换台电脑第一次双击就撞上）。
    """
    global _startup_done
    with _startup_lock:
        if _startup_done:
            return
        info = jobq.start()
        _startup_done = True
    st = media.stats()
    print(f"[拾光机] 队列就绪：{info} · 媒体占用 {st['total_mb']} MB"
          f"（其中可回收 {st['reclaim_mb']} MB · 回收站 {st['trash_mb']} MB）")


# ---------------------------------------------------------------- 队列接口
# 队列接口在 app/api/queue.py（路由），跑片在 app/domain/pipeline.py（编排）
from app.api.queue import router as _queue_router

app.include_router(_queue_router)

# ---------------------------------------------------------------- 设置接口
# 首页「设置」按钮：改 Key / 模型名，写回 backend/.env 并立即生效（见 app/api/settings.py）
from app.api.settings import router as _settings_router

app.include_router(_settings_router)

# ---------------------------------------------------------------- 片内人物 / 场景的几个小动作
# 人物库已经下线，这几个接口**不存任何东西**：只做一次计算，结果由前端收在
# 这一片的人物表里（随作品快照走）。所以没有增删改查，只有三个「帮我写一句」。
@app.post("/api/sheet")
def api_sheet(body: dict):
    """给一个人画定妆图。用户主动点才花这一次钱（约几分钱）。

    不落库：地址回给前端，前端塞进本片人物表；出片时随 payload 一起进队列。
    """
    look = str(body.get("look") or "").strip()
    if not look:
        raise HTTPException(400, "先填一句外形描述，否则不知道该画成什么样")
    gender = str(body.get("gender") or "").strip()
    # 前端有可能带着一句和性别打架的旧外形（用户刚把「女」改成「男」）。
    # 这里再兜一次底：宁可改词，也不要画出一个和界面写着的人对不上的定妆图。
    if gender and _look_contradicts(look, gender):
        look = _regender(look, gender)
    try:
        url = _sheet_for(style_canon(str(body.get("style") or STYLE_DEFAULT)), look, gender)
    except jobq.SegError as e:
        raise HTTPException(502, f"定妆图没出来：{e.msg[:160]}")
    return {"ok": True, "sheet": url, "look": look}


@app.post("/api/character/look")
def api_character_look(body: dict):
    """用户手动加一个人：中文的名字/身份 → 一句英文外形 + 一句中文简介。

    为什么要模型来写：外形是出片用的英文锚，让用户自己写「a woman in her fifties」
    不现实；没有这句，这个人就没有定妆图，脸也就稳不住。
    简介是给用户看的那一行（「这个人在这片子里是谁、做了什么」），
    不带英文 —— 界面上不该让用户去读 a young woman in her twenties。
    """
    name = str(body.get("name") or "").strip()
    if not name:
        raise HTTPException(400, "先给这个人起个名字")
    gender = str(body.get("gender") or "").strip()
    role = str(body.get("role") or "").strip()
    hint = str(body.get("hint") or "").strip()[:600]
    prev = str(body.get("prev") or "").strip()[:600]
    if prev:
        # 改性别/身份时用：同一个人的外形，只改性别相关的部分。
        # 为什么不换一套全新的：用户认可的是这个人（年龄、衣服、配色），
        # 改的只是「他其实是男的」，不该顺手把人也换掉。
        system = (
            "你在改一部动画短片里同一个人的英文外形描述，只输出一个 JSON 对象："
            '{"look": "...", "note": "..."}。'
            "规则：新的性别以「新性别：」为准；年龄、服装款式、主色调尽量保留；"
            "性别变了就把 woman/man、she/he、her/his、feminine/masculine 一并改过来，"
            "并把明显属于另一性别的发型与服饰换成同风格的对应版"
            "（例如 shoulder-length hair → short cropped hair、skirt → trousers、heels → sneakers）；"
            "look 仍然是一句英文，具体到可辨认：性别、大致年龄、发型发色、上衣、下装、主色调。"
            "不写动作、机位、场景。note 是一句中文简介，说明这个人在这部片子里是谁、做了什么，"
            "不超过 30 字，不要写长相。"
        )
        user = (f"人物：{name}；新性别：{gender or '未说明'}；身份：{role or '未说明'}。\n"
                f"原来的外形描述：{prev}\n"
                f"日记里相关的一句（可能为空）：{hint or '（无）'}\n"
                "请按新性别改写这句外形描述，保留年龄、服装风格和配色。输出 JSON。")
    else:
        system = (
            "你给一部日记改编的动画短片补一个人物设定，只输出一个 JSON 对象："
            '{"look": "...", "note": "..."}。'
            "look 是一句英文外形，具体到可辨认：性别、大致年龄、发型发色、上衣、下装、主色调；"
            "不写动作、机位、场景，不写「same as before」这类空话。"
            "note 是一句中文简介，说明这个人在这部片子里是谁、做了什么，不超过 30 字；不要写长相。"
        )
        user = (f"人物：{name}；性别：{gender or '未说明'}；身份：{role or '未说明'}。\n"
                f"日记里相关的一句（可能为空）：{hint or '（无）'}\n"
                "请输出 JSON。")
    try:
        data = extract_json(llm_chat(user, system, max_tokens=400))
    except Exception as e:
        # 改写失败不能让用户卡住：本地按性别换词顶上，至少不会再画反。
        if prev and gender:
            return {"ok": True, "look": _regender(prev, gender), "note": "", "fallback": True}
        raise HTTPException(502, f"写外形失败：{str(e)[:120]}")
    look = " ".join(str(data.get("look") or "").split()).strip('"').strip()
    note = " ".join(str(data.get("note") or "").split())
    if not look:
        if prev and gender:
            return {"ok": True, "look": _regender(prev, gender), "note": "", "fallback": True}
        raise HTTPException(502, "模型没写出外形，换个人名再试一次")
    if gender and _look_contradicts(look, gender):
        look = _regender(look, gender)          # 模型偷懒没改性别词时兜底
    if not note:
        note = "、".join(x for x in (gender, role) if x) or name
    return {"ok": True, "look": look, "note": note}


@app.post("/api/scene/anchor")
def api_scene_anchor(body: dict):
    """用户手动加一个地方：把中文描述写成一句英文场景锚。

    场景锚是 i2v 之后**唯一留得住**的东西（笔触会被抹，场景要素不会），
    所以这句必须稳定、具体，不能是「a room」。
    """
    name = str(body.get("name") or "").strip()
    if not name:
        raise HTTPException(400, "先给这个地方起个名字")
    desc = str(body.get("desc") or "").strip()[:600]
    hint = str(body.get("hint") or "").strip()[:300]
    system = (
        "你只输出一句英文，描述一个场景在画面里固定不变的样子，供每一格出图复用。"
        "必须写清三件事：① 机位在哪儿、朝哪儿看（房间里 / 街道上 / 车里往外看）；"
        "② 这个空间的标志物（家具、座椅、窗、货架、路面、山脊、树）；③ 时间与光线。"
        "如果名字或描述里出现车、行驶、窗外、路上、缆车、船，就写成从车里看出去的视角："
        "interior of a coach bus with rows of seats and large side windows, "
        "outside the windows the road and ...；"
        "不要写成航拍、俯视、bird's-eye view 或没人称的公路空镜 —— "
        "那样每一格都会像从天上/缆车里往下看。"
        "不要写人物，不要写镜头运动，不要音译地名。"
        "只输出一句英文，以 A / An / The / Inside / Interior 开头，不加引号。"
    )
    user = (f"地方：{name}\n中文描述：{desc or '（没写，就按名字推）'}\n"
            f"用到它的一格画面（帮你判断人是在里面还是外面）：{hint or '（没给）'}\n"
            "请写一句英文场景锚（一句话，不加引号）。")
    try:
        anchor = llm_chat(user, system, max_tokens=200).strip().strip('"').strip()
    except Exception as e:
        raise HTTPException(502, f"写场景锚失败：{str(e)[:120]}")
    anchor = " ".join(anchor.split())
    if not anchor:
        raise HTTPException(502, "模型没写出场景锚，换个描述再试一次")
    return {"ok": True, "anchor": anchor}


CAP_MAX_CHARS = 14          # 一行字幕最多几个字（与前端 CAP_MAX 保持一致）


def _split_cap(text: str, max_len: int = CAP_MAX_CHARS) -> list[str]:
    """把一句太长的话按标点拆成几行，每行 ≤ max_len —— 一个字都不丢。

    为什么要有它：接口可能拿到 20 字（老数据、模型不听话），
    直接 `[:14]` 就是把半句话吃掉。这里拆成两行，前端再按行接受。
    """
    s = " ".join(str(text or "").split()).strip().strip("。.，,")
    if not s:
        return []
    PUNC = "，。！？；、,.!?;:："
    out: list[str] = []
    rest = s
    while len(rest) > max_len:
        cut = -1
        low = max(1, len(rest) // 2)
        for k in range(min(max_len, len(rest) - 1), low - 1, -1):
            if rest[k - 1] in PUNC:
                cut = k
                break
        if cut < 0:
            cut = max_len
        out.append(rest[:cut].strip())
        rest = rest[cut:].strip()
    if rest:
        out.append(rest)
    return [x for x in out if x]


def _cap_lines_of(raw: str, want: int) -> list[str]:
    """把模型返回的整段文本整理成若干行字幕：去编号、去引号、超长的按标点拆。"""
    out: list[str] = []
    for ln in str(raw or "").splitlines():
        ln = re.sub(r"^\s*[0-9０-９]{1,2}\s*[.、,，)）:：]\s*", "", ln)
        ln = re.sub(r"^\s*[①②③④⑤⑥⑦⑧⑨⑩]\s*", "", ln)
        ln = ln.strip().strip('"“”\'‘’')
        if not ln:
            continue
        out.extend(_split_cap(ln))
        if len(out) >= max(1, want):
            break
    return out[:max(1, want)]


@app.post("/api/shot/caption")
def api_shot_caption(body: dict):
    """按**当前**画面描述重写这一格的字幕。

    为什么必须有：字幕是拼接时烧进成片的（render.comic_overlay），
    而它只跟着分镜时的旧描述走。用户把「缆车」改成「大巴行驶在公路上」以后，
    画面换了、字幕还写着「第一次坐缆车，得意！」—— 看片的人当然觉得「还是缆车」，
    这一句比画面更能决定他判断你换了没换。

    `count` = 这一格要几条（用户拆成几行就写几行，默认 1 条）。
    多条时要求模型「接着往下说」，而不是把同一句换个说法写两遍。
    """
    desc = str(body.get("desc") or "").strip()[:300]
    if not desc:
        raise HTTPException(400, "这一段还没有画面描述")
    try:
        want = int(body.get("count") or 1)
    except (TypeError, ValueError):
        want = 1
    want = max(1, min(want, 4))
    old = str(body.get("caption") or "").strip()[:60]
    cast = [str(x).strip() for x in (body.get("cast") or []) if str(x).strip()][:3]
    scene = str(body.get("scene") or "").strip()[:40]
    if want == 1:
        system = (
            "你在给一部旅行日记动画短片写单格字幕。"
            "只输出一行中文：前半句写这一格发生了什么，后半句写当时的心情，"
            f"中间用一个「，」，总共不超过 {CAP_MAX_CHARS} 个字；不要句号、不要引号、不要解释、不要换行。"
            "只写描述里真有的东西 —— 地方、天气、道具都不能自己加；"
            "描述里没有缆车就绝对不能出现「缆车」。"
        )
        user = (f"这一格现在发生的事：{desc}\n"
                f"出场：{'、'.join(cast) or '没有人'}\n"
                f"地方：{scene or '未指定'}\n"
                f"原来的字幕（已经和画面不符了，别照抄）：{old or '（无）'}\n"
                "写一句新字幕。")
        max_tokens = 60
    else:
        system = (
            f"你在给一部旅行日记动画短片的同一格写 {want} 句字幕，它们会在这个镜头里一句一句出现。"
            f"只输出 {want} 行中文，一行一句，每行不超过 {CAP_MAX_CHARS} 个字；"
            "不要编号、不要引号、不要解释、不要空行。"
            "后一句接着前一句往下说（时间在走、动作在推进），别把同一句意思换个说法写两遍。"
            "只写描述里真有的东西 —— 地方、天气、道具都不能自己加。"
        )
        user = (f"这一格现在发生的事：{desc}\n"
                f"出场：{'、'.join(cast) or '没有人'}\n"
                f"地方：{scene or '未指定'}\n"
                f"原来的字幕（已经和画面不符了，别照抄）：{old or '（无）'}\n"
                f"写 {want} 行新字幕。")
        max_tokens = 40 * want + 20
    try:
        raw = llm_chat(user, system, max_tokens=max_tokens).strip()
    except Exception as e:
        raise HTTPException(502, f"写字幕失败：{str(e)[:120]}")
    lines = _cap_lines_of(raw, want)
    if not lines:
        raise HTTPException(502, "字幕没写出来")
    return {"ok": True, "caption": lines[0], "captions": lines, "count": len(lines)}


# ---------------------------------------------------------------- 媒体占用 / 回收
@app.get("/api/media/stats")
def media_stats():
    return {"ok": True, **media.stats()}


@app.post("/api/media/gc")
def media_gc(dry_run: bool = True, min_age_min: int = 30,
             purge_trash_days: int = 0, purge_all: bool = False):
    """收走没人引用的文件。

    purge_trash_days：顺手真删回收站里超过 N 天的整目录。默认 0 = 不动回收站 ——
    删东西这件事必须有人明确要求，不能让接口自己决定。
    purge_all：把回收站整个清空（不管新旧）。单独一个开关，不用负数当哨兵，
    这样它只会在有人明确点「全清」时触发。dry_run 下不生效。
    """
    keep = set()
    for j in db.jobs_by_status("queued", "running"):
        for s in (j.get("shots") or []):
            if isinstance(s, dict):
                keep.add(s.get("video"))
                keep.add(s.get("src"))
    keep.discard(None)
    out = media.gc(dry_run=dry_run, keep=keep, min_age_sec=max(0, min_age_min) * 60)
    if not dry_run and purge_all:
        out["purged"] = media.purge_trash(0)          # 0 天 = 全部
    elif not dry_run and purge_trash_days > 0:
        out["purged"] = media.purge_trash(int(purge_trash_days))
    return out


# ---------------------------------------------------------------- 访问口令（防止陌生人烧 API 额度）
ACCESS_CODE = CFG.get("ACCESS_CODE", "")
# 分享口令：首页「分享」按钮点一次换一个 4 位码（数字+大写字母），给朋友用。
# 和 ACCESS_CODE 并列有效 —— 轮换只影响朋友，不会把主人自己的 cookie 顶掉（V2-93）。
SHARE_CODE = ""
_SHARE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # 去掉 0/O/1/I，念出来不会听错
HTTPS_CERT = None            # (crt, key) 或 None；启动时由 make_cert 决定


def _new_share_code() -> str:
    """4 位，数字+大写字母混排（至少各一个），够局域网分享用，不在日志里出现。"""
    while True:
        code = "".join(secrets.choice(_SHARE_ALPHABET) for _ in range(4))
        if any(ch.isdigit() for ch in code) and any(ch.isalpha() for ch in code):
            return code


def _share_urls():
    """实时算分享地址：主地址取默认路由那张网卡，其余网卡列成备选。

    前端自己不拼地址 —— 它要么在 127.0.0.1 上（对别人没用），要么只能猜。
    """
    ips = make_cert.lan_ips()
    ip = ips[0] if ips else "127.0.0.1"
    port = CFG["PORT"]
    http_url = f"http://{ip}:{port}"
    https_url = f"https://{ip}:{CFG['HTTPS_PORT']}" if HTTPS_CERT else ""
    others = [f"http://{x}:{port}" for x in ips[1:]]
    return http_url, https_url, others


def _share_payload(rotate: bool, owner: bool) -> dict:
    global SHARE_CODE
    if ACCESS_CODE:
        if rotate and owner:
            SHARE_CODE = _new_share_code()
        elif not SHARE_CODE:
            SHARE_CODE = _new_share_code()
    http_url, https_url, others = _share_urls()
    lines = ["拾光机 · 我的日记", f"地址：{http_url}"]
    if ACCESS_CODE:
        lines.append(f"口令：{SHARE_CODE}")
    if https_url:
        lines.append(f"手机想录音：{https_url}（首次打开点「高级 → 继续访问」）")
    lines.append("同一 Wi-Fi 下打开" + ("；口令输一次记 30 天" if ACCESS_CODE else ""))
    return {
        "ok": True, "url": http_url, "https_url": https_url, "others": others,
        "code": SHARE_CODE if ACCESS_CODE else "",
        "rotated": bool(rotate and owner),
        "text": "\n".join(lines),
    }


class ShareReq(BaseModel):
    rotate: bool = Field(False, description="换一个新口令（会让旧分享码失效），只有主人能换")


@app.post("/api/share")
def api_share(req: ShareReq, request: Request):
    """首页「分享」按钮：返回局域网地址 + 一个真的能登进来的 4 位口令。"""
    owner = (not ACCESS_CODE) or request.cookies.get("sgj_auth") == ACCESS_CODE
    if req.rotate and not owner:
        raise HTTPException(403, "只有主人能换口令")
    return _share_payload(req.rotate, owner)


GATE_HTML = """<!doctype html><html lang=zh><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>拾光机 · 请输入口令</title><style>
body{margin:0;height:100vh;display:flex;align-items:center;justify-content:center;
  background:#FAF3E7;font-family:"Microsoft YaHei",sans-serif;}
.card{background:#fff;border:3px solid #2D2A26;border-radius:28px;
  box-shadow:6px 6px 0 #2D2A26;padding:38px 44px;text-align:center;max-width:86vw;}
h1{font-size:24px;margin:0 0 6px;color:#2D2A26;}
p{font-size:13px;color:#8E887C;margin:0 0 20px;}
input{font-size:22px;text-align:center;letter-spacing:8px;width:180px;
  border:3px solid #2D2A26;border-radius:14px;padding:10px;outline:none;background:#FFFDF6;}
button{display:block;margin:16px auto 0;font-size:15px;font-weight:700;
  background:#9ECB8B;border:3px solid #2D2A26;border-radius:14px;padding:10px 34px;
  cursor:pointer;box-shadow:4px 4px 0 #2D2A26;}
button:active{transform:translate(3px,3px);box-shadow:0 0 0;}
small{display:block;margin-top:16px;color:#B8B0A0;font-size:11px;}
</style></head><body><div class=card>
<h1>🕯️ 拾光机</h1><p>这是私人分享，请向主人要访问口令</p>
<form method=post action=/auth><input name=code type=password placeholder="口令" autofocus>
<button>进入</button></form>
<small>拾起一天，还给一天</small></div>
<script>document.querySelector("form").addEventListener("submit",function(){});</script>
</body></html>"""

if ACCESS_CODE:
    from fastapi.responses import HTMLResponse, RedirectResponse

    @app.middleware("http")
    async def access_gate(request, call_next):
        auth = request.cookies.get("sgj_auth")
        path = request.url.path
        # 两种口令并列有效：主人的固定码 + 分享码（分享码轮换不会踢掉主人）
        if auth == ACCESS_CODE or (SHARE_CODE and auth == SHARE_CODE) or path == "/auth":
            return await call_next(request)
        # 已授权过的老访客 cookie 校验失败也放行 /auth 之外的 OPTIONS 预检
        return HTMLResponse(GATE_HTML, status_code=401)

    @app.post("/auth")
    async def do_auth(request: Request):
        form = await request.form()
        code = str(form.get("code", "")).strip()
        if code and (code == ACCESS_CODE or (SHARE_CODE and code == SHARE_CODE)):
            resp = RedirectResponse("/", status_code=303)
            # cookie 存用户输入的那个码：分享码失效后，只有拿旧码的人被挡回去
            resp.set_cookie("sgj_auth", code, max_age=86400 * 30)
            return resp
        return HTMLResponse(GATE_HTML.replace("请向主人要访问口令", "口令不对，再试试"), status_code=401)

# 静态资源：前端页面 + 生成视频，全部同源挂在 /
# 首页单独接管：开发期改前端频繁，绝不能让浏览器拿旧 HTML 对着新后端（否则按钮集体失灵）
@app.get("/", include_in_schema=False)
async def index_page():
    """首页。

    前端是 index.html + css/01..08 + js/（main.js + core/* + legacy.js）。版本号取这些
    文件里最新的修改时间 —— 改了 CSS 或 JS 而没动 HTML，版本号也必须跟着变，
    否则页面看着"没生效"。
    **样式 2026-12-01 拆成了 css/*.css、脚本同日拆进 js/（含子目录）**：
    算版本号时必须把整两组都算进去。只改 `css/05-create.css` 或 `js/core/util.js`
    时若漏了它，URL 里的 v 不变，浏览器就把旧文件端上来（V2-108）。
    """
    from datetime import datetime
    from fastapi.responses import HTMLResponse

    assets = [APP_DIR / "index.html"]
    for sub, pattern in (("css", "*.css"), ("js", "**/*.js")):
        d = APP_DIR / sub
        if d.is_dir():
            assets += sorted(d.glob(pattern))
    newest = max(a.stat().st_mtime for a in assets if a.exists())
    dt = datetime.fromtimestamp(newest)
    stamp = dt.strftime("%m-%d %H:%M:%S")     # 给人看
    build_id = dt.strftime("%m%d-%H%M%S")     # 给 URL 用，无空格冒号

    html = (APP_DIR / "index.html").read_text(encoding="utf-8")
    html = html.replace("__BUILD_STAMP__", stamp).replace("__BUILD_ID__", build_id)
    return HTMLResponse(
        html,
        headers={
            "Cache-Control": "no-store, no-cache, max-age=0, must-revalidate",
            "Pragma": "no-cache",
            "Expires": "0",
        },
    )

# /data 是 SQLite 库所在目录，而下面会把 APP_DIR 整个挂到 "/" 上。
# 不加这一条，/data/shiguangji.db 会被当成静态文件直接下载。
# 路由按注册顺序匹配，这一条在 mount 之前，所以能挡住。
@app.get("/data/{path:path}", include_in_schema=False)
async def block_data_dir(path: str):
    raise HTTPException(404, "Not Found")

# js / css 必须每次向服务器确认新旧（V2-128）：index.html 上的版本参数只盖到
# main.js 那一层 —— 模块内部互相 import 的 js/legacy.js、js/features/* 等的
# URL 上没有版本号，浏览器按「启发式缓存」（大约按文件多久没改过的 10% 算保鲜期）
# 会直接端上旧文件：HTML 是新的（按钮在），JS 是旧的（点了没反应）。
# no-cache 的含义是「可以存，但每次用之前必须问一次」：没变就是 304（很快），
# 变了才真下载。这条路同样要注册在 mount("/") 之前。
def _asset_no_cache(root, path: str):
    f = (root / path).resolve()
    if not f.is_file() or not str(f).startswith(str(root.resolve()) + os.sep):
        raise HTTPException(404, "Not Found")
    return FileResponse(f, headers={"Cache-Control": "no-cache"})

@app.get("/js/{path:path}", include_in_schema=False)
def js_no_cache(path: str):
    return _asset_no_cache(APP_DIR / "js", path)

@app.get("/css/{path:path}", include_in_schema=False)
def css_no_cache(path: str):
    return _asset_no_cache(APP_DIR / "css", path)

app.mount("/media", StaticFiles(directory=str(MEDIA_DIR)), name="media")
# 曲库静态文件：前端「配乐」选择器的试听直接打 /assets/bgm_<k>.m4a
app.mount("/assets", StaticFiles(directory=str(BACKEND_DIR / "assets")), name="assets")
app.mount("/", StaticFiles(directory=str(APP_DIR), html=True), name="app")

_https_started = False


def _start_https(crt, key) -> bool:
    """在后台线程里再开一条 https（默认 8443）：http 8000 一点不动，只多一个入口。

    为什么不在 startup 事件里起：那个事件对每条 https 都会触发一次，
    在这里起会自己调自己（无限递归）。只从 __main__ 起，且加开关防重入。
    """
    global _https_started
    if _https_started:
        return True
    try:
        import uvicorn
        _cfg = uvicorn.Config(app, host="0.0.0.0", port=int(CFG["HTTPS_PORT"]),
                              ssl_certfile=str(crt), ssl_keyfile=str(key),
                              log_level="warning")
        _srv = uvicorn.Server(_cfg)          # capture_signals 在非主线程会自动跳过
        threading.Thread(target=_srv.run, name="sgj-https", daemon=True).start()
        _https_started = True
        return True
    except Exception as e:
        print(f"  [!] https 没起来：{e}")
        return False


if __name__ == "__main__":
    import uvicorn
    print(f"""
  ┌─────────────────────────────────────────────┐
  │  拾光机后端已启动                              │
  │  页面：    http://127.0.0.1:{CFG['PORT']}                    │
  │  API Key：{CFG.get('_KEY_SOURCE', '未配置')}  │
  └─────────────────────────────────────────────┘""")
    lan = CFG.get("LAN_SHARE", "1") == "1"
    host = "0.0.0.0" if lan else "127.0.0.1"
    if lan:
        try:
            import socket
            _s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            _s.connect(("223.5.5.5", 80))
            ip = _s.getsockname()[0]; _s.close()
        except Exception:
            ip = "本机局域网IP"
        print(f"  分享给朋友：http://{ip}:{CFG['PORT']} （口令：{ACCESS_CODE or '无'}）")
        # 手机录音要安全上下文：http+IP 永远拿不到麦克风，另开一条 https 兜住
        if CFG.get("HTTPS", "1") == "1":
            HTTPS_CERT = make_cert.ensure_cert(quiet=True)
            if HTTPS_CERT and _start_https(*HTTPS_CERT):
                print(f"  手机录音用：https://{ip}:{CFG['HTTPS_PORT']} "
                      f"（自签证书，首次打开点「高级 → 继续访问」）")
            else:
                print("  [!] https 未启用，手机通过 IP 访问时无法录音（可用「＋ 加语音」传录音）")
    uvicorn.run(app, host=host, port=int(CFG["PORT"]))
