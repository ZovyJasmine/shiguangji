# -*- coding: utf-8 -*-
"""
拾光机 · 媒体层（内容寻址 + 引用回收）
=====================================
`media/` 目录以前是「谁想写就写一个新文件名」，跑久了会攒出一堆谁都不认识的文件
（实测过一次：520 MB 里 461 MB 是没有任何记录引用的孤儿）。这里把它改成两条规矩：

  1. **按内容命名**：文件名 = sha256 前 20 位。同一张照片传两次、同一条成片存两次，
     落盘只有一份。写入用「先写 .part 再 rename」，不会留下写了一半的坏文件。
  2. **删记录不删文件**：作品/日记删掉之后，文件是否还能删由 `refs()` 说了算 ——
     只要还有任何一条记录（作品成片、某一段、素材快照、日记照片、在跑的 job）
     提到它，就留着。没人提的进 `.trash-media/<时间戳>/`，不是直接删。

目录约定（都是 media/ 下的相对路径，也就是 URL 里 /media/ 之后那段）：

  uploads/  用户上传的照片
  clips/    逐段生成的片段（每段一个 mp4）
  films/    拼好的成片、幻灯片成片
  frames/   抽帧 / 每镜首帧的中间图 —— 纯临时，拼完就没人要了，GC 直接收
  sheets/   人物定妆图 —— **要长期留着**：下一部片子还要拿它复用同一张脸，
            所以它不能放 frames，否则第一次点「清理」就把全库的人脸收走了

`.trash-media/` 故意放在 media 外面：放里面会被 /media 静态服务暴露，
而且 `du media` 的数字不会降，看着像没清过。
"""
import hashlib
import json
import shutil
from datetime import datetime
from pathlib import Path

import db
from app.config import APP_DIR, BACKEND_DIR, MEDIA_DIR, TRASH_DIR   # 目录只在 app/config.py 定义一份

KIND_DIR = {
    "upload": "uploads",
    "clip": "clips",
    "film": "films",
    "frame": "frames",
    "sheet": "sheets",
    "audio": "audio",       # 用户上传/口述的录音 —— 要长期留着，可回听
    "video": "videos",      # 用户上传的视频日志 —— 同上
}

# 抽帧图是纯中间产物：不参与引用统计，GC 一律回收
TEMP_DIRS = {"frames"}

IMG_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}
VID_EXT = {".mp4", ".mov", ".m4v", ".webm"}
AUD_EXT = {".mp3", ".m4a", ".wav", ".webm", ".aac", ".ogg", ".flac"}


def ensure_dirs() -> None:
    for d in KIND_DIR.values():
        (MEDIA_DIR / d).mkdir(parents=True, exist_ok=True)


def sha_of_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:20]


def sha_of_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fp:
        while True:
            b = fp.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()[:20]


def _rel(kind: str, name: str) -> str:
    sub = KIND_DIR.get(kind, "")
    return f"{sub}/{name}" if sub else name


def url_of(rel: str) -> str:
    return f"/media/{rel}"


def local_of(url_or_rel: str) -> Path | None:
    """/media/a/b.mp4 或 'a/b.mp4' → 磁盘路径（不保证存在，也挡住 ../ 越界）。"""
    s = str(url_or_rel or "").strip()
    if not s:
        return None
    if s.startswith("/media/"):
        s = s[len("/media/"):]
    p = (MEDIA_DIR / s).resolve()
    try:
        p.relative_to(MEDIA_DIR.resolve())
    except ValueError:
        return None
    return p


# ---------------------------------------------------------------- 写入
def put_bytes(data: bytes, ext: str, kind: str = "clip") -> dict:
    """按内容存一份字节。已存在就复用，不重复占盘。

    返回 {url, path, sha, size, deduped}
    """
    ext = (ext or "").lower()
    if ext and not ext.startswith("."):
        ext = "." + ext
    sha = sha_of_bytes(data)
    rel = _rel(kind, f"{sha}{ext}")
    dest = MEDIA_DIR / rel
    if dest.is_file() and dest.stat().st_size == len(data):
        return {"url": url_of(rel), "path": dest, "sha": sha,
                "size": len(data), "deduped": True}
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    tmp.write_bytes(data)
    tmp.replace(dest)
    return {"url": url_of(rel), "path": dest, "sha": sha,
            "size": len(data), "deduped": False}


def put_file(src: Path, ext: str, kind: str = "clip", move: bool = True) -> dict:
    """把一个临时文件收进媒体库。同样的内容已经在了，临时文件直接丢掉。"""
    src = Path(src)
    ext = (ext or src.suffix or "").lower()
    if ext and not ext.startswith("."):
        ext = "." + ext
    sha = sha_of_file(src)
    size = src.stat().st_size
    rel = _rel(kind, f"{sha}{ext}")
    dest = MEDIA_DIR / rel
    if dest.is_file() and dest.stat().st_size == size:
        if move:
            src.unlink(missing_ok=True)
        return {"url": url_of(rel), "path": dest, "sha": sha,
                "size": size, "deduped": True}
    dest.parent.mkdir(parents=True, exist_ok=True)
    if move:
        tmp = dest.with_name(dest.name + ".part")
        shutil.move(str(src), str(tmp))
        tmp.replace(dest)
    else:
        shutil.copyfile(src, dest)
    return {"url": url_of(rel), "path": dest, "sha": sha,
            "size": size, "deduped": False}


def put_stream(chunks, ext: str, kind: str = "clip", tmp_dir: Path | None = None) -> dict:
    """边收边写临时文件，收完再按内容归档（i2v 下载用，不把整段视频读进内存）。"""
    tmp_dir = Path(tmp_dir or (MEDIA_DIR / "frames"))
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp = tmp_dir / f"dl_{datetime.now().strftime('%H%M%S%f')}{ext}"
    with open(tmp, "wb") as fp:
        for b in chunks:
            fp.write(b)
    return put_file(tmp, ext, kind)


# ---------------------------------------------------------------- 引用
def _add(out: set, u) -> None:
    p = local_of(u) if isinstance(u, str) else None
    if p:
        out.add(str(p))


def refs() -> set[str]:
    """数据库里所有记录当前引用到的文件（绝对路径）。"""
    out: set[str] = set()

    for d in db.all_diaries().values():
        for b in (d.get("blocks") or []):
            if not isinstance(b, dict):
                continue
            # img / audio / video 都靠 src 引用文件（audio、video 是 v2.1 的
            # 日记块：录音要可回听，所以必须保住）；video 的封面也一起保住。
            if b.get("src"):
                _add(out, b.get("src"))
            _add(out, b.get("cover"))

    for w in db.all_works():
        for u in (w.get("videos") or []):
            _add(out, u)
        for s in (w.get("segs") or []):
            if isinstance(s, dict):
                _add(out, s.get("video"))
                _add(out, s.get("src"))
        for p in (w.get("snapPhotos") or []):
            if isinstance(p, dict):
                _add(out, p.get("src"))
            elif isinstance(p, str):
                _add(out, p)
        # 定妆图跟着作品快照走（人物库已下线，没有别处存它了）。
        # 漏了这一行，用户点一次「清理」，老作品想「再改一版」时脸就没了。
        for c in (w.get("characters") or []):
            if isinstance(c, dict):
                _add(out, c.get("sheet"))

    # 排队中/进行中的任务：它手上的片段还没写进作品，不能趁这会儿被收走
    try:
        for j in db.jobs_by_status("queued", "running"):
            for s in (j.get("shots") or []):
                if isinstance(s, dict):
                    _add(out, s.get("video"))
                    _add(out, s.get("src"))
            _add(out, j.get("video_url"))
            # 刚画完、还没落进作品的定妆图
            for c in ((j.get("payload") or {}).get("characters") or []):
                if isinstance(c, dict):
                    _add(out, c.get("sheet"))
    except Exception:
        pass
    return out


def all_files() -> list[Path]:
    if not MEDIA_DIR.exists():
        return []
    return [p for p in MEDIA_DIR.rglob("*")
            if p.is_file() and not p.name.endswith(".part")]


def _is_temp(p: Path) -> bool:
    try:
        return p.relative_to(MEDIA_DIR).parts[0] in TEMP_DIRS
    except (ValueError, IndexError):
        return False


def _size(p: Path) -> int:
    try:
        return p.stat().st_size
    except OSError:
        return 0


def gc(dry_run: bool = True, keep: set[str] | None = None,
       min_age_sec: int = 1800) -> dict:
    """把没人引用的文件移进回收站。

    keep        ：额外要保住的地址（比如正在跑的任务手上的段）
    min_age_sec ：刚写进来半小时内的文件先不动 —— 队列可能刚生成、还没落到作品上
    """
    ensure_dirs()
    used = refs()
    for u in (keep or set()):
        p = local_of(u) if isinstance(u, str) else None
        if p:
            used.add(str(p))
    used.add(str(TRASH_DIR.resolve()))          # 回收站自己永远不进来

    now = datetime.now().timestamp()
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    dest_root = TRASH_DIR / stamp

    moved: list[dict] = []
    freed = 0
    for p in all_files():
        ap = str(p.resolve())
        if ap in used:
            continue
        size = _size(p)
        temp = _is_temp(p)
        if not temp:
            try:
                if now - p.stat().st_mtime < min_age_sec:
                    continue
            except OSError:
                continue
        try:
            rel = p.relative_to(MEDIA_DIR).as_posix()
        except ValueError:
            continue
        moved.append({"from": rel, "size": size, "temp": temp,
                      "mtime": datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M")})
        freed += size

    if dry_run or not moved:
        return {"ok": True, "dry_run": bool(dry_run), "count": len(moved),
                "freed_mb": round(freed / 1048576, 2), "files": moved[:200]}

    dest_root.mkdir(parents=True, exist_ok=True)
    for m in moved:
        src = MEDIA_DIR / m["from"]
        dst = dest_root / m["from"]
        dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.move(str(src), str(dst))
        except Exception:
            m["error"] = "移动失败"
    manifest = {
        "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "count": len(moved),
        "bytes": freed,
        "note": "把这里的文件按 from 的相对路径搬回 media/ 即可恢复；7 天后可整目录删除",
        "files": moved,
    }
    (dest_root / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"ok": True, "dry_run": False, "count": len(moved),
            "freed_mb": round(freed / 1048576, 2),
            "trash": str(dest_root), "files": moved[:200]}


def stats() -> dict:
    """占用情况：总占用 / 各类占用 / 可回收量。作品页那句「媒体占用 240 MB」用这个。"""
    used = refs()
    total = 0
    live = 0
    reclaim = 0
    by_kind: dict[str, dict] = {}
    count = 0
    for p in all_files():
        size = _size(p)
        count += 1
        total += size
        try:
            parts = p.relative_to(MEDIA_DIR).parts
            kind = parts[0] if len(parts) > 1 else "旧文件（直接放在 media 根）"
        except (ValueError, IndexError):
            kind = "?"
        k = by_kind.setdefault(kind, {"bytes": 0, "files": 0})
        k["bytes"] += size
        k["files"] += 1
        if _is_temp(p) or str(p.resolve()) not in used:
            reclaim += size
        else:
            live += size
    trash = 0
    if TRASH_DIR.exists():
        for p in TRASH_DIR.rglob("*"):
            if p.is_file():
                trash += _size(p)
    return {
        "total_mb": round(total / 1048576, 2),
        "live_mb": round(live / 1048576, 2),
        "reclaim_mb": round(reclaim / 1048576, 2),
        "trash_mb": round(trash / 1048576, 2),
        "files": count,
        "by_kind": {k: {"mb": round(v["bytes"] / 1048576, 2), "files": v["files"]}
                    for k, v in sorted(by_kind.items())},
    }


def purge_trash(older_than_days: int = 7) -> dict:
    """真删回收站里超过 N 天的东西。默认不自动跑，只在接口里被显式调用。

    单个目录删不掉（Windows 上文件被占用是常事）只记账、不抛异常 ——
    清垃圾失败不该让整个接口 500，剩下的下次再清。
    """
    if not TRASH_DIR.exists():
        return {"ok": True, "removed": 0, "freed_mb": 0, "failed": []}
    now = datetime.now().timestamp()
    freed = 0
    removed = 0
    failed = []
    for d in TRASH_DIR.iterdir():
        if not d.is_dir():
            continue
        try:
            age_days = (now - d.stat().st_mtime) / 86400
        except OSError:
            continue
        if age_days < older_than_days:
            continue
        size = 0
        for p in d.rglob("*"):
            if p.is_file():
                size += _size(p)
        try:
            shutil.rmtree(d)
        except Exception as e:
            left = sum(_size(p) for p in d.rglob("*") if p.is_file()) if d.exists() else 0
            failed.append({"dir": d.name, "error": f"{type(e).__name__}: {e}",
                           "left_mb": round(left / 1048576, 2)})
            freed += size - left
            continue
        freed += size
        removed += 1
    return {"ok": not failed, "removed": removed,
            "freed_mb": round(freed / 1048576, 2), "failed": failed}
