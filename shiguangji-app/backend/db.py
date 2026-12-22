# -*- coding: utf-8 -*-
"""
拾光机 · 数据层（SQLite）
=========================
前端原本把日记/块序列/作品全放在浏览器 localStorage，换个浏览器或清缓存就全丢。
这里把它们搬到服务端，库文件在 `shiguangji-app/data/shiguangji.db`。

两张表：

  job(id, kind, status, stage, progress, total, attempts, payload, state,
      work_id, video_url, error, created_at, updated_at)
    出片队列。和 work 一样放在库里而不是内存：服务重启之后排队的还能接着跑，
    「进行中」的能如实标成失败而不是凭空消失。

  diary(date, blocks, mood, updated_at)
    date    'YYYY-MM-DD'，一天一条（主键）。v0.8 之前是 `day 1..31`，
            只能表示「几号」，一翻月就串：10 月 5 号和 11 月 5 号是同一行。
    blocks  有序块序列的 JSON：`[{"type":"text","value":"…"},{"type":"img","id":"…","src":"…"}]`
    mood    心情标签，可空

  work(id, cid, date, day, mode, style, dur, mood, at, videos, snap_diary, snap_photos,
       shots, from_id, ver, origin, created_at)
    一条作品 = 一次生成。`videos` 是地址数组的 JSON。
    `shots` 是逐段信息（kind/no/desc/caption/dur/video/src）——「再改一版」要靠它
    把上次的片段带回来，只重出改过的那一段。`from_id` 指向改自哪条，`ver` 是第几版。
    `date` 是作品对应哪一天的日记（'YYYY-MM-DD'）；`day` 是同日期的「几号」，
    留着是给旧代码和旧数据兜底，新写入两边都会填。
    `cid` 是前端生成的稳定 id（'w-xxx'）。`id` 是自增 rowid，但写入是整表替换
    （DELETE → INSERT），rowid 每次都会变，拿它当作品身份，播放页刷新一下就换了个人。
    `snap_diary` / `snap_photos` 是生成当时的素材快照（E-4）：
      日记改过之后，作品里放的仍是当时那几句；
      照片删了之后，作品里仍能看到当时用的是哪几张。

设计取舍：
- **不用 ORM**。这个项目就两张表，sqlite3 标准库足够，少一个依赖少一个坑。
- **写入用整条替换**（日记按天、作品按整表）。本项目是单人单机演示，没有并发写，
  整条替换比做增量 diff 简单且不会出现「某次部分更新丢了」。作品总量在几十条量级，
  整表替换的 JSON 也就几十 KB。
- **blocks 存 JSON 字符串**，不拆成行。拆开就得管顺序、管级联删除，收益为零。
- **老库自动迁移**（_migrate）：`day` 是整数主键的表会被重建成 `date` 主键，
  按迁移当天的年月还原成真实日期；作品表补一列 `date`。
"""
import json
import sqlite3
import threading
import uuid
from datetime import datetime, timedelta
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
APP_DIR = BACKEND_DIR.parent
DATA_DIR = APP_DIR / "data"
DB_PATH = DATA_DIR / "shiguangji.db"

# sqlite3 的连接对象默认不能跨线程使用；uvicorn 是多线程处理请求的，
# 所以用「每个线程一个连接」而不是全局共享一个连接。
_local = threading.local()

# 并发出片后，多段会同时写进度。SQLite 同一时刻只允许一个写者，
# 这里用一把进程级写锁串行化写操作：比单靠 busy_timeout 重试更可控，
# 也不会出现「拿到锁又在等锁」的僵死。
_WRITE_LOCK = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS diary (
    date       TEXT    PRIMARY KEY,
    blocks     TEXT    NOT NULL DEFAULT '[]',
    mood       TEXT,
    updated_at TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS work (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    cid         TEXT,
    date        TEXT,
    day         INTEGER NOT NULL,
    mode        TEXT    NOT NULL DEFAULT 'slide',
    style       TEXT,
    dur         INTEGER,
    mood        TEXT,
    at          TEXT,
    videos      TEXT    NOT NULL DEFAULT '[]',
    snap_diary  TEXT,
    snap_photos TEXT,
    shots       TEXT,
    from_id     TEXT,
    ver         INTEGER NOT NULL DEFAULT 1,
    origin      TEXT    NOT NULL DEFAULT 'client',
    light       TEXT,
    assets      TEXT,
    created_at  TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS job (
    id         TEXT    PRIMARY KEY,
    kind       TEXT    NOT NULL,              -- film（整条）/ reseg（单段重出）/ stitch（只拼接）
    status     TEXT    NOT NULL,              -- queued | running | done | failed | canceled
    stage      TEXT,                          -- 一句话进度，直接显示给用户
    progress   INTEGER NOT NULL DEFAULT 0,
    total      INTEGER NOT NULL DEFAULT 0,
    attempts   INTEGER NOT NULL DEFAULT 0,    -- 当前这一段已经试了几次
    payload    TEXT,                          -- 入队时的全部输入
    state      TEXT,                          -- 运行中的分段状态（每段的 video/state）
    work_id    TEXT,
    video_url  TEXT,
    error      TEXT,
    created_at TEXT    NOT NULL,
    updated_at TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_work_day ON work(day);
CREATE INDEX IF NOT EXISTS idx_job_status ON job(status, created_at);
"""


def _migrate(conn: sqlite3.Connection) -> None:
    """把 v0.8 之前「按几号存」的老库升级成「按真实日期存」。

    老库的 diary 主键是 `day INTEGER`，SQLite 的 INTEGER PRIMARY KEY 是 rowid 别名，
    塞不进 '2026-11-05' 这种字符串，只能重建表再搬数据。
    老数据没有年月，只能按迁移当天的年月还原 —— 这是唯一合理的猜测，
    这些数据本来也都在当月。`ym` 里存下来，作品表补 date 列时用同一套年月。
    """
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(diary)")}
    if "date" not in cols and "day" in cols:
        ym = datetime.now().strftime("%Y-%m")
        conn.executescript(
            """
            ALTER TABLE diary RENAME TO diary_old;
            CREATE TABLE diary (
                date       TEXT    PRIMARY KEY,
                blocks     TEXT    NOT NULL DEFAULT '[]',
                mood       TEXT,
                updated_at TEXT    NOT NULL
            );
            """
        )
        conn.execute(
            f"""
            INSERT INTO diary (date, blocks, mood, updated_at)
            SELECT '{ym}-' || printf('%02d', day), blocks, mood, updated_at
            FROM diary_old
            """
        )
        conn.execute("DROP TABLE diary_old")
        conn.commit()

    wcols = {r["name"] for r in conn.execute("PRAGMA table_info(work)")}
    if "date" not in wcols:
        conn.execute("ALTER TABLE work ADD COLUMN date TEXT")
        # 作品行有 created_at（真实生成时间），年月从那里拿最准
        conn.execute(
            """
            UPDATE work
               SET date = substr(created_at, 1, 7) || '-' || printf('%02d', day)
             WHERE date IS NULL
            """
        )
        conn.commit()

    # E-4：作品的稳定身份。老作品没有 cid 就按行补一个，格式和前端一致（w-xxx），
    # 这样播放页拿到的 id 不会因为「整表替换」而变。
    if "cid" not in wcols:
        conn.execute("ALTER TABLE work ADD COLUMN cid TEXT")
        rows = conn.execute("SELECT id FROM work WHERE cid IS NULL").fetchall()
        for r in rows:
            conn.execute("UPDATE work SET cid = ? WHERE id = ?", (f"w-legacy-{r['id']}", r["id"]))
        conn.commit()
        wcols = {r["name"] for r in conn.execute("PRAGMA table_info(work)")}

    # D-17：逐段信息 + 版本链。shots 用来「再改一版」时把上次的片段带回来，
    # 只重出改过的那一段；from_id/ver 让新版本指回原来那条，旧片不覆盖。
    for col, ddl in (
        ("shots", "ALTER TABLE work ADD COLUMN shots TEXT"),
        ("from_id", "ALTER TABLE work ADD COLUMN from_id TEXT"),
        ("ver", "ALTER TABLE work ADD COLUMN ver INTEGER NOT NULL DEFAULT 1"),
        ("origin", "ALTER TABLE work ADD COLUMN origin TEXT NOT NULL DEFAULT 'client'"),
        # 光影包（暖光日常 / 逆光青春）：日系动画档下的次级选项。
        # 单独成列而不是拼进 style，是因为「风格」决定要不要整条重出，
        # 而光和风格是两个维度，混在一个字符串里会让比对逻辑变脏。
        ("light", "ALTER TABLE work ADD COLUMN light TEXT"),
        # 这部片子用了哪些人物、哪些场景（JSON：{"characters":[…],"scenes":[…]}"）。
        # 「再改一版」要把它们原样带回队列，否则重出时人物锚就断了 ——
        # 用户看到的是「改一个字，脸就变了」。
        ("assets", "ALTER TABLE work ADD COLUMN assets TEXT"),
    ):
        if col not in wcols:
            conn.execute(ddl)
    conn.commit()

    # 索引放在迁移之后建：老库这时候才保证有 date / cid 列
    conn.execute("CREATE INDEX IF NOT EXISTS idx_work_date ON work(date)")
    # 人物库 / 场景库已下线（改回「按每段日记判、片内归并」）。
    # 老库里留着这张表会让人以为还在用，直接拆掉；作品表里的 assets 快照不受影响，
    # 历史作品照样能「再改一版」。
    conn.execute("DROP TABLE IF EXISTS asset")
    conn.commit()


def _conn() -> sqlite3.Connection:
    """取当前线程的连接，没有就建一个并确保表存在。"""
    conn = getattr(_local, "conn", None)
    if conn is None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(DB_PATH), check_same_thread=False, timeout=15.0)
        conn.row_factory = sqlite3.Row
        # 并发出片必需：WAL 让读不阻塞写，busy_timeout 兜住瞬时竞争。
        # 不开 WAL 时多线程写会直接抛 "database is locked"。
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA busy_timeout=10000")
        except sqlite3.Error:
            pass
        conn.executescript(SCHEMA)
        _migrate(conn)
        conn.commit()
        _local.conn = conn
    return conn


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _dumps(v) -> str:
    return json.dumps(v if v is not None else [], ensure_ascii=False)


def _loads(s, default):
    if not s:
        return default
    try:
        return json.loads(s)
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------- 日记
def upsert_diary(date: str, blocks, mood: str | None = None) -> dict:
    """写入/覆盖某一天的块序列与心情。date 是 'YYYY-MM-DD'。"""
    date = str(date)
    conn = _conn()
    conn.execute(
        """
        INSERT INTO diary (date, blocks, mood, updated_at) VALUES (?, ?, ?, ?)
        ON CONFLICT(date) DO UPDATE SET
            blocks     = excluded.blocks,
            mood       = excluded.mood,
            updated_at = excluded.updated_at
        """,
        (date, _dumps(blocks), mood, _now()),
    )
    conn.commit()
    return {"date": date, "blocks": blocks, "mood": mood}


def get_diary(date: str) -> dict | None:
    row = _conn().execute("SELECT * FROM diary WHERE date = ?", (str(date),)).fetchone()
    return _row_to_diary(row) if row else None


def delete_diary(date: str) -> bool:
    conn = _conn()
    cur = conn.execute("DELETE FROM diary WHERE date = ?", (str(date),))
    conn.commit()
    return cur.rowcount > 0


def all_diaries() -> dict:
    """返回 {'YYYY-MM-DD': {blocks, mood, updated_at}}，日期串直接当键给前端。"""
    rows = _conn().execute("SELECT * FROM diary ORDER BY date").fetchall()
    return {r["date"]: _row_to_diary(r) for r in rows}


def _row_to_diary(r) -> dict:
    return {
        "date": r["date"],
        "blocks": _loads(r["blocks"], []),
        "mood": r["mood"],
        "updated_at": r["updated_at"],
    }


# ---------------------------------------------------------------- 作品
def _insert_work(conn: sqlite3.Connection, w: dict, origin: str = "client") -> str:
    date = str(w.get("date") or "")
    if len(date) != 10:
        # 老前端只发 day（几号）：按今天所在的年月补一个，别让它变成空作品
        date = datetime.now().strftime("%Y-%m-") + f"{int(w.get('day') or 0):02d}"
    day = int(w.get("day") or date[8:10])
    cid = w.get("id") or w.get("cid") or None
    conn.execute(
        """
        INSERT INTO work (cid, date, day, mode, style, light, dur, mood, at, videos,
                          snap_diary, snap_photos, shots, from_id, ver, origin,
                          assets, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            cid,
            date,
            day,
            w.get("mode") or "slide",
            w.get("style"),
            w.get("light"),
            w.get("dur"),
            w.get("mood"),
            w.get("at"),
            _dumps(w.get("videos") or []),
            _dumps(w.get("snapDiary")) if w.get("snapDiary") is not None else None,
            _dumps(w.get("snapPhotos")) if w.get("snapPhotos") is not None else None,
            _dumps(w.get("segs")) if w.get("segs") is not None else None,
            w.get("from") or w.get("from_id"),
            int(w.get("ver") or 1),
            origin,
            _dumps(w.get("assets")) if w.get("assets") is not None else None,
            _now(),
        ),
    )
    return cid or ""


def replace_works(works: list, keep_server_sec: int = 600) -> int:
    """前端推上来的整表 → 合并进库（不是先清空再插）。

    为什么要改成合并：出片改到了后端队列，成片由服务端直接写库；如果这里还是
    「DELETE 全表再插」，一次并发的 PUT 就会把刚生成的成片抹掉 —— 这正是之前
    「我生成的作品不见了」那一类问题。现在按 cid 更新/插入，
    只有「前端列表里没有、而且不是服务端刚写、客户端还没拿到」的行才删。
    """
    conn = _conn()
    keep: list[str] = []
    for w in works or []:
        cid = w.get("id") or w.get("cid")
        if not cid:
            _insert_work(conn, w)
            continue
        keep.append(cid)
        cur = conn.execute("SELECT id FROM work WHERE cid = ?", (cid,))
        row = cur.fetchone()
        if row:
            date = str(w.get("date") or "")
            if len(date) != 10:
                date = datetime.now().strftime("%Y-%m-") + f"{int(w.get('day') or 0):02d}"
            conn.execute(
                """
                UPDATE work SET date=?, day=?, mode=?, style=?, dur=?, mood=?, at=?,
                                videos=?, snap_diary=?, snap_photos=?, shots=?,
                                from_id=?, ver=?, light=COALESCE(?, light),
                                assets=COALESCE(?, assets)
                 WHERE cid=?
                """,
                (
                    date,
                    int(w.get("day") or date[8:10]),
                    w.get("mode") or "slide",
                    w.get("style"),
                    w.get("dur"),
                    w.get("mood"),
                    w.get("at"),
                    _dumps(w.get("videos") or []),
                    _dumps(w.get("snapDiary")) if w.get("snapDiary") is not None else None,
                    _dumps(w.get("snapPhotos")) if w.get("snapPhotos") is not None else None,
                    _dumps(w.get("segs")) if w.get("segs") is not None else None,
                    w.get("from") or w.get("from_id"),
                    int(w.get("ver") or 1),
                    w.get("light"),
                    _dumps(w.get("assets")) if w.get("assets") is not None else None,
                    cid,
                ),
            )
        else:
            _insert_work(conn, w)

    # 删除：客户端列表里没有的行。服务端刚写进去（10 分钟内）的先留着 ——
    # 客户端可能还没拿到那条，删了就等于把刚做好的片子丢了。
    guard = (datetime.now() - timedelta(seconds=keep_server_sec)).strftime("%Y-%m-%d %H:%M:%S")
    if keep:
        marks = ",".join("?" * len(keep))
        conn.execute(
            f"DELETE FROM work WHERE (cid IS NULL OR cid NOT IN ({marks})) "
            f"AND NOT (origin = 'server' AND created_at > ?)",
            (*keep, guard),
        )
    else:
        conn.execute(
            "DELETE FROM work WHERE NOT (origin = 'server' AND created_at > ?)", (guard,)
        )
    conn.commit()
    return len(works or [])


def add_work(w: dict) -> dict:
    """后端自己生成一条作品（队列出片完直接写）。返回带 id 的完整记录。"""
    conn = _conn()
    cid = w.get("id") or None
    if cid:
        conn.execute("DELETE FROM work WHERE cid = ?", (cid,))
    cid = _insert_work(conn, w, origin="server")
    conn.commit()
    row = conn.execute("SELECT * FROM work WHERE cid = ?", (cid,)).fetchone()
    return _row_to_work(row)


def get_work(cid: str) -> dict | None:
    row = _conn().execute("SELECT * FROM work WHERE cid = ?", (str(cid),)).fetchone()
    return _row_to_work(row) if row else None


def delete_work(cid: str) -> bool:
    conn = _conn()
    cur = conn.execute("DELETE FROM work WHERE cid = ?", (str(cid),))
    conn.commit()
    return cur.rowcount > 0


def _row_to_work(r) -> dict:
    segs = _loads(r["shots"], None)
    meta = _loads(r["assets"] if "assets" in r.keys() else None, None) or {}
    return {
        "id": r["cid"] or f"w-legacy-{r['id']}",
        "date": r["date"] or "",
        "day": r["day"],
        "mode": r["mode"],
        "style": r["style"],
        "light": r["light"] if "light" in r.keys() else None,
        "dur": r["dur"],
        "mood": r["mood"],
        "at": r["at"],
        "videos": _loads(r["videos"], []),
        "snapDiary": _loads(r["snap_diary"], None),
        "snapPhotos": _loads(r["snap_photos"], None),
        # shots 是「几段」这个数字（前端卡片一直在用），segs 才是逐段明细。
        # 两个名字不能混：混了前端就会把数组当数字渲染成 [object Object]。
        "shots": len(segs) if isinstance(segs, list) else 0,
        "segs": segs if isinstance(segs, list) else None,
        # 这部片子的人物表与场景表。「再改一版」原样带回队列，
        # 否则重出时人物没有定妆图可依，脸就变了。
        "characters": meta.get("characters") or [],
        "scenes": meta.get("scenes") or [],
        # 这条片子用到了哪些自己拍的视频。AI 作品看 segs 就够，
        # 幻灯片没有段表，出片时把视频清单存进 assets.clips，这里原样带回去。
        "clips": meta.get("clips") or [],
        # 幻灯片没有段表，屏数单独存一份（老数据没有就是 0，前端会退回 shots）
        "screens": int(meta.get("screens") or 0),
        "from": r["from_id"],
        "ver": r["ver"] or 1,
    }


def all_works() -> list:
    rows = _conn().execute("SELECT * FROM work ORDER BY date DESC, id DESC").fetchall()
    return [_row_to_work(r) for r in rows]


# ---------------------------------------------------------------- 队列 job
def _row_to_job(r) -> dict:
    return {
        "id": r["id"],
        "kind": r["kind"],
        "status": r["status"],
        "stage": r["stage"] or "",
        "progress": r["progress"] or 0,
        "total": r["total"] or 0,
        "attempts": r["attempts"] or 0,
        "payload": _loads(r["payload"], {}),
        "shots": _loads(r["state"], None),
        "work_id": r["work_id"],
        "video_url": r["video_url"],
        "error": r["error"] or "",
        "created_at": r["created_at"],
        "updated_at": r["updated_at"],
    }


def create_job(job_id: str, kind: str, payload: dict, total: int = 0,
               stage: str = "排队中") -> dict:
    with _WRITE_LOCK:
        conn = _conn()
        now = _now()
        conn.execute(
            """INSERT INTO job (id, kind, status, stage, progress, total, attempts,
                                payload, state, created_at, updated_at)
               VALUES (?, ?, 'queued', ?, 0, ?, 0, ?, ?, ?, ?)""",
            (job_id, kind, stage, int(total or 0),
             _dumps(payload), _dumps(payload.get("shots") or []), now, now),
        )
        conn.commit()
    return get_job(job_id)


def get_job(job_id: str) -> dict | None:
    row = _conn().execute("SELECT * FROM job WHERE id = ?", (str(job_id),)).fetchone()
    return _row_to_job(row) if row else None


def update_job(job_id: str, **kw) -> None:
    """只更新传进来的字段。state 传列表就是分段状态，payload 传字典就是入参。"""
    if not kw:
        return
    cols, vals = [], []
    for k, v in kw.items():
        col = "state" if k == "shots" else k
        if col in ("payload", "state"):
            v = _dumps(v)
        cols.append(f"{col} = ?")
        vals.append(v)
    cols.append("updated_at = ?")
    vals.append(_now())
    vals.append(str(job_id))
    with _WRITE_LOCK:
        conn = _conn()
        conn.execute(f"UPDATE job SET {', '.join(cols)} WHERE id = ?", tuple(vals))
        conn.commit()


def jobs_by_status(*status: str) -> list:
    if not status:
        return []
    marks = ",".join("?" * len(status))
    rows = _conn().execute(
        f"SELECT * FROM job WHERE status IN ({marks}) ORDER BY created_at", tuple(status)
    ).fetchall()
    return [_row_to_job(r) for r in rows]


def recent_jobs(limit: int = 20) -> list:
    rows = _conn().execute(
        "SELECT * FROM job ORDER BY created_at DESC LIMIT ?", (int(limit),)
    ).fetchall()
    return [_row_to_job(r) for r in rows]


def next_queued_job(kinds=None) -> dict | None:
    """下一条要开工的任务。

    kinds 给了就只在这个范围内挑 —— 队列现在有两条通道：
    出片（film/reseg/stitch）一条、幻灯片（slide）一条。幻灯片是纯本地
    ffmpeg，跟逐镜出片互不抢额度，所以不该排在一条两分钟的 AI 片子后面。
    """
    sql = "SELECT * FROM job WHERE status = 'queued'"
    args: list = []
    if kinds:
        sql += " AND kind IN (" + ",".join("?" * len(kinds)) + ")"
        args.extend(kinds)
    sql += " ORDER BY created_at LIMIT 1"
    row = _conn().execute(sql, tuple(args)).fetchone()
    return _row_to_job(row) if row else None


def claim_job(job_id: str) -> bool:
    """把 queued 改成 running。用条件更新，避免两个 worker 抢同一条。"""
    with _WRITE_LOCK:
        conn = _conn()
        cur = conn.execute(
            "UPDATE job SET status='running', updated_at=? WHERE id=? AND status='queued'",
            (_now(), str(job_id)),
        )
        conn.commit()
        return cur.rowcount > 0


def finish_job(job_id: str, status: str, **kw) -> None:
    kw["status"] = status
    update_job(job_id, **kw)


def delete_job(job_id: str) -> bool:
    conn = _conn()
    cur = conn.execute("DELETE FROM job WHERE id = ?", (str(job_id),))
    conn.commit()
    return cur.rowcount > 0


def revive_jobs() -> dict:
    """服务重启时的收尾：进行中的标失败（进程已经没了，不能装作还在跑），
    排队中的留着继续跑。返回两类各多少条。"""
    conn = _conn()
    cur = conn.execute(
        "UPDATE job SET status='failed', error=?, updated_at=? "
        "WHERE status='running'",
        ("服务重启，这一条中断了 —— 已出的段都留着，点重试接着补", _now()),
    )
    running = cur.rowcount
    queued = conn.execute("SELECT COUNT(*) AS c FROM job WHERE status='queued'").fetchone()["c"]
    conn.commit()
    return {"running_marked_failed": running, "queued_kept": queued}


# ---------------------------------------------------------------- 概览 / 迁移
def stats() -> dict:
    conn = _conn()
    d = conn.execute("SELECT COUNT(*) AS c FROM diary").fetchone()["c"]
    w = conn.execute("SELECT COUNT(*) AS c FROM work").fetchone()["c"]
    return {"diaries": d, "works": w, "db": str(DB_PATH)}


def is_empty() -> bool:
    s = stats()
    return s["diaries"] == 0 and s["works"] == 0
