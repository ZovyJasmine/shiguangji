# -*- coding: utf-8 -*-
"""
出片队列接口（入队 / 查进度 / 取消 / 重试）
==========================================
只有参数校验与「防重复扣费」判断，真正的跑片在 app/domain/pipeline.py，
队列本身在 jobq.py。搬出来以后 server.py 只剩「拼装 app」。
"""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

import hashlib
import json

import db
import jobq
from app.config import API_KEY

router = APIRouter()

# 允许入队的类型。slide = 幻灯片（纯本地渲染，不调模型，走单独一条通道）。
KINDS = ("film", "reseg", "stitch", "slide")


def _input_sig(payload: dict) -> str:
    """这一条任务「按什么内容做的」的指纹。

    防重复扣费靠它：同一天、同风格，但**日记改过了**，那就是一条新片子，
    不能再把正在跑的那条旧任务返回来（用户写完新日记点创作，却看到旧片子
    在跑 —— 那是真事）。反过来，连点两下拿到的指纹一样，还是复同一条。
    """
    keys = ("style", "light", "duration", "blocks", "characters", "scenes")
    h = hashlib.sha1()
    for k in keys:
        h.update(k.encode())
        h.update(json.dumps(payload.get(k), ensure_ascii=False,
                            sort_keys=True, default=str).encode())
    return h.hexdigest()[:16]


class QueueIn(BaseModel):
    kind: str = Field("film", description="film（整条）/ reseg（单段重出）/ stitch（只拼接）/ slide（幻灯片）")
    date: str = ""
    mood: str = "治愈"
    style: str = "日系动画"
    duration: int = 15
    date_label: str = ""
    world: str = ""
    blocks: list = Field(default_factory=list, description="日记块序列；没有分镜时用它排分镜")
    shots: list = Field(default_factory=list, description="逐段信息：kind/no/desc/caption/dur/video/src")
    characters: list = Field(default_factory=list,
                             description="人物表：id/name/gender/role/look/sheet；每镜用 cast 引用 id")
    scenes: list = Field(default_factory=list,
                         description="场景表：id/name/desc/anchor；每镜用 scene 引用 id")
    index: int = Field(0, description="reseg 时：重出第几段")
    indexes: list = Field(default_factory=list,
                          description="reseg 时：要重出的段号列表（多选批量）；给了它就以它为准")
    revised: int = Field(0, description="reseg 时：这次重出对应的修订号，防错位")
    from_id: str = ""
    ver: int = 1
    work_id: str = ""
    snapDiary: list | None = None
    snapPhotos: list | None = None
    # 幻灯片用：配乐与每张照片停留秒数（与 /api/render/slide 同一套口径）
    bgm: str = "soft"
    photo_sec: float = 3.0
    force: bool = Field(False, description="True = 即使同一天同风格正在跑也新建一条")


@router.post("/api/queue/enqueue")
def queue_enqueue(req: QueueIn):
    """入队。前端点一次「创 作」就是这里。

    防重复扣费：同一天同风格**同样的内容**已经在排队/在跑时，再做一次直接回到
    那条任务，不会再新建一条（连点两下不会双倍花钱）。日记改过了就算新内容，
    照常新建 —— 用户要的就是「按新日记再做一条」。
    """
    if not API_KEY and req.kind in ("film", "reseg"):
        raise HTTPException(401, "未配置 DASHSCOPE_API_KEY")
    if req.kind not in KINDS:
        raise HTTPException(400, f"未知任务类型 {req.kind}")
    if req.kind == "film" and not req.shots and not req.blocks:
        raise HTTPException(400, "内容为空：先写两句日记吧")
    if req.kind == "reseg" and not req.shots:
        raise HTTPException(400, "缺少分段信息")
    if req.kind == "slide":
        if not req.blocks:
            raise HTTPException(400, "内容为空：先写两句日记吧")
        if not any(b.get("type") == "text" and str(b.get("value") or "").strip()
                   for b in req.blocks if isinstance(b, dict)):
            raise HTTPException(400, "先写两句吧 —— 短片里总得有你的文字")

    payload = req.model_dump()
    if req.kind == "slide":
        # 幻灯片没有风格这回事（QueueIn 的默认值是给出片用的），别带进队列卡片
        payload["style"] = ""
        payload["light"] = ""
        payload["duration"] = 0
    sig = _input_sig(payload)
    payload["in_sig"] = sig

    if req.kind in ("film", "slide") and not req.force:
        cur = jobq.active_job(req.kind, req.date)
        if cur and (cur.get("payload") or {}).get("in_sig") == sig:
            return {"ok": True, "job": cur, "reused": True,
                    "note": "这一条正在做，直接接着看进度（没有重复扣费）"}

    if req.kind == "film" and req.shots:
        payload["total"] = len(req.shots)
    stage = "准备拼接" if req.kind == "stitch" else "排队中"
    job = jobq.enqueue(req.kind, payload, total=len(req.shots) if req.shots else 0,
                       stage=stage)
    return {"ok": True, "job": job, "reused": False}


@router.get("/api/queue/jobs")
def queue_jobs(limit: int = 20, active: bool = False):
    jobs = jobq.list_jobs(limit=limit, active_only=active)
    return {"ok": True, "jobs": jobs,
            "active": len([j for j in jobs if j["status"] in ("queued", "running")])}


@router.get("/api/queue/job/{job_id}")
def queue_job(job_id: str):
    j = db.get_job(job_id)
    if not j:
        raise HTTPException(404, "没有这条任务")
    j["work"] = db.get_work(j["work_id"]) if j.get("work_id") else None
    return {"ok": True, "job": j}


@router.delete("/api/queue/job/{job_id}")
def queue_cancel(job_id: str):
    return jobq.cancel(job_id)


@router.delete("/api/queue/job/{job_id}/record")
def queue_remove_record(job_id: str):
    """从队列列表里删掉一条已结束任务的记录。

    只删 job 行，不删作品、不删已经生成的片段 —— 那些由 work / media 的引用关系管。
    还在排队/在跑的任务必须先停止：否则删了行，worker 手里还拿着它，状态会写不回去。
    """
    j = db.get_job(job_id)
    if not j:
        raise HTTPException(404, "没有这条任务")
    if j["status"] in ("queued", "running"):
        raise HTTPException(409, "这一条还在做，先停止再删记录")
    db.delete_job(job_id)
    return {"ok": True, "deleted": job_id}


@router.post("/api/queue/job/{job_id}/retry")
def queue_retry(job_id: str):
    return jobq.retry(job_id)


