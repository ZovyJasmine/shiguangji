# -*- coding: utf-8 -*-
"""
拾光机 · 出片队列
=================
以前「逐段出片 → 拼接」全写在浏览器里：`app.js` 的 makeAI 一个 for 循环跑到底。
一档片子 4 段要一两分钟，中途刷新或关掉页面，进度就全没了 —— 用户看到的是
「我生成的作品不见了」。

这里把编排搬到服务端：

  * **单 worker 串行**。单人单机场景，同时只有一个万相任务 + 一个 ffmpeg，
    既省钱又和「全成功才出片」的口径一致。
  * **状态落库**（db.job）。服务重启后：排队中的接着跑，进行中的如实标失败
    （进程都没了，不能装作还在跑），已出的段留在 state 里，重试从断点续。
  * **单段自动重试**。失败只补那一段，已成功的不重做、不重复扣费。
    每段最多再补 2 次（共 3 次尝试）：第 1 次等 3 秒原样重试（多半是限流抖动），
    第 2 次等 10 秒并把 prompt 收敛一版（失败常见原因是撞内容审核，
    原样重发基本再撞一次）。重试次数是硬上限，UI 上如实显示「1/2」。
  * **可取消**。每次调模型前先看一眼状态，取消了就不再往下跑。

具体「怎么生成一段」由 server.py 通过 `bind()` 注进来（那里有 API Key、提示词、
抽帧、拼接的全部上下文）。queue.py 只管「按顺序跑、失败重试、进度写回库」，
不 import server，避免循环依赖。
"""
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import db

# 每段最多再补 2 次；第 1 次 3 秒后原样重试，第 2 次 10 秒后收敛 prompt 再试
MAX_ATTEMPTS = 3
DELAYS = [3, 10]

_handlers: dict = {}
_threads: list = []
_wake = threading.Event()
_stop = False
_cur: str = ""
_lock = threading.Lock()

# 队列分两条通道：
#   film  —— 出片 / 重出 / 拼接（会调模型，一条一条来，省钱也不抢额度）
#   slide —— 幻灯片（纯本地 ffmpeg，不花钱），单开一条，不排在 AI 片子后面
# 两条通道共用同一张 job 表、同一套状态与停止/重试口径，用户看到的是同一条队列。
LANE_SLIDE = "slide"
LANE_FILM = "film"


class JobCanceled(Exception):
    """用户取消了整条任务。"""


class SegError(Exception):
    """某一段生成失败。kind 决定还能不能重试：

    retry   —— 429 / 5xx / 超时 / 网络断：等一会儿原样重试就行
    content —— 撞了内容审核或参数问题：原样重发大概率再撞，只能收敛 prompt 试一次
    fatal   —— 没 Key、余额不足、文件不存在之类：重试也没用，直接判失败
    """

    def __init__(self, msg: str, kind: str = "retry"):
        super().__init__(msg)
        self.msg = str(msg)
        self.kind = kind


class Ctx:
    """跑一条任务时的进度面板：所有「让用户看见」的写操作都从这里过。"""

    def __init__(self, job: dict):
        self.id = job["id"]
        self.kind = job["kind"]
        self.payload = job.get("payload") or {}
        self.shots = list(job.get("shots") or [])
        self.total = int(job.get("total") or 0) or len(self.shots)
        self.canceled = False
        self.fail_index = -1          # 最后失败的那一段（兼容老的单段语义）
        self.failures: list[int] = []  # 并发跑时可能有多段失败
        self._lock = threading.RLock()
        self._done = 0
        # 进度条文案前缀。整片出片是「并发出片中」，批量重出是「并发重出中」——
        # 只换这几个字，别让用户以为又一次从第 1 段从头开始。
        self.label = "并发出片中"

    # ---- 状态
    def stage(self, text: str, progress: int | None = None) -> None:
        kw = {"stage": text}
        if progress is not None:
            kw["progress"] = int(progress)
        db.update_job(self.id, **kw)

    def patch_shot(self, i: int, **kw) -> None:
        """并发安全地改一段。

        关键点：**原地改 self.shots[i]，不要替换 self.shots**。
        所有工作线程共享同一份 dict，原地更新后大家立刻都看得到
        （例如刚画好的首帧图 frame）；写库也在锁内做，避免两次写互相覆盖。
        """
        with self._lock:
            if 0 <= i < len(self.shots) and isinstance(self.shots[i], dict):
                self.shots[i].update(kw)
                db.update_job(self.id, shots=self.shots)

    def set_shots(self, shots: list) -> None:
        with self._lock:
            self.shots = list(shots or [])
            db.update_job(self.id, shots=self.shots, total=len(self.shots))

    def mark_failed(self, i: int) -> None:
        with self._lock:
            self.fail_index = i
            if i not in self.failures:
                self.failures.append(i)

    def tick_done(self, note: str = "") -> int:
        """一段跑完（成功或失败都算）：推一次进度，文案不会被并发线程互相覆盖。"""
        with self._lock:
            self._done += 1
            done = self._done
        total = self.total or len(self.shots) or 1
        tail = f" · {note}" if note else ""
        self.stage(f"{self.label} · 已完成 {done}/{total}{tail}", min(done, total))
        return done

    def attempts(self, n: int) -> None:
        """当前这一段已经试了几次（0 = 第一次）。"""
        if n:
            self._set(attempts=int(n))

    def _set(self, **kw) -> None:
        db.update_job(self.id, **kw)

    # ---- 取消
    def check_cancel(self) -> None:
        if self.canceled:
            raise JobCanceled()
        j = db.get_job(self.id)
        if not j or j["status"] == "canceled":
            self.canceled = True
            raise JobCanceled()

    def sleep(self, sec: float) -> None:
        """可打断的等待：取消之后不必干等到重试时间。"""
        end = time.time() + max(0.0, sec)
        while time.time() < end:
            self.check_cancel()
            time.sleep(0.25)

    def retrying(self, i: int, n: int, cap: int, delay: int, reason: str) -> None:
        self.patch_shot(i, state="retry",
                        stateText=f"第 {i + 1} 段没出来 · 自动重试 {n}/{cap} · 约 {delay} 秒后（只补这一段）")
        self.stage(f"第 {i + 1} 段自动重试 {n}/{cap} · 已出的段都留着", i)
        self._set(attempts=n)


def attempt(ctx: Ctx, i: int, fn, cap: int = MAX_ATTEMPTS):
    """跑一段，失败自动重试。

    fn(attempt_no) 每次尝试都会被重新调用：0/1 是原样重试，2 是收敛版 prompt。
    """
    last: Exception | None = None
    for n in range(cap):
        ctx.check_cancel()
        ctx.attempts(n)
        try:
            return fn(n)
        except SegError as e:
            last = e
            if e.kind == "fatal" or n + 1 >= cap:
                ctx.mark_failed(i)
                raise
            delay = 1 if e.kind == "content" else DELAYS[min(n, len(DELAYS) - 1)]
            ctx.retrying(i, n + 1, cap - 1, delay, e.msg)
            ctx.sleep(delay)
    raise last or SegError("未知失败")


def run_parallel(ctx: Ctx, todo: list, fn, concurrency: int = 4) -> dict:
    """并发跑待办段。

    todo 是段号列表，fn(i) 负责把第 i 段做出来（内部照旧带自动重试）。

    口径：**任何一段失败都不打断其他段**。钱已经花了，让剩下的跑完，
    失败的段留给 retry 单独补（已出的段不重做，见 run_film 里的沿用判断）。
    并发时"全成功才出片"这条仍然成立 —— 收尾由调用方看 ctx.failures 决定。
    """
    results: dict = {}
    todo = list(todo or [])
    if not todo:
        return results

    limit = max(1, min(int(concurrency or 1), len(todo)))
    pool = ThreadPoolExecutor(max_workers=limit, thread_name_prefix="sgj-seg")
    canceled = False
    try:
        futs = {pool.submit(fn, i): i for i in todo}
        for f in as_completed(futs):
            i = futs[f]
            try:
                results[i] = f.result()
                ctx.tick_done()
            except JobCanceled:
                canceled = True
                ctx.canceled = True
                raise
            except SegError as e:
                ctx.mark_failed(i)
                ctx.patch_shot(i, state="fail",
                               stateText=f"这一段没出来：{e.msg[:40]}")
                ctx.tick_done()
            except Exception as e:                     # 兜底：别让一段打垮整条
                ctx.mark_failed(i)
                ctx.patch_shot(i, state="fail", stateText="这一段出错了")
                ctx.tick_done()
    finally:
        try:
            pool.shutdown(wait=not canceled, cancel_futures=canceled)
        except TypeError:                              # 老 Python 没有 cancel_futures
            pool.shutdown(wait=not canceled)
    return results


# ---------------------------------------------------------------- 绑定与生命周期
def bind(handlers: dict) -> None:
    """server.py 启动时把「怎么跑一条任务」注进来：
    {"film": fn, "reseg": fn, "stitch": fn, "slide": fn}。"""
    _handlers.clear()
    _handlers.update(handlers or {})


def start(handlers: dict | None = None) -> dict:
    global _stop
    if handlers:
        bind(handlers)
    info = db.revive_jobs()
    with _lock:
        if any(t and t.is_alive() for t in _threads):
            return {"ok": True, "worker": "already", **info}
        _stop = False
        _threads.clear()
        plan: list = []
        if LANE_SLIDE in _handlers:
            plan.append((LANE_SLIDE, (LANE_SLIDE,)))
            others = tuple(k for k in _handlers if k != LANE_SLIDE)
            if others:
                plan.append((LANE_FILM, others))
        else:
            plan.append((LANE_FILM, tuple(_handlers) or None))
        for name, kinds in plan:
            t = threading.Thread(target=_loop, args=(kinds,),
                                 name=f"sgj-queue-{name}", daemon=True)
            t.start()
            _threads.append(t)
    return {"ok": True, "worker": "started", "lanes": len(_threads), **info}


def stop() -> None:
    global _stop
    _stop = True
    _wake.set()


def enqueue(kind: str, payload: dict, total: int = 0, job_id: str | None = None,
            stage: str = "排队中") -> dict:
    jid = job_id or f"j-{int(time.time() * 1000):x}"
    job = db.create_job(jid, kind, payload, total=total, stage=stage)
    _wake.set()
    return job


def cancel_text(kind: str) -> str:
    """「已取消」这句话得按任务类型说：幻灯片没有「段」，说的是「没存进作品」。"""
    if kind == "slide":
        return "已取消 · 没存进作品，重新点一次「创 作」就行"
    return "已取消 · 已出的段都留着"


def cancel(job_id: str) -> dict:
    j = db.get_job(job_id)
    if not j:
        return {"ok": False, "error": "没有这条任务"}
    if j["status"] in ("done", "failed", "canceled"):
        return {"ok": True, "job": j, "note": "已经结束了"}
    db.update_job(job_id, status="canceled", stage=cancel_text(j["kind"]),
                  error=j.get("error") or "")
    return {"ok": True, "job": db.get_job(job_id)}


def retry(job_id: str) -> dict:
    """把一条失败/取消的任务重新排队。已出的段留在 shots 里，worker 会跳过它们。"""
    j = db.get_job(job_id)
    if not j:
        return {"ok": False, "error": "没有这条任务"}
    if j["status"] not in ("failed", "canceled"):
        return {"ok": False, "error": "这条还没结束，不用重试"}
    db.update_job(job_id, status="queued", stage="已重新排队 · 只补没出来的段",
                  error="", attempts=0)
    _wake.set()
    return {"ok": True, "job": db.get_job(job_id)}


def list_jobs(limit: int = 20, active_only: bool = False) -> list:
    if active_only:
        return db.jobs_by_status("queued", "running")
    return db.recent_jobs(limit)


def active_job(kind: str | None = None, date: str | None = None) -> dict | None:
    for j in db.jobs_by_status("queued", "running"):
        p = j.get("payload") or {}
        if kind and j["kind"] != kind:
            continue
        if date and p.get("date") != date:
            continue
        return j
    return None


# ---------------------------------------------------------------- worker
def _loop(kinds=None) -> None:
    global _cur
    while not _stop:
        job = db.next_queued_job(kinds)
        if not job:
            _wake.wait(2.0)
            _wake.clear()
            continue
        if not db.claim_job(job["id"]):
            continue
        _cur = job["id"]
        _run(db.get_job(job["id"]) or job)
        _cur = ""
    _cur = ""


def _run(job: dict) -> None:
    h = _handlers.get(job["kind"])
    ctx = Ctx(job)
    if not h:
        db.finish_job(job["id"], "failed", stage="没有这个任务类型",
                      error=f"未知任务类型 {job['kind']}")
        return
    try:
        db.update_job(job["id"], stage="开工了", attempts=0)
        h(job, ctx)
        j = db.get_job(job["id"]) or {}
        if j.get("status") == "canceled":
            return
        db.finish_job(job["id"], "done", stage="好了", progress=ctx.total or 1)
    except JobCanceled:
        db.finish_job(job["id"], "canceled", stage=cancel_text(job["kind"]))
    except SegError as e:
        stage = f"第 {ctx.fail_index + 1} 段没出来" if ctx.fail_index >= 0 else "没做出来"
        db.finish_job(job["id"], "failed", stage=stage, error=e.msg)
    except Exception as e:                       # 兜底：别让 worker 被一条任务打死
        db.finish_job(job["id"], "failed", stage="出错了", error=str(e)[:400])
